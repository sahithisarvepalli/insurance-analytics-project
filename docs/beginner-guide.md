# Beginner guide

What this project does and why, for someone who is new to all of it.

## Words to know first

| Word | Meaning |
| --- | --- |
| Claim | One request to an insurer to pay for care, such as a doctor's visit |
| Member, provider | The insured person, and the doctor or hospital that gave the care |
| In network | The doctor or hospital has a price agreement with the insurer |
| Pipeline | Steps that turn raw files into results, the same way every time |
| Key | The column that identifies a row, such as a claim number |
| Join | Looking up a row of one table in another, such as a claim's member to find the region |
| KPI | A number people watch, such as the average amount per claim |
| Star schema | Tables arranged for reports: a fact table of claims in the middle, with who, where and when around it |
| AUC | How well a model ranks people. 0.5 is a coin toss and 1 is perfect |
| Branch, pull request, merge | A separate copy of the code to work on, a request to add it to `main`, and adding it |
| CI | GitHub checks every change by itself |
| Dev container | A ready-made setup that opens in VS Code, with every tool installed |

Joins are where totals go wrong most often. If a member is listed twice, their claims count twice. If a
member is missing, their claims vanish. Neither gives an error, so this project checks the totals.

On this page:

1. [What comes out](#1-what-comes-out)
2. [The whole thing on one page](#2-the-whole-thing-on-one-page)
3. [Follow one claim through the pipeline](#3-follow-one-claim-through-the-pipeline)
4. [How it runs by itself](#4-how-it-runs-by-itself)
5. [How changes are checked](#5-how-changes-are-checked)
6. [Best practices to take away](#6-best-practices-to-take-away)
7. [Run it yourself](#7-run-it-yourself)
8. [Where to find things](#8-where-to-find-things)
9. [What it does not do](#9-what-it-does-not-do)
10. [Check yourself](#10-check-yourself)

## 1. What comes out

A [website](https://sahithisarvepalli.github.io/insurance-analytics-project/) with one dashboard per
client. Open it before you read on. You will see:

- how many claims each client has, and the total and average amount
- charts by region, and by month where the file has dates
- how well the model finds high-cost members
- whether the claim count and total on each dashboard match the loaded data

The [pipeline details page](https://sahithisarvepalli.github.io/insurance-analytics-project/pipeline-details.html)
has the row counts and checks behind the figures.

Nobody updates that page by hand. A run every night downloads the data, works everything out again, checks
it, and publishes only if something changed.

## 2. The whole thing on one page

```text
 Kaggle or client CSV
        │  1. ingest: rename each client's columns to one layout
        ▼
 PostgreSQL ── member, provider, claim          2. load: a database that enforces rules
        │
        ├──► five summary tables (CSV)          3. transform: add up
        ├──► model scores (CSV)                 4. model: who may be high-cost?
        ▼
 DuckDB star schema + checks                    5. warehouse: stop here if totals differ
        │
        ▼
 Excel workbook, HTML dashboard, website        6. report
```

Each step is its own program, so it can be run, tested and repeated alone.

| Step | Program in `src/` | Reads | Writes |
| --- | --- | --- | --- |
| 1. Ingest | `kaggle_ingest.py`, `client_ingest.py` | CSV and a YAML column map | Tables in memory |
| 2. Load | `load.py` | Those tables | PostgreSQL |
| 3. Transform | `transform.py` | PostgreSQL | 7 summary CSV files |
| 4. Model | `model.py` | PostgreSQL | `model_metrics.csv` |
| 5. Warehouse | `dw_load.py` | PostgreSQL and the summary CSV files | `insurance_dw.duckdb`, `dw_quality.json` |
| 6. Report | `report.py`, `generate_html_report.py`, `build_pages.py` | The CSV files and check results | Excel, dashboard, website |

## 3. Follow one claim through the pipeline

This row is made up, in the layout of Acme's file. We follow it with a run date of 22 December 2026.

```text
age,sex,bmi,children,smoker,region,charges
41,female,27.5,1,no,northwest,7421.456
```

### Step 1: ingest

Acme says `charges` and `sex`. The rest of the program knows only `paid_amount` and `gender`. A settings
file, [`config/kaggle.yaml`](../config/kaggle.yaml), connects the two:

```yaml
column_map:
  claims:
    charges: paid_amount
    sex: gender
```

MedTrust's file says `Billing Amount` and `Gender`, so it has its own map. The code is the same for both.

The file has no member ID, so the row gets a number: this is member 1. It has an age but no birth date, so
one is worked out backwards: 22 December 2026 minus 41 years is 21 December 1985. (A year counts as 365.25
days, so the date can be off by a day.)

`bmi` and `children` have no place in the common layout, so they are dropped at the next step.

**When a client sends its own file**, `client_ingest.py` is strict. It checks for missing columns, columns
nobody expected, text where a number should be, impossible dates and repeated claim IDs. This is a real
message for a file with `N/A` as an amount:

```text
Client 'client_b', file 'data/clients/client_b/claims.csv' is not usable:
  - column 'paid_amount' has 1 value(s) that are not a number (line 3: 'N/A')
```

It names the client, the file, the column and the line, so the person who gets the message can fix it.

### Step 2: load

The row becomes three rows in **PostgreSQL**, a database:

| Table | What our row became |
| --- | --- |
| `insurance.member` | member 1, born 1985-12-21, female, northwest, not a smoker |
| `insurance.provider` | provider 1, nothing else known |
| `insurance.claim` | claim 1, member 1, provider 1, paid 7421.46 |

Why a database and not another CSV? A database refuses bad data. The claim table is declared like this in
[`ddl_create_tables.sql`](../src/sql/ddl_create_tables.sql):

```sql
member_id BIGINT REFERENCES insurance.member(member_id),
paid_amount NUMERIC(12,2)
```

`REFERENCES` means a claim for an unknown member cannot be saved. `NUMERIC(12,2)` means money has two
decimals, which is why 7421.456 became 7421.46.

The date, the diagnosis and the billed amount stay **empty**, because the file does not have them. That
matters in step 6.

The whole load is one transaction. If anything fails, the previous data is still there.

### Step 3: transform

[`transform.py`](../src/transform.py) joins the three tables and adds up. Our member is 41, so the row
lands in the group "31-45, northwest".

```python
df.groupby(["age_band", "member_region", "in_network"], dropna=False, observed=True)
  .agg(claims=("claim_id", "count"), paid_total=("paid_amount", "sum"), ...)
```

Read it as: for each age band, region and network status, count the claims and add up the amounts.
`dropna=False` is easy to miss and important. Without it, pandas silently drops rows where one of those
is empty, and claims disappear from the total.

| File | One row per |
| --- | --- |
| `kpis.csv` | Age band, region and network status |
| `monthly.csv` | Month, region and network status |
| `paid_to_billed.csv` | Region and network status |
| `network_summary.csv` | Network status |
| `diagnosis_summary.csv` | Diagnosis code |

### Step 4: model

[`model.py`](../src/model.py) makes one row per member and marks the top 10% by total amount as high-cost.
It learns from 80% of members and is scored on the other 20%. Three details are worth knowing:

- **Balanced classes.** Only 1 member in 10 is high-cost, so the rare group is given more weight. Otherwise
  the model learns to say "no" to everyone.
- **A fixed seed.** The random split is the same each time, so a rerun gives the same scores.
- **It can refuse.** With fewer than 55 high-cost members it is not trained, because 20% of them would be
  fewer than 11 people. It also stops if fewer than 11 of the members held back turn out high-cost. The
  report then says "Not trained".

On the live site Acme scores an AUC of 0.98, helped by a column that says who smokes. MedTrust scores 0.50, no
better than a coin toss. Medicare scores 0.78 with the members' chronic conditions, and 0.54 without them.
Accuracy is not shown, because always answering "no" would be right for 90% of members and find nobody.

### Step 5: warehouse and checks

[`dw_load.py`](../src/dw_load.py) copies the data into a star schema in **DuckDB**, a small database in one
file. `fact_claims` is in the middle, with `dim_member`, `dim_provider` and `dim_date` around it.

Why a second database? PostgreSQL is good at taking data in safely. DuckDB is good at adding up many rows
quickly, and one file is easy to open.

Then come the checks, before anything is saved:

- the member, date and claims tables are not empty
- no claim appears twice, and no key is blank
- every claim finds its member, its provider and, if the file has dates, its date
- the claim count and total amount equal PostgreSQL's, in `fact_claims` and in all five CSV files

If one fails, the new tables are thrown away and the last good ones stay. The counts go to
`dw_quality.json`, so the failure can be explained.

### Step 6: report

Our claim is now part of the total on the dashboard. Before drawing, two filters run:

1. **Privacy.** [`privacy.py`](../src/privacy.py) removes groups of fewer than 11 claims, and one more group
   when subtraction would reveal them.
2. **Missing data.** Acme's file has no dates, so there is no monthly chart. The dashboard says "Not shown,
   because the source file lacks the data".

The amount is labelled "Total charges", because that is the word in Acme's file.

## 4. How it runs by itself

**GitHub Actions** starts the pipeline every day at 18:30 UTC. GitHub lends a fresh computer, which is
thrown away afterwards.

```text
18:30 UTC ──► Acme: steps 1 to 6 ─────┐
          └─► MedTrust: steps 1 to 6 ─┴─► build the site ──► changed? ──► publish
                     │
                     └─ a step failed ──► publish nothing, open a GitHub issue
```

- **Each client has its own job**, so one bad file does not hide the other's result.
- **The site carries a fingerprint** of its data and code. If the live site has the same one, nothing is
  published.
- **A failure opens an issue** that names the step and says what to try. The next good run closes it.
- **The site warns you** when no check has passed for 48 hours.

The project also has an **Airflow** setup. Airflow is a scheduler that many companies use. Here it runs
only on your own computer, to show the same steps in that tool.

## 5. How changes are checked

Each pull request starts these jobs:

| Job | In plain words |
| --- | --- |
| `lint` | Searches for saved passwords, checks style and types, looks for risky code |
| `client-analytics` | Runs the whole pipeline on a small made-up file for each client |
| `airflow-smoke` | Starts Airflow and runs one step |
| `coverage` | Runs the tests against a real PostgreSQL. At least 95% of the code must be exercised |
| `sonarcloud` | Sends the results to a code quality service |
| `pr-title` | Checks that the pull request title starts with a type, such as `feat:` or `fix:` |
| `CI Status` | Passes only when the jobs above pass, leaving out `sonarcloud`. A merge needs it |

Coverage alone proves little: code can run without its answer being checked. So the tests also compare the
KPIs with totals worked out by hand
([`test_kpi_values.py`](../tests/integration/test_kpi_values.py)).

## 6. Best practices to take away

You can use these in any data project.

- **Refuse bad data.** Stop with a clear message. A repaired value looks just like a real one later.
- **Leave unknown values empty.** A chart of made-up values looks like a finding.
- **Load all or nothing.** If a step fails halfway, the last good tables stay.
- **Use one run date for every step.** The same day run twice then gives the same result.
- **Compare totals after every move.** Lost or doubled claims show up at once.
- **Test the answer.** A test should compare a KPI with a total worked out by hand, not only check that the
  code runs.
- **Hide small groups.** An average of one claim is one person's bill.
- **Put client differences in settings.** A new client is a new YAML file, not new code.

## 7. Run it yourself

You need [Docker](https://www.docker.com/products/docker-desktop/) and
[VS Code](https://code.visualstudio.com/) with the Dev Containers extension. You do not need a Kaggle
account.

1. Clone the repo, open it in VS Code and choose **Reopen in Container**. The first start takes a few
   minutes. It installs everything and loads 20 made-up claims.
2. In the terminal, run steps 3 to 6:

   ```bash
   make pipeline-local
   ```

3. Read the output. These lines matter most:

   ```text
   [INFO] Loaded 20 joined rows
   [WARNING] Model not trained: Fewer than 55 high-cost members
   [INFO] fact_claims: loaded 20 rows
   [INFO] DW quality checks: {... 'status': 'ok', 'unmatched_totals': 0}
   ```

   The warning is correct: 20 claims are too few for a model.
4. Open the dashboard at <http://localhost:8000>:

   ```bash
   make serve-dashboard
   ```

   Its charts say "Not shown", because 20 claims split into groups leave fewer than 11 in each.
5. Look at a summary file:

   ```bash
   cat outputs/network_summary.csv
   ```

   It has 8 claims out of network and 12 in network. That is 20, the number you started with.

Something small to try: change one amount in `.github/scripts/seed_test_db.py`, run
`python .github/scripts/seed_test_db.py` and then `make pipeline-local`, and find the change in
`outputs/kpis.csv`. Undo it with `git restore .github/scripts/seed_test_db.py`.

[setup.md](setup.md) covers the full Kaggle data and running without a container.

## 8. Where to find things

| You want to | Open |
| --- | --- |
| See how a client's columns are mapped | [`config/kaggle.yaml`](../config/kaggle.yaml), [`config/clients/`](../config/clients/) |
| Change or add a KPI | [`src/transform.py`](../src/transform.py) |
| See the tables | [`src/sql/`](../src/sql/) |
| Understand the nightly run | [`orchestration.md`](orchestration.md) |
| Read every rule and design decision | [`architecture.md`](architecture.md) |
| Understand the privacy rule | [`small-cell-suppression.md`](small-cell-suppression.md) |
| Query the warehouse with SQL | [`notebooks/`](../notebooks/) |

Good files to read first, because they are short: `src/run_date.py`, `src/privacy.py`, then
`src/transform.py`.

## 9. What it does not do

- **It cannot follow a person over time.** The Kaggle files have no member ID, so each row counts as a new
  member. "High-cost member" really means "expensive row".
- **It checks client files strictly, but not Kaggle files.** If Kaggle renames a column such as region,
  it loads as empty and its report disappears without an error.
- **It does not compare the load with the source file.** Totals are checked from PostgreSQL onwards.
- **It keeps no history.** Each run replaces everything.
- **It has no premiums**, so it cannot show a true loss ratio.

[architecture.md](architecture.md#known-limits) has the full list.

## 10. Check yourself

1. MedTrust starts to send `Bill Amt` in place of `paid_usd` in its own CSV. What happens, and what do you
   change?
2. Why does Acme's dashboard have no monthly chart?
3. The transform loses one claim. Which step notices?
4. Tonight's run fails for one client. What does a visitor to the site see tomorrow?
5. Why is the claim stored in PostgreSQL and then again in DuckDB?

Answers:

1. The load stops and names both columns: one is missing and one is unknown. Change the column map in
   `config/clients/client_b.yaml`. No code changes.
2. The file has no dates, and the project does not invent them.
3. The warehouse step. It compares each CSV file with PostgreSQL and stops.
4. The last good figures, with a notice that the latest check found a problem.
5. PostgreSQL protects the data on the way in. DuckDB is quick to query and easy to share as one file.
