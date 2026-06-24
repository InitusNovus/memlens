# MemLens dashboard prototype

This directory contains a sanitized reference prototype for GitHub issue #5: CSV-to-HTML dashboard generation with source metadata verification.

It is intentionally kept under `tools/prototypes/` rather than wired into the product CLI yet. The intended product direction is to promote the behavior into a formal `memlens dashboard` command or an equivalent repo-owned tool after review.

## Usage

Generate from an explicit CSV:

```bash
python3 tools/prototypes/memlens_dashboard/update_memlens_dashboard.py path/to/memlens.csv -o memlens_dashboard.html
```

Generate from the latest `memlens-*.csv` in a directory:

```bash
python3 tools/prototypes/memlens_dashboard/update_memlens_dashboard.py --latest --search-dir path/to/csv-dir -o memlens_dashboard.html
```

Verify that an HTML file still matches its source CSV metadata:

```bash
python3 tools/prototypes/memlens_dashboard/update_memlens_dashboard.py --verify memlens_dashboard.html
```

Convenience wrapper:

```bash
tools/prototypes/memlens_dashboard/refresh_memlens_dashboard.sh ./memlens_dashboard.html
```

## Current prototype capabilities

- self-contained offline HTML dashboard
- inline Chart.js 4.4.0 bundle
- source metadata embedded in generated HTML
- `--verify` metadata/source consistency check
- latest-file discovery for `memlens-*.csv`
- 5-minute default downsampling
- general RAM capacity projection from observed `used_gb`
- official commit reference threshold toggle
- cross-chart hover/cursor synchronization across shared timestamp axis

## Public hygiene

Do not add local absolute paths, private machine paths, or temporary backup paths to this prototype or related public issue text. Keep examples relative or generic.
