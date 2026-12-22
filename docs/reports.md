# Reports and the Pages site

Every run of `client-analytics.yml` produces, per client:

| Output | Where |
| ------ | ----- |
| KPI tables in the job summary | Actions → run → **Summary** |
| `insurance_summary.xlsx`, `dashboard.html`, CSVs, DuckDB file | Artifact `report-<client>-run<N>` (kept 30 days) |
| Hub page plus each client's dashboard | GitHub Pages, scheduled runs on `main` only |

`dashboard.html` is self-contained: the Plotly bundle is embedded, so it opens offline.

The dashboard and the job summary hide groups with fewer than 11 claims, see
[small-cell-suppression.md](small-cell-suppression.md). The artifact files keep every group.

## How the site is built

```
analytics (matrix per client)
  load → transform → model → dw_load → report → generate_html_report
  build_pages.py stats → pipeline_stats.json → upload artifact
publish-dashboard (scheduled-pipeline.yml on main)
  download all client artifacts → build_pages.py site (+ data fingerprint)
  compare fingerprint with the live site → upload Pages artifact only if it changed
deploy-pages (only if it changed)
  deploy the uploaded artifact to Pages (separate job, so it can be re-run alone)
```

The fingerprint is a SHA-256 of each client's transform CSVs, model metric and stats (timestamps
removed) plus `src/build_pages.py`, `src/generate_html_report.py` and `src/privacy.py`. It is stored in the page as
`<meta name="data-fingerprint">`. Same data and same site code means no deploy: the live site stays
as it is. To deploy anyway, run **Scheduled Pipeline** with **force-deploy** ticked.

Only `.html` files are published. CSVs, workbooks, DuckDB files and the stats JSON stay in the
workflow artifacts. `build_pages.py` is tested in `tests/test_build_pages.py`.

One-time setup: **Settings → Pages → Source → GitHub Actions**.

## What the hub shows

**Client view** (public): figures-as-of date and a "last data check" line. The page reads the latest
runs of `scheduled-pipeline.yml` from GitHub's public API, so it shows that the nightly check passed
(and that the data did not change) without a new deploy. A banner shows if no check has passed in 48
hours, or if the latest check failed (the figures shown are then from the last good run). Per client,
claims, total paid, average paid per claim and a link to the dashboard. If a data check fails the
card says the figures are under review. Passing checks are not shown.

**Service diagnostics** (behind **Service login**): run and source links; row counts per stage
(PostgreSQL, transform, model, DuckDB); claim counts side by side across stages (display only, not a
gate); warehouse check results from `dw_quality.json`; the star schema diagram.

### How the service login works

Pages is a static host, so a passkey check in JavaScript alone would leave the details in the page
source. Instead the publish job encrypts the diagnostics HTML with AES-GCM, using a key derived from
the passkey with PBKDF2-SHA256 (310,000 rounds). The page holds only ciphertext; the browser
decrypts it when the passkey is entered.

- The passkey is the `DIAGNOSTICS_PASSKEY` repository secret, never stored in code.
- If the secret is missing, the site is published without diagnostics.
- Use 12 or more characters: there is no server to limit guesses.
- A new passkey takes effect on the next deploy. If the data has not changed, run **Scheduled
  Pipeline** with **force-deploy** ticked.

## Local dashboard

```bash
make kaggle-load       # once, or after a schema reset
make pipeline-local    # writes outputs/dashboard.html
make serve-dashboard   # http://localhost:8000, VS Code offers "Open in Browser"
```

For one client: `make pipeline-client CLIENT_CONFIG=config/clients/client_a.yaml CLIENT_ID=client_a CLIENT_NAME="Acme Health Plans"`
writes to `outputs/client_a/`. For ad hoc SQL on the warehouse, open
`notebooks/dw_sample_queries.ipynb`.
