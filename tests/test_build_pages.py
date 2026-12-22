"""Unit tests for src.build_pages — the GitHub Pages hub site.

Tests verify that:
- collect_stats reads transform, model and quality outputs into one JSON file.
- check_results marks each quality check pass / fail / not run correctly.
- gather_clients finds client folders by artifact name and reads their stats.
- build_site copies only dashboards and writes an index with every client.
- The claim-count comparison says when counts match and when they differ.
- Client names are HTML-escaped.
- Clients see only headline figures; diagnostics are encrypted with the passkey.
- Command-line folders must stay inside the project folder.
- The data fingerprint ignores timestamps but changes with data or site code.
- The page reads the nightly runs to show the last data check.
"""

from __future__ import annotations

import json
import pathlib

import pandas as pd
import pytest
from cryptography.exceptions import InvalidTag

from src.build_pages import (
    QA_FILE,
    STATS_FILE,
    RunInfo,
    build_diagnostics_html,
    build_index_html,
    build_site,
    check_results,
    collect_stats,
    compute_fingerprint,
    decrypt_diagnostics,
    encrypt_diagnostics,
    gather_clients,
    main,
)

_GOOD_CHECKS = {
    "dim_member_count": 10,
    "dim_provider_count": 3,
    "dim_date_count": 5,
    "fact_claims_count": 20,
    "fact_claims_dup_claim_id": 0,
    "missing_member_refs": 0,
    "missing_provider_refs": 0,
    "missing_date_refs": 0,
    "null_member_pk": 0,
    "null_provider_pk": 0,
    "null_date_pk": 0,
    "unmatched_totals": 0,
    "status": "ok",
}


def _write_outputs(folder: pathlib.Path, claims: int = 20) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {"region": ["N", "S"], "claims": [claims - 5, 5], "paid_total": [100.0, 50.5]}
    ).to_csv(folder / "kpis.csv", index=False)
    pd.DataFrame({"month": ["2024-01"], "claims": [claims]}).to_csv(
        folder / "monthly.csv", index=False
    )
    (folder / "model_metrics.csv").write_text("measure,result,meaning\nAUC,0.95,x\n")
    (folder / QA_FILE).write_text(json.dumps({"generated_at": "x", "checks": _GOOD_CHECKS}))


def test_collect_stats_writes_json(tmp_path):
    _write_outputs(tmp_path)
    stats = collect_stats(str(tmp_path), "client_a", "Acme")

    saved = json.loads((tmp_path / STATS_FILE).read_text())
    assert saved == stats
    assert stats["transform"]["claims_in_kpis"] == 20
    assert stats["transform"]["paid_total"] == 150.5
    assert stats["transform"]["files"] == {"kpis.csv": 2, "monthly.csv": 1}
    assert stats["model"] == {"label": "AUC", "result": "0.95"}
    assert stats["quality"]["checks"]["fact_claims_count"] == 20
    assert stats["postgres"] == {}


def test_collect_stats_handles_missing_files(tmp_path):
    stats = collect_stats(str(tmp_path), "client_a", "Acme")
    assert stats["transform"] == {"files": {}}
    assert stats["model"] == {}
    assert stats["quality"] == {}


def test_check_results_pass_fail_and_missing():
    checks = dict(_GOOD_CHECKS, missing_member_refs=3)
    del checks["null_date_pk"]
    rows = {label: (value, ok) for label, value, ok in check_results({"checks": checks})}

    assert rows["fact_claims is not empty"] == (20, True)
    assert rows["Every claim's member exists in dim_member"] == (3, False)
    assert rows["No NULL keys in dim_date"] == (None, None)


def test_check_results_empty_table_fails():
    rows = check_results({"checks": dict(_GOOD_CHECKS, fact_claims_count=0)})
    assert ("fact_claims is not empty", 0, False) in rows


def test_gather_clients_reads_artifact_folders(tmp_path):
    a = tmp_path / "report-client_a-run12"
    _write_outputs(a)
    collect_stats(str(a), "client_a", "Acme")
    (a / "dashboard.html").write_text("<html>a</html>")
    (tmp_path / "report-client_b-run12").mkdir()  # failed client: no files

    clients = gather_clients(str(tmp_path))

    assert [c["client"] for c in clients] == ["client_a", "client_b"]
    assert clients[0]["client_name"] == "Acme"
    assert "dashboard_path" in clients[0]
    assert clients[1]["client_name"] == "Client B"
    assert "dashboard_path" not in clients[1]


def test_gather_clients_missing_dir(tmp_path):
    assert gather_clients(str(tmp_path / "nope")) == []


def test_build_site_publishes_only_html(tmp_path):
    art = tmp_path / "art" / "report-client_a-run7"
    _write_outputs(art)
    collect_stats(str(art), "client_a", "Acme")
    (art / "dashboard.html").write_text("<html>dash</html>")
    pages = tmp_path / "pages"

    build_site(
        str(tmp_path / "art"),
        str(pages),
        run=RunInfo(repo="me/repo", run_id="99", run_number="7"),
        passkey=_PASSKEY,
    )

    published = sorted(str(p.relative_to(pages)) for p in pages.rglob("*") if p.is_file())
    assert published == ["client_a/dashboard.html", "index.html"]
    index = (pages / "index.html").read_text()
    assert 'href="client_a/dashboard.html"' in index
    assert "actions/runs/99" not in index  # run link is service-only
    diagnostics = decrypt_diagnostics(_diag_blob(index), _PASSKEY)
    assert "https://github.com/me/repo/actions/runs/99" in diagnostics
    assert "Workflow run #7" in diagnostics


def test_count_compare_match_and_differ():
    base = {
        "client": "client_a",
        "client_name": "Acme",
        "postgres": {"claim": 20},
        "transform": {"claims_in_kpis": 20},
        "quality": {"checks": _GOOD_CHECKS},
    }
    assert "counts match" in build_diagnostics_html([base])

    differ = dict(base, postgres={"claim": 21})
    assert "counts differ" in build_diagnostics_html([differ])


def test_index_escapes_client_name():
    html = build_index_html([{"client": "c", "client_name": "<script>x</script>"}])
    assert "<script>x</script>" not in html
    assert "&lt;script&gt;x&lt;/script&gt;" in html


def test_index_with_no_clients():
    assert "No client results in this run." in build_index_html([])


def test_main_site_rejects_path_outside_project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError):
        main(["site", "--artifacts-dir", "../elsewhere", "--pages-dir", "pages"])


def test_main_site_builds_inside_project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "_artifacts").mkdir()
    main(["site", "--artifacts-dir", "_artifacts", "--pages-dir", "pages"])
    assert (tmp_path / "pages" / "index.html").exists()


_PASSKEY = "test-service-passkey"


def _client(**overrides):
    client = {
        "client": "client_a",
        "client_name": "Acme",
        "postgres": {"claim": 20},
        "transform": {"claims_in_kpis": 20, "paid_total": 150.5},
        "quality": {"checks": _GOOD_CHECKS},
        "dashboard_path": "x",
    }
    client.update(overrides)
    return client


def _diag_blob(html: str) -> dict:
    raw = html.split('<script type="application/json" id="diag-data">', 1)[1]
    return json.loads(raw.split("</script>", 1)[0])


def test_client_view_shows_only_figures():
    html = build_index_html([_client()], passkey=_PASSKEY)

    assert "$150.50" in html
    assert "$7.53" in html  # 150.5 / 20
    assert 'href="client_a/dashboard.html"' in html
    for hidden in ("fact_claims", "Postgres", "data checks", "counts match", "under review"):
        assert hidden not in html


def test_client_view_flags_failed_checks():
    client = _client(quality={"checks": dict(_GOOD_CHECKS, missing_member_refs=2)})
    assert "under review" in build_index_html([client])


def test_diagnostics_open_only_with_the_passkey():
    blob = _diag_blob(build_index_html([_client()], passkey=_PASSKEY))
    diagnostics = decrypt_diagnostics(blob, _PASSKEY)

    assert "fact_claims" in diagnostics
    assert "counts match" in diagnostics
    assert "11 of 11 passed" in diagnostics
    with pytest.raises(InvalidTag):
        decrypt_diagnostics(blob, "wrong-passkey")


def test_no_passkey_means_no_diagnostics_at_all():
    html = build_index_html([_client()])
    assert "Service login" not in html
    assert "diag-data" not in html
    assert "fact_claims" not in html


def test_encrypt_uses_fresh_salt_each_time():
    a = encrypt_diagnostics("x", _PASSKEY)
    b = encrypt_diagnostics("x", _PASSKEY)
    assert a["salt"] != b["salt"]
    assert a["data"] != b["data"]


def test_run_info_from_env(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "me/repo")
    monkeypatch.setenv("GITHUB_RUN_ID", "5")
    monkeypatch.setenv("GITHUB_RUN_NUMBER", "3")
    assert RunInfo.from_env() == RunInfo(repo="me/repo", run_id="5", run_number="3")


def _fingerprint_artifacts(root: pathlib.Path, claims: int = 20) -> pathlib.Path:
    art = root / "art" / "report-client_a-run7"
    _write_outputs(art, claims=claims)
    collect_stats(str(art), "client_a", "Acme")
    return root / "art"


def test_fingerprint_ignores_timestamps_and_dashboard(tmp_path):
    art = _fingerprint_artifacts(tmp_path)
    first = compute_fingerprint(str(art), site_sources=())

    folder = art / "report-client_a-run7"
    stats = json.loads((folder / STATS_FILE).read_text())
    stats["generated_at"] = "2099-01-01T00:00:00Z"
    (folder / STATS_FILE).write_text(json.dumps(stats))
    (folder / "dashboard.html").write_text("<div id='random-plotly-id'></div>")

    assert compute_fingerprint(str(art), site_sources=()) == first


def test_fingerprint_changes_with_data(tmp_path):
    same = compute_fingerprint(str(_fingerprint_artifacts(tmp_path / "a")), site_sources=())
    again = compute_fingerprint(str(_fingerprint_artifacts(tmp_path / "b")), site_sources=())
    other = compute_fingerprint(
        str(_fingerprint_artifacts(tmp_path / "c", claims=21)), site_sources=()
    )
    assert same == again
    assert same != other


def test_fingerprint_changes_when_only_a_csv_value_does(tmp_path):
    """The site is built without the CSVs, so their hash travels in the stats."""
    before = _fingerprint_artifacts(tmp_path / "a")
    after = tmp_path / "b" / "art"
    folder = after / "report-client_a-run7"
    _write_outputs(folder)
    csv = folder / "monthly.csv"
    csv.write_text(csv.read_text().replace("2024-01", "2024-02"))
    collect_stats(str(folder), "client_a", "Acme")
    for path in [*before.rglob("*.csv"), *after.rglob("*.csv")]:
        path.unlink()
    assert compute_fingerprint(str(before), ()) != compute_fingerprint(str(after), ())


def test_fingerprint_changes_with_site_code(tmp_path):
    art = str(_fingerprint_artifacts(tmp_path))
    code = tmp_path / "site.py"
    code.write_text("v1")
    v1 = compute_fingerprint(art, site_sources=(str(code),))
    code.write_text("v2")
    assert compute_fingerprint(art, site_sources=(str(code),)) != v1


def test_index_carries_fingerprint_and_health_check():
    html = build_index_html([_client()], run=RunInfo(repo="me/repo"), fingerprint="abc123")
    assert '<meta name="data-fingerprint" content="abc123"/>' in html
    assert (
        "https://api.github.com/repos/me/repo/actions/workflows/scheduled-pipeline.yml/runs" in html
    )
    assert 'id="check-failed"' in html


def test_main_site_writes_fingerprint_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _fingerprint_artifacts(tmp_path)
    main(
        [
            "site",
            "--artifacts-dir",
            "art",
            "--pages-dir",
            "pages",
            "--fingerprint-file",
            "fingerprint.txt",
        ]
    )
    fingerprint = (tmp_path / "fingerprint.txt").read_text().strip()
    assert len(fingerprint) == 64
    assert f'content="{fingerprint}"' in (tmp_path / "pages" / "index.html").read_text()
