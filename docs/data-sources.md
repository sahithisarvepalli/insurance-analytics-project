# Data sources, licences and privacy

Every client on the live site uses a public Kaggle dataset. The nightly run downloads each file, and
only totals are published. No source file is committed or shared from this repo.

| Client | Kaggle dataset | Licence on Kaggle | What it is |
| ------ | -------------- | ----------------- | ---------- |
| Acme Health Plans | [mirichoi0218/insurance](https://www.kaggle.com/datasets/mirichoi0218/insurance) | DbCL 1.0 (open) | Textbook sample of insurance charges. No IDs or names |
| MedTrust Group | [prasad22/healthcare-dataset](https://www.kaggle.com/datasets/prasad22/healthcare-dataset) | CC0 1.0 (public domain) | Synthetic hospital admissions |
| Medicare Synthetic 2009 | [rohitrox/healthcare-provider-fraud-detection-analysis](https://www.kaggle.com/datasets/rohitrox/healthcare-provider-fraud-detection-analysis) | CC0 1.0 (public domain) | Synthetic Medicare claims |

The client names are made up. No real insurer or hospital group is described.

## Medicare Synthetic 2009

A licence on Kaggle is what the uploader chose, so the original source was checked too. The file is a
copy of the
[CMS 2008-2010 DE-SynPUF](https://www.cms.gov/data-research/statistics-trends-and-reports/medicare-claims-synthetic-public-use-files/cms-2008-2010-data-entrepreneurs-synthetic-public-use-file-de-synpuf),
synthetic claims that CMS, the US Medicare agency, describes as being "in the public domain".

On 28 December 2026 the Kaggle files were compared with samples 1 and 6 of the CMS files:

| Compared | Result |
| -------- | ------ |
| Members: birth date, sex, race, state, county and 11 conditions | All 148,072 match |
| The same, plus four yearly amounts | 141,463 match. The rest differ in the amounts |
| Inpatient claims: dates, amount and 10 diagnoses | 38,418 of 40,474 match |
| Outpatient claims: dates, amount and 10 diagnoses | 479,434 of 517,737 match |

So no member is a real patient. The claims that did not match differ from the CMS copy in at least one of
those fields; the reason is not known.

**What is left out, and why**

| Left out | Why |
| -------- | --- |
| `PotentialFraud`, a yes/no label per provider | It is not in the CMS files and its origin is unknown. Publishing it would call providers fraudulent without evidence |
| Race, county, date of death and physician IDs | No report needs them |
| Procedure codes | The file dropped leading zeros, so code 66 could be 66 or 00.66. Only 4% of claims have one |
| The dataset's `Test_` files | The training files alone are a complete, linked set of claims |

**How to read the figures.** CMS warns that synthetic data must not be used to draw conclusions about
the real Medicare population. The dashboard says so at the top. The text is `data_note` in
`config/clients/client_c.yaml`.

## Rules for every source

- Each file is pinned by its row count and SHA-256 in `pins` in `config/kaggle.yaml`, the same files
  sas-analytics-project pins. Kaggle serves the newest version, so a changed file stops the load
  instead of changing the published figures. To take a new version, check what changed, then update
  the pin with `sha256sum <file>` and its row count. A file already in `data/kaggle/` is not downloaded
  again, so delete it first.
- Published pages hide groups with fewer than 11 claims. Provider and condition charts also hide groups
  with fewer than 11 members ([why](small-cell-suppression.md)).
- These rules make the site safe for public data. They do not make this repo ready for real patient
  data, which would need access control, encryption, audit logs and an agreement with the data owner.

## Add a source

1. Find the original source. The uploader's licence is not enough.
2. Check that the licence allows this use, and that no record describes a real person.
3. Load only the columns a report needs.
4. Pin every file it loads in `config/kaggle.yaml`. A test fails on a file without a pin.
5. Add a row to the table above, and a `data_note` if readers could mistake the data for real.
