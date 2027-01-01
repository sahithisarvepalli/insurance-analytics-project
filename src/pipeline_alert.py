"""Write the GitHub issue body for a failed nightly pipeline run.

The nightly workflow (scheduled-pipeline.yml) calls this when a run fails.
It reads which steps failed (from the GitHub jobs API) and, for warehouse
quality failures, which checks failed (from the dw_quality.json each failing
client uploads). It writes a markdown body that says what broke and what to
do next. The workflow then opens an issue, or comments on the open one.

Usage::

    python -m src.pipeline_alert --jobs jobs.json --failed-dir _failed \\
        --run-url https://github.com/<repo>/actions/runs/<id> --run-number 90 \\
        --out alert.md
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re

from src.paths import safe_path

QA_FILE = "dw_quality.json"

# What to do when a step fails, keyed by the step name in client-analytics.yml.
STEP_FIXES = {
    "Ingest Kaggle dataset": [
        'If the log says a file "is not usable", the dataset changed its layout or values. '
        "Compare the columns it lists with `column_map` in `config/kaggle.yaml` and fix the "
        "mapping, not the check.",
        "If it lists an expected and a found SHA-256, Kaggle has a new version of the file. "
        "Check what changed before updating `pins` in `config/kaggle.yaml`.",
        "Check that the `KAGGLE_USERNAME` and `KAGGLE_KEY` secrets are set and the key has "
        "not expired (Kaggle → Settings → API → Create new token).",
        "Check that the dataset in `config/kaggle.yaml` or the client's YAML still exists "
        "on Kaggle and has not been renamed.",
        "If the error is a timeout or a 5xx from Kaggle, re-run the failed jobs once.",
    ],
    "Read client Kaggle dataset": [
        "Check that `config/clients/<client>.yaml` exists and is valid YAML.",
    ],
    "Run ETL transform": [
        "Look for a missing or renamed column in the log: the source layout may have changed.",
        "Compare the source columns with the mapping in `config/clients/<client>.yaml`.",
        "Reproduce locally: `python -m src.load ...` then `python -m src.transform`.",
    ],
    "Run high-cost member model": [
        "Check that the load step wrote claims, members and providers: the model reads all three.",
        "Too few high-cost members does not fail this step. The report says the model was not trained.",
    ],
    "Load DuckDB data warehouse": [
        "A warehouse quality check failed (see the checks below), or the load itself failed.",
        "Fix the source or the mapping, not the check. Then re-run the workflow.",
    ],
    "Collect pipeline stats": [
        "Check that the warehouse load wrote `dw_quality.json` and the transform CSVs exist.",
    ],
    "Write job summary": [
        "Check the log for a missing CSV or column in `src/job_summary.py`. Reproduce with "
        "`python -m src.job_summary --output-dir outputs/<client> --client <client>`.",
    ],
    "Generate analytics report": [
        "Check the log for a missing summary table or column in `src/report.py`.",
    ],
    "Generate interactive HTML dashboard": [
        "Check the log for a missing column or a package error from `requirements-dashboard.txt`.",
    ],
    "Build Pages site": [
        "Check that every client's report artifact was uploaded and contains "
        "`pipeline_stats.json`.",
    ],
    "Deploy to GitHub Pages": [
        "Check Settings → Pages → Source is set to GitHub Actions.",
        "If the error says the artifact was not found, re-run the failed jobs once.",
    ],
}

_DEFAULT_FIX = ["Open the run log, find the first error, and fix that step."]

# What each warehouse quality check means when it fails, and where to look.
CHECK_FIXES = {
    "dim_member_count": "No members loaded. Check that the member data arrived and the "
    "member columns are mapped in the client's YAML.",
    "dim_date_count": "No dates built. The claim date column is probably missing or in a "
    "format the transform can't read.",
    "fact_claims_count": "No claims loaded. Check the Kaggle download and the claim "
    "column mapping.",
    "fact_claims_dup_claim_id": "The same claim_id appears more than once. Check whether "
    "the source sent duplicates or the claim ID is mapped to a column that isn't unique.",
    "missing_member_refs": "Some claims point to members that aren't in dim_member. Check "
    "that the member data is complete and both sides map the same ID column.",
    "missing_provider_refs": "Some claims point to providers that aren't in dim_provider. "
    "Check that the provider data is complete and the provider ID is mapped the same way.",
    "missing_date_refs": "Some claim dates have no row in dim_date. Check the claim date "
    "format and the date range dim_date builds.",
    "null_member_pk": "Some members have a blank ID. Check the member ID mapping.",
    "null_provider_pk": "Some providers have a blank ID. Check the provider ID mapping.",
    "null_date_pk": "dim_date has a blank key. Check how claim dates are parsed.",
    "unmatched_totals": "Some outputs have a different claim count or paid total from PostgreSQL. "
    "The run log names them. Check whether `src/transform.py` drops claims, for example in a join "
    "or a `groupby` on a blank value.",
}

# Checks where the count must be above zero; the rest must be exactly zero.
_POSITIVE_CHECKS = {"dim_member_count", "dim_date_count", "fact_claims_count"}


def failed_steps(jobs: dict) -> list[tuple[str, str]]:
    """Return (job name, step name) for each failed step in a GitHub jobs API response."""
    failed = []
    for job in jobs.get("jobs", []):
        if job.get("conclusion") != "failure":
            continue
        steps = [s["name"] for s in job.get("steps", []) if s.get("conclusion") == "failure"]
        for step in steps or ["(no step reported)"]:
            failed.append((job.get("name", "?"), step))
    return failed


def failing_checks(checks: dict) -> list[tuple[str, int]]:
    """Return (check key, value) for each warehouse check that failed."""
    out = []
    for key in CHECK_FIXES:
        value = checks.get(key)
        if value is None:
            continue
        bad = value <= 0 if key in _POSITIVE_CHECKS else value != 0
        if bad:
            out.append((key, int(value)))
    return out


def quality_failures(failed_dir: str) -> dict[str, list[tuple[str, int]]]:
    """Read each failing client's dw_quality.json. Folder names look like 'failed-client_a-run90'."""
    result: dict[str, list[tuple[str, int]]] = {}
    root = pathlib.Path(failed_dir)
    if not root.is_dir():
        return result
    for qa_path in sorted(root.glob(f"*/{QA_FILE}")):
        match = re.match(r"failed-(.+?)-run\d+", qa_path.parent.name)
        client = match.group(1) if match else qa_path.parent.name
        checks = json.loads(qa_path.read_text(encoding="utf-8")).get("checks", {})
        bad = failing_checks(checks)
        if bad:
            result[client] = bad
    return result


def build_issue_body(
    steps: list[tuple[str, str]],
    checks: dict[str, list[tuple[str, int]]],
    run_url: str,
    run_number: str,
) -> str:
    """Markdown body for the failure issue: what failed, and what to do."""
    lines = [
        f"Nightly pipeline [run #{run_number}]({run_url}) failed. "
        "Nothing was deployed, so the live site still shows the last good run.",
        "",
        "## What failed",
    ]
    if steps:
        lines += [f"- **{job}**, step **{step}**" for job, step in steps]
    else:
        lines.append("- No failed step was reported. Open the run log.")

    if checks:
        lines += ["", "## Warehouse quality checks that failed"]
        for client, bad in checks.items():
            for key, value in bad:
                lines.append(f"- `{client}` · `{key}` = {value}: {CHECK_FIXES[key]}")

    lines += ["", "## What to do"]
    seen: set[str] = set()
    for _, step in steps:
        if step in seen:
            continue
        seen.add(step)
        lines.append(f"**{step}**")
        lines += [f"- {fix}" for fix in STEP_FIXES.get(step, _DEFAULT_FIX)]
    if not steps:
        lines += [f"- {fix}" for fix in _DEFAULT_FIX]
    lines += [
        "",
        "When it's fixed, run **Actions → Scheduled Pipeline → Run workflow**. "
        "This issue closes itself on the next successful run.",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--jobs", required=True, help="JSON from the GitHub 'list jobs' API.")
    ap.add_argument("--failed-dir", default="_failed")
    ap.add_argument("--run-url", required=True)
    ap.add_argument("--run-number", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    jobs = json.loads(pathlib.Path(safe_path(args.jobs)).read_text(encoding="utf-8"))
    body = build_issue_body(
        failed_steps(jobs),
        quality_failures(safe_path(args.failed_dir)),
        args.run_url,
        args.run_number,
    )
    pathlib.Path(safe_path(args.out)).write_text(body, encoding="utf-8")


if __name__ == "__main__":
    main()
