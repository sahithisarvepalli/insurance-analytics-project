"""Build the GitHub Pages site that shows how the pipeline ran.

Two steps, both run in client-analytics.yml:

1. ``stats`` runs inside each client's analytics job, after the DuckDB load.
   It collects row counts from every stage (Postgres, transform outputs,
   DuckDB warehouse) plus the quality check results, and writes them to
   ``pipeline_stats.json`` in the client's output folder.

2. ``site`` runs in the publish job. It reads each client's
   ``pipeline_stats.json`` and ``dashboard.html`` from the downloaded
   artifacts and writes the Pages folder: one ``index.html`` hub page plus
   each client's dashboard. Only HTML is published, never raw data files.
   The page carries a fingerprint of its data, so the workflow can skip the
   deploy when nothing changed, and reads the latest nightly run from GitHub's
   API to show when the data was last checked.
   Pipeline diagnostics are encrypted with the DIAGNOSTICS_PASSKEY secret and
   open only from the page's "Service login" button.

Usage::

    python -m src.build_pages stats --output-dir outputs/client_a \\
        --client client_a --client-name "Acme Health Plans"
    python -m src.build_pages site --artifacts-dir _artifacts --pages-dir pages
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import logging
import os
import pathlib
import re
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from html import escape

import pandas as pd
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from sqlalchemy import text

from src.paths import safe_path
from src.source_data import DEFAULT_AMOUNT, read_amount_name

logger = logging.getLogger(__name__)

STATS_FILE = "pipeline_stats.json"
QA_FILE = "dw_quality.json"

# Postgres tables written by src/load.py (schema "insurance"). Fixed SQL, no
# string building, so nothing outside this file can change the query.
_PG_COUNT_SQL = {
    "member": "SELECT COUNT(*) FROM insurance.member",
    "provider": "SELECT COUNT(*) FROM insurance.provider",
    "claim": "SELECT COUNT(*) FROM insurance.claim",
}

# Transform outputs written by src/transform.py.
_TRANSFORM_FILES = (
    "kpis.csv",
    "monthly.csv",
    "paid_to_billed.csv",
    "network_summary.csv",
    "diagnosis_summary.csv",
)

# The quality checks src/dw_load.py runs before it commits, in plain words.
# Each entry: (key in dw_quality.json, label, rule). Rule "zero" means the
# value must be 0; rule "positive" means the table must not be empty.
QUALITY_CHECKS = (
    ("dim_member_count", "dim_member is not empty", "positive"),
    ("dim_date_count", "dim_date is not empty", "positive"),
    ("fact_claims_count", "fact_claims is not empty", "positive"),
    ("fact_claims_dup_claim_id", "No duplicate claim_id in fact_claims", "zero"),
    ("missing_member_refs", "Every claim's member exists in dim_member", "zero"),
    ("missing_provider_refs", "Every claim's provider exists in dim_provider", "zero"),
    ("missing_date_refs", "Every claim date the source has exists in dim_date", "zero"),
    ("null_member_pk", "No NULL keys in dim_member", "zero"),
    ("null_provider_pk", "No NULL keys in dim_provider", "zero"),
    ("null_date_pk", "No NULL keys in dim_date", "zero"),
    ("unmatched_totals", "Claim counts and paid totals match at every stage", "zero"),
)


@dataclass(frozen=True)
class RunInfo:
    """Which GitHub Actions run built the site (used for links)."""

    repo: str = ""
    run_id: str = ""
    run_number: str = "?"

    @classmethod
    def from_env(cls) -> RunInfo:
        return cls(
            repo=os.getenv("GITHUB_REPOSITORY", ""),
            run_id=os.getenv("GITHUB_RUN_ID", ""),
            run_number=os.getenv("GITHUB_RUN_NUMBER", "?"),
        )


# Data older than this many hours gets a warning banner on the hub page.
STALE_AFTER_HOURS = 48

# The workflow whose runs the page reads to show the latest data check.
HEALTH_WORKFLOW = "scheduled-pipeline.yml"

# Source files that change how the site looks. A change to any of them gives
# a new fingerprint, so the next run deploys even if the data is the same.
SITE_SOURCES = (
    "src/build_pages.py",
    "src/generate_html_report.py",
    "src/privacy.py",
    "src/source_data.py",
)


# ─────────────────────────────────────────────────────────────────────────────
# Step 1: collect stats for one client
# ─────────────────────────────────────────────────────────────────────────────


def _postgres_counts(engine) -> dict[str, int]:
    """Count rows in each Postgres table the load step wrote."""
    counts = {}
    with engine.connect() as con:
        for table, sql in _PG_COUNT_SQL.items():
            counts[table] = int(con.execute(text(sql)).scalar() or 0)
    return counts


def _transform_stats(output_dir: str) -> dict:
    """Summarise the CSV files the transform step wrote."""
    files = {}
    for name in _TRANSFORM_FILES:
        path = os.path.join(output_dir, name)
        if os.path.exists(path):
            files[name] = len(pd.read_csv(path))
    stats: dict = {"files": files}
    kpis_path = os.path.join(output_dir, "kpis.csv")
    if os.path.exists(kpis_path):
        kpis = pd.read_csv(kpis_path)
        stats["claims_in_kpis"] = int(kpis["claims"].sum())
        stats["paid_total"] = round(float(kpis["paid_total"].sum()), 2)
    return stats


def _model_stats(output_dir: str) -> dict:
    """Read the first model measure: the AUC, or that no model was trained."""
    path = os.path.join(output_dir, "model_metrics.csv")
    if not os.path.exists(path):
        return {}
    first = pd.read_csv(path, dtype=str).iloc[0]
    return {"label": first["measure"], "result": first["result"]}


def _quality_stats(output_dir: str) -> dict:
    """Read the quality check results written by src.dw_load."""
    path = os.path.join(output_dir, QA_FILE)
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _data_hash(output_dir: str) -> str:
    """Return a SHA-256 of every CSV, so the site can tell that data changed without the files."""
    digest = hashlib.sha256()
    for path in sorted(pathlib.Path(output_dir).glob("*.csv")):
        digest.update(f"{path.name}\n".encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def collect_stats(output_dir: str, client: str, client_name: str, engine=None) -> dict:
    """Gather row counts and check results for one client run.

    ``engine`` is a SQLAlchemy engine for the project Postgres. When it is
    None, Postgres counts are left out (useful in unit tests).
    """
    stats = {
        "client": client,
        "client_name": client_name,
        "generated_at": _utc_now(),
        "amount_name": read_amount_name(output_dir),
        "postgres": _postgres_counts(engine) if engine is not None else {},
        "transform": _transform_stats(output_dir),
        "model": _model_stats(output_dir),
        "quality": _quality_stats(output_dir),
        "data_hash": _data_hash(output_dir),
    }
    dest = os.path.join(output_dir, STATS_FILE)
    with open(dest, "w", encoding="utf-8") as fh:
        json.dump(stats, fh, indent=2)
    logger.info("Pipeline stats written → %s", dest)
    return stats


# ─────────────────────────────────────────────────────────────────────────────
# Step 2: build the Pages site from every client's artifacts
# ─────────────────────────────────────────────────────────────────────────────


def _readable_time(iso: str) -> str:
    """'2026-12-07T12:00:00Z' -> '07 Dec 2026, 12:00 UTC'. Falls back to the input."""
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).strftime("%d %b %Y, %H:%M UTC")
    except ValueError:
        return iso


def _utc_now() -> str:
    return datetime.now(tz=UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _client_from_dir(name: str) -> str:
    """Turn an artifact folder name like 'report-client_a-run12' into 'client_a'."""
    match = re.match(r"report-(.+?)-run\d+", name)
    return match.group(1) if match else name


def gather_clients(artifacts_dir: str) -> list[dict]:
    """Find every client folder under *artifacts_dir* and read its stats.

    Each returned dict has the client's stats (may be empty) plus
    ``dashboard_path`` when a dashboard.html exists.
    """
    clients: list[dict] = []
    root = pathlib.Path(artifacts_dir)
    if not root.is_dir():
        return clients
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        stats_path = folder / STATS_FILE
        stats = json.loads(stats_path.read_text(encoding="utf-8")) if stats_path.exists() else {}
        stats.setdefault("client", _client_from_dir(folder.name))
        stats.setdefault("client_name", stats["client"].replace("_", " ").title())
        dashboard = folder / "dashboard.html"
        if dashboard.exists():
            stats["dashboard_path"] = str(dashboard)
        clients.append(stats)
    return clients


def check_results(quality: dict) -> list[tuple[str, int | None, bool | None]]:
    """Return (label, value, passed) for each quality check.

    ``passed`` is None when the value is missing from the run's results.
    """
    checks = quality.get("checks", {})
    rows: list[tuple[str, int | None, bool | None]] = []
    for key, label, rule in QUALITY_CHECKS:
        value = checks.get(key)
        if value is None:
            rows.append((label, None, None))
            continue
        passed = value > 0 if rule == "positive" else value == 0
        rows.append((label, int(value), passed))
    return rows


def _fmt(value) -> str:
    if value is None:
        return "–"
    if isinstance(value, float):
        return f"{value:,.2f}"
    if isinstance(value, int):
        return f"{value:,}"
    return escape(str(value))


def _money(value: float | None) -> str:
    return f"${value:,.2f}" if value is not None else "–"


def _status_icon(passed: bool | None) -> str:
    if passed is None:
        return '<span class="na">not run</span>'
    return '<span class="ok">pass</span>' if passed else '<span class="bad">fail</span>'


def _stage_rows(client: dict) -> str:
    """One row per pipeline stage, with the row counts that stage produced."""
    pg = client.get("postgres", {})
    tr = client.get("transform", {})
    model = client.get("model", {})
    checks = client.get("quality", {}).get("checks", {})
    files = tr.get("files", {})

    stages = [
        (
            "1. Ingest + load",
            "Client YAML maps source columns → Postgres <code>insurance</code> schema",
            f"{_fmt(pg.get('claim'))} claims · {_fmt(pg.get('member'))} members · "
            f"{_fmt(pg.get('provider'))} providers",
        ),
        (
            "2. Transform",
            "pandas aggregates claims into KPI, monthly, paid-to-billed, network and diagnosis tables",
            f"{len(files)} output tables · {_fmt(tr.get('claims_in_kpis'))} claims counted in KPIs",
        ),
        (
            "3. Model",
            "Logistic regression flags likely high-cost members",
            escape(model.get("label", "–"))
            + (f": <strong>{escape(model['result'])}</strong>" if model else ""),
        ),
        (
            "4. Warehouse",
            "DuckDB star schema loaded from Postgres, then quality checks run",
            f"{_fmt(checks.get('fact_claims_count'))} fact rows · "
            f"{_fmt(checks.get('dim_member_count'))} members · "
            f"{_fmt(checks.get('dim_provider_count'))} providers · "
            f"{_fmt(checks.get('dim_date_count'))} dates",
        ),
        (
            "5. Report",
            "Excel summary and this interactive Plotly dashboard",
            "dashboard published" if client.get("dashboard_path") else "no dashboard",
        ),
    ]
    return "\n".join(
        f"<tr><th>{name}</th><td>{what}</td><td>{result}</td></tr>" for name, what, result in stages
    )


def _count_compare(client: dict) -> str:
    """Show claim counts side by side at each stage.

    For display only. The warehouse load is what stops a run whose totals
    differ (src/dw_load.unmatched_totals).
    """
    pg_claims = client.get("postgres", {}).get("claim")
    kpi_claims = client.get("transform", {}).get("claims_in_kpis")
    fact_claims = client.get("quality", {}).get("checks", {}).get("fact_claims_count")
    values = [v for v in (pg_claims, kpi_claims, fact_claims) if v is not None]
    if len(values) < 2:
        note = '<span class="na">not enough stages reported</span>'
    elif len(set(values)) == 1:
        note = '<span class="ok">counts match</span>'
    else:
        note = '<span class="bad">counts differ</span>'
    return (
        "<p class='compare'>Claims at each stage: "
        f"Postgres <strong>{_fmt(pg_claims)}</strong> → "
        f"transform KPIs <strong>{_fmt(kpi_claims)}</strong> → "
        f"DuckDB fact_claims <strong>{_fmt(fact_claims)}</strong> · {note}</p>"
    )


def _client_summary(client: dict) -> str:
    """Client-facing card: headline figures, one data-check line, dashboard link."""
    cid = escape(client["client"])
    name = escape(client["client_name"])
    tr = client.get("transform", {})
    claims = tr.get("claims_in_kpis")
    paid = tr.get("paid_total")
    avg = paid / claims if claims and paid is not None else None
    amount = escape(client.get("amount_name", DEFAULT_AMOUNT))

    # Clients only hear about the data checks when one fails. The check list
    # itself is service-only (inside the encrypted diagnostics).
    failed = any(ok is False for _, _, ok in check_results(client.get("quality", {})))
    status = (
        '<p class="status bad">These figures are under review and may change.</p>' if failed else ""
    )

    dashboard_link = (
        f'<a class="button" href="{cid}/dashboard.html">Open dashboard →</a>'
        if client.get("dashboard_path")
        else "<em>Dashboard not available in this run.</em>"
    )
    return f"""
    <section class="card" id="{cid}">
      <div class="card-head"><h3>{name}</h3>{dashboard_link}</div>
      <div class="kpis">
        <div><span>Claims</span><strong>{_fmt(claims)}</strong></div>
        <div><span>Total {amount}</span><strong>{_money(paid)}</strong></div>
        <div><span>Average {amount} per claim</span><strong>{_money(avg)}</strong></div>
      </div>
      {status}
    </section>"""


def _client_details(client: dict) -> str:
    """Pipeline details for one client: stage counts and quality checks."""
    cid = escape(client["client"])
    name = escape(client["client_name"])
    checks = check_results(client.get("quality", {}))
    passed = sum(1 for _, _, ok in checks if ok)
    ran = sum(1 for _, _, ok in checks if ok is not None)
    check_rows = "\n".join(
        f"<tr><td>{escape(label)}</td><td>{_fmt(value)}</td><td>{_status_icon(ok)}</td></tr>"
        for label, value, ok in checks
    )
    return f"""
    <section class="card" id="details-{cid}">
      <div class="card-head">
        <h3>{name} <small>({cid})</small></h3>
      </div>
      <table class="stages">
        <thead><tr><th>Stage</th><th>What it does</th><th>This run</th></tr></thead>
        <tbody>{_stage_rows(client)}</tbody>
      </table>
      {_count_compare(client)}
      <details>
        <summary>Warehouse quality checks: {passed} of {ran} passed</summary>
        <table class="checks">
          <thead><tr><th>Check</th><th>Value</th><th>Result</th></tr></thead>
          <tbody>{check_rows}</tbody>
        </table>
      </details>
    </section>"""


_STAR_SCHEMA = """
    <div class="star">
      <div class="dim">dim_member<br><small>member_id · gender · region · age_band</small></div>
      <div class="dim">dim_provider<br><small>provider_id · specialty · in_network</small></div>
      <div class="fact">fact_claims<br><small>claim_id · member_id · provider_id · date_key<br>
        billed · allowed · paid · diagnosis · procedure</small></div>
      <div class="dim">dim_date<br><small>date_key · year · month · quarter</small></div>
    </div>
    <p class="muted">One fact table of claims, joined to three dimension tables by key.
      The warehouse is DuckDB, built from Postgres on every run (full reload).
      The quality checks above prove every fact row joins to its dimensions.</p>"""


def _how_it_runs(repo: str) -> str:
    base = f"https://github.com/{repo}" if repo else "#"
    wf = f"{base}/actions/workflows"
    rows = [
        (
            "Nightly check",
            "scheduled-pipeline.yml runs the full pipeline and quality checks every night. "
            "It redeploys this site only when the data or the site code changed.",
            f"{wf}/scheduled-pipeline.yml",
        ),
        (
            "Per-client matrix",
            "client-analytics.yml runs each client in its own job; "
            "one client failing does not stop the others.",
            f"{wf}/client-analytics.yml",
        ),
        (
            "Lint and types",
            "ruff, mypy and bandit must pass before tests run.",
            f"{wf}/ci-postgres.yml",
        ),
        (
            "Tests",
            "pytest against a real Postgres service on every pull request.",
            f"{wf}/ci-postgres.yml",
        ),
        (
            "Airflow smoke test",
            "CI starts Airflow, checks the DAG imports and runs one "
            "task end to end. The DAG is tested, not yet used as the daily scheduler.",
            f"{base}/tree/main/airflow/dags",
        ),
        ("SonarCloud", "Code quality and coverage scan after tests.", f"{wf}/ci-postgres.yml"),
    ]
    items = "\n".join(
        f'<tr><th><a href="{escape(link)}">{escape(name)}</a></th><td>{escape(text_)}</td></tr>'
        for name, text_, link in rows
    )
    badge = (
        f'<img alt="CI status" src="{wf}/ci-postgres.yml/badge.svg?branch=main">' if repo else ""
    )
    return f"""
    <p>{badge}</p>
    <table class="stages"><tbody>{items}</tbody></table>"""


_CSS = """
*,*::before,*::after{box-sizing:border-box;margin:0;padding:0}
body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
  background:#F5F7FA;color:#212121;line-height:1.5}
header{background:#1565C0;color:#fff;padding:24px 32px;display:flex;
  justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap}
.svc-button{background:transparent;color:#fff;border:1px solid rgba(255,255,255,.6);
  border-radius:6px;padding:6px 14px;font-size:.85rem;cursor:pointer}
.svc-button.dark{color:#1565C0;border-color:#1565C0}
.svc-form{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-top:8px}
.svc-form input{padding:6px 10px;border:1px solid #CCC;border-radius:6px;font-size:.9rem}
.svc-form .button{border:0;cursor:pointer}
#diagnostics-wrap{margin-top:24px}
header h1{font-size:1.5rem;font-weight:600}
header p{opacity:.9;font-size:.9rem}
header .health{font-size:.8rem;opacity:.85}
header a{color:#BBDEFB}
.banner{background:#FFF3E0;color:#E65100;padding:10px 32px;font-size:.9rem;display:none}
.banner.show{display:block}
main{padding:24px 32px;max-width:1000px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}
.kpis div{background:#F5F7FA;border-radius:6px;padding:12px 14px}
.kpis span{display:block;font-size:.8rem;color:#666}
.kpis strong{font-size:1.4rem;color:#0D47A1}
.status{margin-top:12px;font-size:.9rem}
h2{font-size:1rem;color:#555;margin:32px 0 12px;text-transform:uppercase;letter-spacing:.05em}
.flow{display:flex;flex-wrap:wrap;gap:8px;align-items:center;font-size:.85rem}
.flow span{background:#fff;border:1px solid #BBDEFB;border-radius:6px;padding:6px 10px}
.flow b{color:#90A4AE}
.card{background:#fff;border-radius:8px;padding:20px;margin-bottom:16px;
  box-shadow:0 1px 4px rgba(0,0,0,.08)}
.card-head{display:flex;justify-content:space-between;align-items:center;gap:12px;
  flex-wrap:wrap;margin-bottom:12px}
.card-head small{color:#888;font-weight:400}
.button{background:#1565C0;color:#fff;text-decoration:none;padding:6px 14px;border-radius:6px;
  font-size:.9rem}
table{width:100%;border-collapse:collapse;font-size:.88rem}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid #EEE;vertical-align:top}
thead th{color:#777;font-weight:500}
.stages tbody th{white-space:nowrap;width:1%}
.compare{margin:12px 0;font-size:.88rem}
details{margin-top:8px}
summary{cursor:pointer;font-size:.9rem;color:#1565C0}
.ok{color:#2E7D32;font-weight:600}
.bad{color:#C62828;font-weight:600}
.na{color:#999}
.muted{color:#666;font-size:.85rem;margin-top:8px}
.star{display:grid;grid-template-columns:1fr 1.4fr 1fr;gap:12px;
  align-items:center;text-align:center;font-weight:600;font-size:.9rem}
.star .fact{grid-column:2;grid-row:1;background:#1565C0;color:#fff;border-radius:8px;padding:18px}
.star .dim{background:#E3F2FD;color:#0D47A1;border-radius:8px;padding:12px}
.star .dim:nth-child(1){grid-column:1;grid-row:1}
.star .dim:nth-child(2){grid-column:3;grid-row:1}
.star .dim:nth-child(4){grid-column:1/4;grid-row:2;justify-self:center;min-width:40%}
.star small{font-weight:400;display:block;font-size:.75rem;opacity:.85}
footer{padding:24px 32px;font-size:.75rem;color:#999}
footer a{color:#1565C0}
"""


# Diagnostics are encrypted with a key derived from the service passkey.
# PBKDF2 makes each passkey guess slow; AES-GCM refuses a wrong key outright.
PBKDF2_ITERATIONS = 310_000


def encrypt_diagnostics(html: str, passkey: str) -> dict:
    """Encrypt *html* so only someone with *passkey* can read it in the browser.

    Returns base64 fields the page's JavaScript (WebCrypto) uses to decrypt.
    GitHub Pages is a public static host, so this is the only way to keep the
    diagnostics out of the page source: without the passkey they are unreadable.
    """
    salt = os.urandom(16)
    iv = os.urandom(12)
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=PBKDF2_ITERATIONS)
    key = kdf.derive(passkey.encode("utf-8"))
    data = AESGCM(key).encrypt(iv, html.encode("utf-8"), None)
    return {
        "salt": base64.b64encode(salt).decode(),
        "iv": base64.b64encode(iv).decode(),
        "data": base64.b64encode(data).decode(),
        "iterations": PBKDF2_ITERATIONS,
    }


def decrypt_diagnostics(blob: dict, passkey: str) -> str:
    """Reverse of encrypt_diagnostics (used by tests and for local checks)."""
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=base64.b64decode(blob["salt"]),
        iterations=blob["iterations"],
    )
    key = kdf.derive(passkey.encode("utf-8"))
    plain = AESGCM(key).decrypt(base64.b64decode(blob["iv"]), base64.b64decode(blob["data"]), None)
    return plain.decode("utf-8")


def build_diagnostics_html(clients: list[dict], run: RunInfo | None = None) -> str:
    """The service-only view: how this run was built and checked."""
    run = run or RunInfo()
    repo, run_id, run_number = run.repo, run.run_id, run.run_number
    run_url = f"https://github.com/{repo}/actions/runs/{run_id}" if repo and run_id else "#"
    repo_url = f"https://github.com/{repo}" if repo else "#"
    details = (
        "\n".join(_client_details(c) for c in clients)
        if clients
        else "<p><em>No client results in this run.</em></p>"
    )
    return f"""
      <p class="muted">Service view: how this run was built and checked.
        <a href="{escape(run_url)}">Workflow run #{escape(str(run_number))}</a> ·
        <a href="{escape(repo_url)}">source code</a></p>

      <h2>Pipeline</h2>
      <div class="flow">
        <span>Client files + YAML mapping</span><b>→</b>
        <span>Postgres (staging)</span><b>→</b>
        <span>pandas transform</span><b>→</b>
        <span>Model</span><b>→</b>
        <span>DuckDB star schema + checks</span><b>→</b>
        <span>Excel + dashboard</span>
      </div>

      <h2>This run, by client</h2>
      {details}

      <h2>Warehouse model</h2>
      {_STAR_SCHEMA}

      <h2>How it runs and is tested</h2>
      {_how_it_runs(repo)}"""


_UNLOCK_JS = """
    async function unlockDiagnostics(event) {
      event.preventDefault();
      var msg = document.getElementById("svc-msg");
      var blob = JSON.parse(document.getElementById("diag-data").textContent);
      var b64 = function (s) { return Uint8Array.from(atob(s), function (c) { return c.charCodeAt(0); }); };
      msg.textContent = "Checking…";
      try {
        var pass = new TextEncoder().encode(document.getElementById("svc-key").value);
        var base = await crypto.subtle.importKey("raw", pass, "PBKDF2", false, ["deriveKey"]);
        var key = await crypto.subtle.deriveKey(
          {name: "PBKDF2", salt: b64(blob.salt), iterations: blob.iterations, hash: "SHA-256"},
          base, {name: "AES-GCM", length: 256}, false, ["decrypt"]);
        var plain = await crypto.subtle.decrypt({name: "AES-GCM", iv: b64(blob.iv)}, key, b64(blob.data));
        document.getElementById("diagnostics").innerHTML = new TextDecoder().decode(plain);
        document.getElementById("svc-form").hidden = true;
        document.getElementById("diagnostics-wrap").hidden = false;
        msg.textContent = "";
      } catch (e) {
        msg.textContent = "Incorrect passkey.";
      }
    }
    function toggleServiceLogin() {
      var form = document.getElementById("svc-form");
      form.hidden = !form.hidden;
      if (!form.hidden) { document.getElementById("svc-key").focus(); }
    }
    function lockDiagnostics() {
      document.getElementById("diagnostics").innerHTML = "";
      document.getElementById("diagnostics-wrap").hidden = true;
      document.getElementById("svc-key").value = "";
    }
"""


# Reads the latest runs of the nightly workflow from GitHub's public API, so
# the page can say when data was last checked without a new deploy. The
# figures only change when the data changes; the check line changes nightly.
# If the API can't be reached, the page falls back to the figures' own date.
_HEALTH_JS = """
    function checkHealth(api, staleHours) {
      var asof = Date.parse(document.getElementById("asof").getAttribute("datetime"));
      var show = function (id) { document.getElementById(id).className = "banner show"; };
      var when = function (t) {
        return new Date(t).toLocaleString(undefined, {dateStyle: "medium", timeStyle: "short"});
      };
      var finish = function (lastOk) {
        var ref = Math.max(isNaN(asof) ? 0 : asof, lastOk || 0);
        if (ref && Date.now() - ref > staleHours * 3600 * 1000) { show("stale"); }
      };
      if (!api || !window.fetch) { finish(0); return; }
      fetch(api).then(function (r) { return r.ok ? r.json() : null; }).then(function (data) {
        var runs = ((data && data.workflow_runs) || []).filter(function (r) {
          return r.status === "completed" && r.conclusion !== "cancelled" && r.conclusion !== "skipped";
        });
        var ok = runs.find(function (r) { return r.conclusion === "success"; });
        var okAt = ok ? Date.parse(ok.updated_at) : 0;
        if (okAt) {
          var line = "Last data check: " + when(okAt) + ", passed.";
          if (okAt - asof > 3600 * 1000) { line += " No data change since the figures above."; }
          document.getElementById("health").textContent = line;
        }
        if (runs.length && runs[0].conclusion === "failure") { show("check-failed"); }
        finish(okAt);
      }).catch(function () { finish(0); });
    }
"""


def _service_login(blob: dict | None) -> tuple[str, str]:
    """Return (header button, hidden login form + diagnostics area) for the page."""
    if blob is None:
        return "", ""
    button = (
        '<button type="button" class="svc-button" onclick="toggleServiceLogin()">'
        "Service login</button>"
    )
    body = f"""
    <form id="svc-form" class="card svc-form" hidden onsubmit="unlockDiagnostics(event)">
      <label for="svc-key">Service passkey</label>
      <input id="svc-key" type="password" autocomplete="current-password" required>
      <button type="submit" class="button">Open diagnostics</button>
      <span id="svc-msg" class="bad" role="status"></span>
    </form>
    <section id="diagnostics-wrap" hidden>
      <div class="card-head"><h2>Service diagnostics</h2>
        <button type="button" class="svc-button dark" onclick="lockDiagnostics()">Lock</button>
      </div>
      <div id="diagnostics"></div>
    </section>
    <script type="application/json" id="diag-data">{json.dumps(blob)}</script>"""
    return button, body


def build_index_html(
    clients: list[dict],
    run: RunInfo | None = None,
    generated_at: str | None = None,
    passkey: str | None = None,
    fingerprint: str = "",
) -> str:
    """Return the client portal page.

    Clients see headline figures and dashboard links. Pipeline diagnostics are
    only included when *passkey* is given, and then only in encrypted form,
    opened from the "Service login" button.
    """
    generated_at = generated_at or _utc_now()
    summaries = (
        "\n".join(_client_summary(c) for c in clients)
        if clients
        else "<p><em>No client results in this run.</em></p>"
    )
    blob = encrypt_diagnostics(build_diagnostics_html(clients, run), passkey) if passkey else None
    svc_button, svc_body = _service_login(blob)
    repo = (run or RunInfo()).repo
    runs_api = (
        f"https://api.github.com/repos/{repo}/actions/workflows/{HEALTH_WORKFLOW}/runs"
        "?branch=main&per_page=20"
        if repo
        else ""
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width,initial-scale=1"/>
  <meta name="data-fingerprint" content="{escape(fingerprint)}"/>
  <title>Insurance Analytics — Client Reports</title>
  <style>{_CSS}</style>
</head>
<body>
  <header>
    <div>
      <h1>Insurance Analytics — Client Reports</h1>
      <p>Figures as of <strong><time id="asof" datetime="{escape(generated_at)}">
        {escape(_readable_time(generated_at))}</time></strong></p>
      <p id="health" class="health"></p>
    </div>
    {svc_button}
  </header>
  <div class="banner" id="stale">No successful data check in the last {STALE_AFTER_HOURS} hours.
    A refresh is pending.</div>
  <div class="banner" id="check-failed">The latest data check found a problem. The figures below
    are from the last good run and stay in place until it is fixed.</div>
  <main>
    {summaries}
    {svc_body}
  </main>
  <footer>Sample data is public Kaggle data mapped to two example clients.</footer>
  <script>
    {_HEALTH_JS}
    checkHealth({json.dumps(runs_api)}, {STALE_AFTER_HOURS});
    {_UNLOCK_JS if blob else ""}
  </script>
</body>
</html>
"""


def _without_timestamps(value):
    """Drop every 'generated_at' key, so two runs on the same data match."""
    if isinstance(value, dict):
        return {k: _without_timestamps(v) for k, v in value.items() if k != "generated_at"}
    if isinstance(value, list):
        return [_without_timestamps(v) for v in value]
    return value


def compute_fingerprint(artifacts_dir: str, site_sources: tuple[str, ...] = SITE_SOURCES) -> str:
    """Return a SHA-256 of everything the published site is built from.

    Covers each client's stats (without timestamps), which include a hash of
    its CSVs, plus the source files that render the pages. Same data and
    same code give the same fingerprint, so the workflow can skip the deploy.
    The dashboard HTML itself is left out: Plotly writes random element ids,
    so it differs on every run even when nothing changed.
    """
    digest = hashlib.sha256()
    root = pathlib.Path(artifacts_dir)
    folders = sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []
    for folder in folders:
        client = _client_from_dir(folder.name)
        stats_path = folder / STATS_FILE
        if stats_path.exists():
            stats = _without_timestamps(json.loads(stats_path.read_text(encoding="utf-8")))
            digest.update(f"{client}/{STATS_FILE}\n".encode())
            digest.update(json.dumps(stats, sort_keys=True).encode())
    for source in site_sources:
        path = pathlib.Path(source)
        if path.exists():
            digest.update(f"source/{source}\n".encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def build_site(
    artifacts_dir: str,
    pages_dir: str,
    run: RunInfo | None = None,
    passkey: str | None = None,
    fingerprint: str = "",
) -> list[dict]:
    """Write index.html and copy each client's dashboard into *pages_dir*."""
    clients = gather_clients(artifacts_dir)
    out = pathlib.Path(pages_dir)
    out.mkdir(parents=True, exist_ok=True)
    for client in clients:
        if client.get("dashboard_path"):
            dest = out / client["client"]
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copy(client["dashboard_path"], dest / "dashboard.html")
    html = build_index_html(clients, run=run, passkey=passkey, fingerprint=fingerprint)
    (out / "index.html").write_text(html, encoding="utf-8")
    logger.info("Pages site written → %s (%d client(s))", out, len(clients))
    return clients


def _passkey_from_env() -> str | None:
    """Read the service passkey from DIAGNOSTICS_PASSKEY (a GitHub Actions secret).

    Without it the site is built with no diagnostics at all, never in plain text.
    """
    passkey = os.getenv("DIAGNOSTICS_PASSKEY", "")
    if not passkey:
        logger.warning("DIAGNOSTICS_PASSKEY not set: publishing without service diagnostics.")
        return None
    if len(passkey) < 12:
        logger.warning("DIAGNOSTICS_PASSKEY is short; use 12+ characters to resist guessing.")
    return passkey


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(message)s")
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = ap.add_subparsers(dest="command", required=True)

    st = sub.add_parser("stats", help="Collect pipeline stats for one client.")
    st.add_argument("--output-dir", required=True)
    st.add_argument("--client", required=True)
    st.add_argument("--client-name", default="")

    si = sub.add_parser("site", help="Build the Pages site from downloaded artifacts.")
    si.add_argument("--artifacts-dir", required=True)
    si.add_argument("--pages-dir", required=True)
    si.add_argument(
        "--fingerprint-file",
        default="",
        help="Also write the site's data fingerprint to this file (used to skip unchanged deploys).",
    )

    args = ap.parse_args(argv)
    if args.command == "stats":
        from src.utils import get_engine  # pylint: disable=import-outside-toplevel

        collect_stats(
            safe_path(args.output_dir),
            args.client,
            args.client_name or args.client,
            engine=get_engine(),
        )
    else:
        artifacts_dir = safe_path(args.artifacts_dir)
        fingerprint = compute_fingerprint(artifacts_dir)
        build_site(
            artifacts_dir,
            safe_path(args.pages_dir),
            run=RunInfo.from_env(),
            passkey=_passkey_from_env(),
            fingerprint=fingerprint,
        )
        if args.fingerprint_file:
            pathlib.Path(safe_path(args.fingerprint_file)).write_text(
                fingerprint + "\n", encoding="utf-8"
            )


if __name__ == "__main__":
    main()
