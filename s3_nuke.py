#!/usr/bin/env python3
"""
s3_nuke.py — Delete all objects (and optionally the buckets themselves) from
selected S3 buckets, with include/exclude regex filters.

Usage examples:
  # Dry-run: show what would be deleted
  python s3_nuke.py --dry-run

  # Nuke every bucket whose name starts with "dev-"
  python s3_nuke.py --include "^dev-"

  # Nuke everything EXCEPT production buckets
  python s3_nuke.py --exclude "^prod-|^backup-"

  # Nuke objects but keep the bucket shells
  python s3_nuke.py --include "^staging-" --keep-buckets

  # Use a specific AWS profile / region
  python s3_nuke.py --profile my-profile --region us-west-2 --include "^tmp-"
"""

import argparse
import re
import sys
import boto3
from botocore.exceptions import ClientError, NoCredentialsError


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def build_client(profile: str | None, region: str | None):
    session = boto3.Session(profile_name=profile, region_name=region)
    return session.client("s3")


def list_buckets(s3) -> list[str]:
    response = s3.list_buckets()
    return [b["Name"] for b in response.get("Buckets", [])]


def filter_buckets(
    names: list[str],
    include: str | None,
    exclude: str | None,
) -> list[str]:
    if include:
        pattern = re.compile(include)
        names = [n for n in names if pattern.search(n)]
    if exclude:
        pattern = re.compile(exclude)
        names = [n for n in names if not pattern.search(n)]
    return names


def bucket_region(s3, name: str) -> str:
    try:
        resp = s3.get_bucket_location(Bucket=name)
        return resp["LocationConstraint"] or "us-east-1"
    except ClientError:
        return "us-east-1"


def regional_client(profile: str | None, region: str) -> object:
    session = boto3.Session(profile_name=profile, region_name=region)
    return session.client("s3")


def delete_objects_batch(s3, bucket: str, objects: list[dict]) -> int:
    """Delete up to 1 000 objects in one API call. Returns deleted count."""
    resp = s3.delete_objects(
        Bucket=bucket,
        Delete={"Objects": objects, "Quiet": True},
    )
    errors = resp.get("Errors", [])
    if errors:
        for err in errors:
            print(f"  [WARN] Could not delete {err['Key']} "
                  f"(version={err.get('VersionId', '-')}): {err['Message']}")
    return len(objects) - len(errors)


def nuke_bucket_objects(
    s3, bucket: str, dry_run: bool, profile: str | None
) -> int:
    """Remove every object/version/delete-marker from *bucket*. Returns total deleted."""

    # Use a region-specific client to avoid redirect errors
    region = bucket_region(s3, bucket)
    rs3 = regional_client(profile, region)

    total = 0

    # --- versioned objects + delete markers ---
    paginator = rs3.get_paginator("list_object_versions")
    try:
        pages = paginator.paginate(Bucket=bucket)
        for page in pages:
            items = []
            for v in page.get("Versions", []):
                items.append({"Key": v["Key"], "VersionId": v["VersionId"]})
            for dm in page.get("DeleteMarkers", []):
                items.append({"Key": dm["Key"], "VersionId": dm["VersionId"]})

            if not items:
                continue

            if dry_run:
                for obj in items:
                    print(f"  [DRY-RUN] would delete "
                          f"{obj['Key']} (version={obj['VersionId']})")
                total += len(items)
            else:
                # Batch in chunks of 1 000 (S3 limit)
                for i in range(0, len(items), 1000):
                    total += delete_objects_batch(rs3, bucket, items[i:i + 1000])

    except ClientError as exc:
        code = exc.response["Error"]["Code"]
        if code == "NoSuchBucket":
            print(f"  [WARN] Bucket {bucket} not found, skipping.")
            return 0
        if code in ("NotImplemented", "NoSuchConfiguration"):
            # Bucket is not versioned — fall through to regular list
            pass
        else:
            raise

    # --- non-versioned objects ---
    paginator = rs3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket):
        items = [{"Key": obj["Key"]} for obj in page.get("Contents", [])]
        if not items:
            continue

        if dry_run:
            for obj in items:
                print(f"  [DRY-RUN] would delete {obj['Key']}")
            total += len(items)
        else:
            for i in range(0, len(items), 1000):
                total += delete_objects_batch(rs3, bucket, items[i:i + 1000])

    return total


def delete_bucket(s3, bucket: str, profile: str | None) -> None:
    region = bucket_region(s3, bucket)
    rs3 = regional_client(profile, region)
    rs3.delete_bucket(Bucket=bucket)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Nuke S3 bucket contents (and optionally the buckets).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )

    filter_group = parser.add_mutually_exclusive_group()
    filter_group.add_argument(
        "--include",
        metavar="REGEX",
        help="Only process buckets whose names match this regex.",
    )
    filter_group.add_argument(
        "--exclude",
        metavar="REGEX",
        help="Skip buckets whose names match this regex.",
    )

    parser.add_argument(
        "--keep-buckets",
        action="store_true",
        help="Delete objects but leave the empty bucket shells intact.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print what would be deleted without making any changes.",
    )
    parser.add_argument(
        "--profile",
        metavar="NAME",
        default=None,
        help="AWS named profile (default: use default credential chain).",
    )
    parser.add_argument(
        "--region",
        metavar="REGION",
        default=None,
        help="AWS region for the initial ListBuckets call (default: us-east-1).",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip the confirmation prompt.",
    )
    return parser.parse_args()


def confirm(buckets: list[str], dry_run: bool, keep_buckets: bool) -> bool:
    action = "list (dry-run)" if dry_run else (
        "empty" if keep_buckets else "PERMANENTLY DELETE (objects + bucket)"
    )
    print(f"\nAbout to {action} {len(buckets)} bucket(s):")
    for name in buckets:
        print(f"  • {name}")
    if dry_run:
        return True
    answer = input("\nType 'yes' to confirm: ").strip().lower()
    return answer == "yes"


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    args = parse_args()

    try:
        s3 = build_client(args.profile, args.region)
        all_buckets = list_buckets(s3)
    except NoCredentialsError:
        print("[ERROR] No AWS credentials found. "
              "Configure ~/.aws/credentials or set AWS_* env vars.", file=sys.stderr)
        sys.exit(1)

    if not all_buckets:
        print("No buckets found in this account.")
        return

    selected = filter_buckets(all_buckets, args.include, args.exclude)

    if not selected:
        print("No buckets matched the given filter. Nothing to do.")
        return

    if not args.yes and not confirm(selected, args.dry_run, args.keep_buckets):
        print("Aborted.")
        return

    failed: list[str] = []

    for bucket in selected:
        print(f"\n{'[DRY-RUN] ' if args.dry_run else ''}Processing: {bucket}")
        try:
            deleted = nuke_bucket_objects(s3, bucket, args.dry_run, args.profile)
            print(f"  Objects removed: {deleted}")

            if not args.keep_buckets:
                if args.dry_run:
                    print(f"  [DRY-RUN] would delete bucket {bucket}")
                else:
                    delete_bucket(s3, bucket, args.profile)
                    print(f"  Bucket deleted.")
        except ClientError as exc:
            print(f"  [ERROR] {exc}", file=sys.stderr)
            failed.append(bucket)
        except KeyboardInterrupt:
            print("\nInterrupted by user.")
            sys.exit(130)

    print("\n--- Summary ---")
    print(f"Processed : {len(selected) - len(failed)}/{len(selected)} bucket(s)")
    if failed:
        print(f"Failed    : {', '.join(failed)}")
        sys.exit(1)


if __name__ == "__main__":
    main()
