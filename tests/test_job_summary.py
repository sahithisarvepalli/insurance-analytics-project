"""The job summary page is public, so it must show totals but never a small group."""

from __future__ import annotations

import pandas as pd

from src.job_summary import build_summary, main


def _write(out, name, rows):
    pd.DataFrame(rows).to_csv(out / f"{name}.csv", index=False)


def _outputs(tmp_path):
    _write(
        tmp_path,
        "kpis",
        {
            "age_band": ["19-30", "31-45", "31-45"],
            "member_region": ["East", "West", "Tiny"],
            "in_network": [True, True, True],
            "claims": [40, 30, 3],
            "paid_total": [4000.0, 3000.0, 999.0],
            "paid_avg": [100.0, 100.0, 333.0],
        },
    )
    _write(
        tmp_path,
        "network_summary",
        {
            "in_network": [True],
            "claims": [73],
            "paid_total": [7999.0],
            "paid_avg": [109.58],
            "utilization_pct": [100.0],
        },
    )


def test_totals_are_shown_and_small_groups_are_not(tmp_path):
    _outputs(tmp_path)
    text = build_summary("client_a", str(tmp_path))
    assert "| Total Claims | 73 |" in text
    assert "| Total paid amount | $7,999.00 |" in text
    assert "East" in text
    # Tiny has 3 claims, and hiding only Tiny would give it away as the total minus the rest.
    assert "Tiny" not in text and "West" not in text


def test_a_summary_the_source_has_no_data_for_is_named(tmp_path):
    _outputs(tmp_path)
    _write(
        tmp_path,
        "paid_to_billed",
        {
            "member_region": ["East"],
            "in_network": [True],
            "claims": [40],
            "billed_total": [None],
            "allowed_total": [None],
            "paid_total": [4000.0],
            "paid_to_billed_pct": [None],
            "allowed_ratio_pct": [None],
        },
    )
    text = build_summary("client_a", str(tmp_path))
    assert "lacks the data: paid to billed." in text


def test_main_appends_to_the_step_summary(tmp_path, monkeypatch):
    out = tmp_path / "out"
    out.mkdir()
    _outputs(out)
    summary = tmp_path / "summary.md"
    summary.write_text("earlier step\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    main(["--output-dir", "out", "--client", "client_a"])
    text = summary.read_text(encoding="utf-8")
    assert text.startswith("earlier step\n## 📊 Analytics Dashboard — client_a")
