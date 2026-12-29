# Small cell suppression

A total can give away one person's data when the group behind it is very small. Small cell
suppression means hiding those groups before a report is published.

## The problem we had

The MedTrust dashboard showed paid totals per hospital per month. One point read:

| Hospital | Month | Claims | Paid |
| -------- | ----- | -----: | ---: |
| Inc Brown | December 2023 | 1 | $8,330.81 |

With one claim, the "total" is one patient's exact bill. Anyone who knows that a person was treated
there that month learns what it cost, although the chart shows no name. The data here is a public
Kaggle dataset, so nobody was exposed. With real claims this would be a privacy breach.

## The rule

Never show a group with fewer than 11 claims. The limit follows the US Medicare
[cell suppression policy](https://www.hhs.gov/guidance/document/cms-cell-suppression-policy), which
does not allow a count of 1 to 10 to be published, directly or through a percentage or formula that
reveals it.

## The part that is easy to miss

Hiding only the small group is often not enough, because the reader can subtract:

| Region | Claims | Hide only the small group | Hide one more |
| ------ | -----: | ------------------------: | ------------: |
| A | 10 | hidden | hidden |
| B | 20 | 20 | hidden |
| C | 50 | 50 | 50 |
| **Total** | **80** | **80** | **80** |

In the third column, 80 − 20 − 50 = 10, so A is not hidden at all. Hiding B as well leaves only
"A and B together have 30 claims". This is called complementary suppression.

## How the code does it

`suppress_small_groups` in `src/privacy.py`:

1. Drops each group with fewer than 11 claims.
2. If the dropped groups add up to fewer than 11 claims, drops the next smallest group too.
3. For nested groups, such as network status inside a region, repeats both steps inside each outer
   group.

| Where | What changes |
| ----- | ------------ |
| Dashboard, Monthly Trends | One line for all regions combined if any region's month is too small. Otherwise one line per region |
| Dashboard, other charts | Small groups are left out, with a note under the chart |
| Dashboard, Providers and Chronic Conditions | A group counts as its claims or its members, whichever is fewer, because many claims can belong to one person. Providers use that count in both steps above. Conditions overlap, because a member counts under each, so they never add up to a total and only step 1 applies |
| Workflow job summary | Same rule, and at most 20 rows per table |
| Workflow artifacts | A live run uploads only the dashboard and row counts, because anyone signed in to GitHub can download artifacts of a public repository |

Combining groups is often better than hiding them. Most hospital months at MedTrust have one to three
claims, so hiding them would leave an almost empty chart. Combined, each month still shows a trend.

## What it does not cover

- **Local files.** The CSVs, Excel workbook and DuckDB file keep every group, and the warehouse has one
  row per claim. Do not share them outside the client.
- **Claims, not people.** The limit counts claims. One patient with 11 claims in a group would pass.
  Real data should count distinct members as well.
- **Combining different tables.** Each table is checked on its own. Reports that split the same
  claims in several ways need a check across all of them.
