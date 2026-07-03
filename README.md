# s3-nuke

A command-line utility to bulk-delete S3 bucket contents (and optionally the buckets themselves), with regex-based include/exclude filtering.

> **Warning:** This tool permanently destroys data. Always run with `--dry-run` first.

---

## Features

- Delete all objects, versions, and delete-markers from S3 buckets
- Filter buckets with `--include` or `--exclude` regex patterns
- `--dry-run` mode — preview everything without touching AWS
- `--keep-buckets` — empty buckets without deleting the bucket shells
- Handles versioned and non-versioned buckets automatically
- Batches requests in 1 000-object chunks (S3 API limit)
- Uses region-specific clients to avoid cross-region redirect errors
- Graceful error reporting per bucket, non-zero exit on any failure

---

## Requirements

- Python 3.10+
- AWS credentials configured (profile, env vars, or instance role)

---

## Installation

```bash
git clone https://github.com/your-org/s3-nuke.git
cd s3-nuke
pip install -r requirements.txt
```

### Optional — install as a CLI tool

```bash
pip install .
s3-nuke --help
```

---

## Usage

```
python s3_nuke.py [OPTIONS]
```

### Options

| Option | Description |
|---|---|
| `--include REGEX` | Only process buckets whose names match the regex |
| `--exclude REGEX` | Skip buckets whose names match the regex |
| `--keep-buckets` | Delete objects but leave empty bucket shells |
| `--dry-run` | Print what would be deleted — no changes made |
| `--yes` | Skip the interactive confirmation prompt |
| `--profile NAME` | AWS named profile (default: credential chain) |
| `--region REGION` | AWS region for the initial ListBuckets call |

`--include` and `--exclude` are mutually exclusive.

---

## Examples

```bash
# Preview everything — no changes
python s3_nuke.py --dry-run

# Nuke all buckets starting with "dev-"
python s3_nuke.py --include "^dev-"

# Nuke everything EXCEPT production and backup buckets
python s3_nuke.py --exclude "^prod-|^backup-"

# Empty staging buckets but keep the bucket shells
python s3_nuke.py --include "^staging-" --keep-buckets

# Non-interactive (CI) — nuke tmp buckets, no prompt
python s3_nuke.py --include "^tmp-" --yes

# Use a named AWS profile and specific region
python s3_nuke.py --profile sandbox --region eu-west-1 --include "^test-"
```

---

## Project Structure

```
s3-nuke/
├── s3_nuke.py          # Main script
├── requirements.txt    # Runtime dependencies
├── pyproject.toml      # Package metadata / entry point
├── .gitignore
└── README.md
```

---

## IAM Permissions Required

The AWS principal running this tool needs the following minimum permissions:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "s3:ListAllMyBuckets",
        "s3:GetBucketLocation",
        "s3:ListBucket",
        "s3:ListBucketVersions",
        "s3:DeleteObject",
        "s3:DeleteObjectVersion"
      ],
      "Resource": "*"
    },
    {
      "Effect": "Allow",
      "Action": "s3:DeleteBucket",
      "Resource": "*",
      "Condition": {}
    }
  ]
}
```

Omit `s3:DeleteBucket` if you always run with `--keep-buckets`.

---

## Safety Tips

1. **Always dry-run first:** `python s3_nuke.py --dry-run --include "^your-pattern-"`
2. **Limit scope:** prefer `--include` over running without any filter.
3. **Versioned buckets:** the tool removes all versions and delete-markers, so data cannot be recovered from S3 versioning after it runs.
4. **S3 Object Lock:** buckets with Object Lock / WORM policies will return errors on locked objects — the tool will report them but continue.

---

## License

MIT
