# citation-gh-scanner

Standalone script to scan a GitHub organization for `CITATION.cff` files and emit BibTeX entries to stdout.

## What it does

- Lists public, non-archived repositories in a GitHub org
- Looks for `CITATION.cff` (with `citation.cff` fallback)
- Converts CFF to BibTeX using `cffconvert`
- Prints entries one after another to stdout
- Uses `@software` entries by default (configurable via `--entry-type`)
- Generates BibTeX keys as sanitized `<repo-name>_gh` (example: `my-repo` -> `my_repo_gh`)

## Script

- [scan_org_citations.py](./scan_org_citations.py)

## Requirements

- [`uv`](https://github.com/astral-sh/uv)
- Python is managed automatically by `uv run --script`

## Usage

### Run directly from GitHub (no clone needed)

```bash
uv run --script https://raw.githubusercontent.com/gordonwatts/citation-gh-scanner/main/scan_org_citations.py <organization>
```

Example:

```bash
uv run --script https://raw.githubusercontent.com/gordonwatts/citation-gh-scanner/main/scan_org_citations.py scikit-hep
```

Limit scan size (useful for testing):

```bash
uv run --script https://raw.githubusercontent.com/gordonwatts/citation-gh-scanner/main/scan_org_citations.py scikit-hep --max-repos 2
```

Override BibTeX entry type:

```bash
uv run --script https://raw.githubusercontent.com/gordonwatts/citation-gh-scanner/main/scan_org_citations.py scikit-hep --entry-type misc
```

### Run locally (after cloning)

```bash
uv run --script ./scan_org_citations.py <organization>
```

## CLI options

- `--max-repos`: limit the number of repos scanned
- `--entry-type`: BibTeX entry type for output entries (default: `software`)

## Authentication

Authentication is optional, but strongly recommended for larger orgs to avoid low unauthenticated rate limits.

The script supports both:

- `GITHUB_TOKEN` (standard)
- `CITATION_GITHUB_TOKEN` (project-specific)

### Option 1: Environment variable

```bash
export GITHUB_TOKEN=ghp_xxx
```

(or)

```bash
export CITATION_GITHUB_TOKEN=ghp_xxx
```

### Option 2: Home `.env` file

Create `~/.env` with:

```env
CITATION_GITHUB_TOKEN=ghp_xxx
```

The script loads `~/.env` automatically.

## Logging and output

- BibTeX entries are written to stdout
- Logs (info/warnings/errors) are written via Python logging
- Per-repo failures are warnings and do not stop the scan
- Fatal org/API errors exit with non-zero status

## Token scope guidance

For public-repo scanning, token is mainly for higher rate limits.

If you later scan private repos, grant read-only repository contents on a fine-grained token:

- Repository permissions: `Contents: Read-only`
