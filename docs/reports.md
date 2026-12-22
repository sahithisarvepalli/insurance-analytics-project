# Reports and the Pages site

## Outputs

| Output | Made by | Where the nightly run puts it |
| ------ | ------- | ----------------------------- |
| `dashboard.html`, works offline | `src/generate_html_report.py` | Pages site and artifact |
| `insurance_summary.xlsx` | `src/report.py` | Not kept |
| KPI CSVs and `insurance_dw.duckdb` | `src/transform.py`, `src/dw_load.py` | Not kept |
| KPI tables | `client-analytics.yml` | Actions → run → **Summary** |

Live artifacts are named `report-<client>-run<N>` and hold only the dashboard and row counts. CI uploads
every output of the made-up sample files, workbook included, as `sample-<client>-run<N>`. Both are kept
for 30 days.

The dashboard and the run summary hide groups with fewer than 11 claims
([why](small-cell-suppression.md)). The workbook, CSVs and warehouse keep every group.

## Missing columns

A column the source file lacks stays empty in PostgreSQL, the CSVs and the warehouse. The dashboard, the
workbook and the run summary leave out empty columns. They leave out a whole report when its subject is
empty, and the dashboard and run summary name what is missing:

| Report | Needs |
| ------ | ----- |
| Monthly trends | `service_date` |
| Paid-to-billed | `billed_amount` |
| Network | `in_network` |
| Diagnosis | `diagnosis_code` |

Paid-to-billed is paid over billed. It is not a loss ratio, which compares claims with premiums, and no
source has premiums.

To bring a report back, map the column in `config/kaggle.yaml` or `config/clients/<client>.yaml`.

Amounts carry the source file's own name, such as "Total billing amount". The database column is still
`paid_amount`; `load.py` stores the source name as its comment, and `transform.py` copies it to
`amount_name.txt`.

## Build locally

To build reports locally, see [setup.md](setup.md#load-data). `make pipeline-local` writes the dashboard
but not the workbook; for that, run `python -m src.report`. For SQL on the warehouse, open
`notebooks/dw_sample_queries.ipynb`.

## The site

The [hub page](https://sahithisarvepalli.github.io/insurance-analytics-project/) has two views:

- **Public:** claims, total amount and average per claim for each client, with a link to its dashboard.
  A banner shows if the last check failed or none has passed in 48 hours.
- **Service login:** row counts per stage, warehouse check results and the star schema, opened with a
  passkey.

The page reads the date of the last data check from GitHub's public API, so that date stays current
without a new deploy.

## How it is deployed

`scheduled-pipeline.yml` builds the site after every client succeeds, on `main` only. It always uses live
data for all clients:

1. `build_pages.py stats` saves each client's row counts and check results.
2. `build_pages.py site` builds the hub page, with a fingerprint of the data and site code.
3. If the live page has the same fingerprint, the deploy is skipped.
4. Otherwise only the `.html` files are deployed.

To deploy anyway, run **Scheduled Pipeline** with **force-deploy** ticked. First-time setup:
**Settings → Pages → Source → GitHub Actions**.

## Service login

Pages is a static host, so a passkey check in JavaScript would leave the details readable in the page
source. The build encrypts the diagnostics instead (AES-GCM, key from PBKDF2-SHA256 with 310,000 rounds),
and the browser decrypts them with the passkey.

- The passkey is the `DIAGNOSTICS_PASSKEY` repository secret. Without it, the site has no diagnostics.
- Use at least 12 characters, because nothing limits guesses.
- To change it, update the secret and run **Scheduled Pipeline** with **force-deploy** ticked.
