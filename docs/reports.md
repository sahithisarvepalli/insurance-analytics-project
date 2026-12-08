# Reports and the Pages site

Every run of `client-analytics.yml` produces, per client:

| Output | Where |
| ------ | ----- |
| KPI tables in the job summary | Actions → run → **Summary** |
| `insurance_summary.xlsx`, `dashboard.html`, CSVs, DuckDB file | Artifact `report-<client>-run<N>` (kept 30 days) |
| Hub page plus each client's dashboard | GitHub Pages, scheduled runs on `main` only |

`dashboard.html` is self-contained: the Plotly bundle is embedded, so it opens offline.

## How the site is built

```
analytics (matrix per client)
  load → transform → model → dw_load → report → generate_html_report
  build_pages.py stats → pipeline_stats.json → upload artifact
publish-dashboard (scheduled run on main)
  download all client artifacts → build_pages.py site → upload Pages artifact
deploy-pages
  deploy the uploaded artifact to Pages (separate job, so it can be re-run alone)
```

Only `.html` files are published. CSVs, workbooks, DuckDB files and the stats JSON stay in the
workflow artifacts. `build_pages.py` is tested in `tests/test_build_pages.py`.

One-time setup: **Settings → Pages → Source → GitHub Actions**.

## What the hub shows

**Client view** (public): figures-as-of date, with a banner if older than 48 hours; per client,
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
- A new passkey takes effect on the next scheduled run.

## Local dashboard

```bash
make kaggle-load       # once, or after a schema reset
make pipeline-local    # writes outputs/dashboard.html
make serve-dashboard   # http://localhost:8000, VS Code offers "Open in Browser"
```

For one client: `make pipeline-client CLIENT_CONFIG=config/clients/client_a.yaml CLIENT_ID=client_a CLIENT_NAME="Acme Health Plans"`
writes to `outputs/client_a/`. For ad hoc SQL on the warehouse, open
`notebooks/dw_sample_queries.ipynb`.
