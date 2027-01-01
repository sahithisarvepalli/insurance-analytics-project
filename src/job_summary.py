"""Write a client's key figures as markdown tables for the GitHub Actions job summary.

The summary page of a public repository is public, so every table goes through
``suppress_small_groups`` first (see docs/small-cell-suppression.md).
"""

from __future__ import annotations

import argparse
import os

import pandas as pd

from .paths import safe_path
from .privacy import MIN_CLAIMS, suppress_small_groups
from .source_data import not_supplied, read_amount_name, supplied_columns

# GitHub rejects a summary over 1 MB, and a client can have thousands of regions.
MAX_ROWS = 20


def _read(name: str, out_dir: str, missing: list[str]) -> pd.DataFrame | None:
    """Return a summary, or None if it is absent or the source lacks its data."""
    path = os.path.join(out_dir, f"{name}.csv")
    if not os.path.exists(path):
        return None
    df = pd.read_csv(path)
    if not_supplied(name, df):
        missing.append(name)
        return None
    return df


def to_markdown(df: pd.DataFrame, amount: str) -> str:
    """Convert a DataFrame to a GitHub-flavored markdown table."""
    if df.empty:
        return "_No group has enough claims to show._"
    df = supplied_columns(df, amount)
    for col in df.select_dtypes(include="float").columns:
        df[col] = df[col].round(2)
    header = "| " + " | ".join(str(c) for c in df.columns) + " |"
    sep = "| " + " | ".join("---" for _ in df.columns) + " |"
    rows = ["| " + " | ".join(str(v) for v in row) + " |" for row in df.values]
    return "\n".join([header, sep, *rows])


def _kpis(df: pd.DataFrame, amount: str) -> list[str]:
    total_claims = int(df["claims"].sum())
    total_paid = df["paid_total"].sum()
    avg_paid = total_paid / total_claims if total_claims > 0 else 0.0
    shown = suppress_small_groups(df, ["member_region", "in_network", "age_band"])
    shown = shown.nlargest(MAX_ROWS, "paid_total")
    return [
        "### 📈 Key Metrics\n",
        f"| Metric | Value |\n| --- | --- |\n"
        f"| Total Claims | {total_claims:,} |\n"
        f"| Total {amount} | ${total_paid:,.2f} |\n"
        f"| Average {amount} per claim | ${avg_paid:,.2f} |\n",
        f"\n### KPIs by Region (top {MAX_ROWS} by total {amount})\n",
        to_markdown(shown, amount) + "\n",
    ]


def build_summary(client: str, out_dir: str) -> str:
    """Return the job summary markdown for *client* from the CSVs in *out_dir*."""
    amount = read_amount_name(out_dir)
    missing: list[str] = []
    lines = [f"## 📊 Analytics Dashboard — {client}\n\n"]

    df = _read("kpis", out_dir, missing)
    if df is not None:
        lines += _kpis(df, amount)

    df = _read("monthly", out_dir, missing)
    if df is not None:
        df = df.groupby("month")[["claims", "paid_total"]].sum().reset_index()
        df = suppress_small_groups(df, ["month"])
        lines.append("\n### 📅 Monthly Trends (latest 6 months)\n")
        lines.append(to_markdown(df.tail(6), amount) + "\n")

    df = _read("paid_to_billed", out_dir, missing)
    if df is not None:
        df = suppress_small_groups(df, ["member_region", "in_network"])
        df = df.nlargest(MAX_ROWS, "paid_total")
        lines.append(f"\n### 💰 Paid-to-Billed by Region (top {MAX_ROWS} by total {amount})\n")
        lines.append(to_markdown(df, amount) + "\n")

    df = _read("network_summary", out_dir, missing)
    if df is not None:
        df = suppress_small_groups(df, ["in_network"])
        lines.append("\n### 🌐 Network Utilization\n")
        lines.append(to_markdown(df, amount) + "\n")

    df = _read("diagnosis_summary", out_dir, missing)
    if df is not None:
        df = suppress_small_groups(df, ["diagnosis_code"]).head(5)
        lines.append(f"\n### 🏥 Top 5 Diagnosis Codes by total {amount}\n")
        lines.append(to_markdown(df, amount) + "\n")

    df = _read("model_metrics", out_dir, missing)
    if df is not None:
        lines.append("\n### 🤖 Model Metrics\n")
        lines.append(to_markdown(df, amount) + "\n")

    if missing:
        lines.append(
            "\n> Not shown, because the source file lacks the data: "
            + ", ".join(missing).replace("_", " ")
            + ".\n"
        )
    lines.append(f"\n> Groups with fewer than {MIN_CLAIMS} claims are left out.\n")
    lines.append(
        "\n> 📎 **Interactive dashboard**: download this client's artifact "
        "and open `dashboard.html` in your browser.\n"
    )
    lines.append(
        "> 🌐 **GitHub Pages**: see the live dashboard after the `deploy-pages` job completes.\n"
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    """Append the summary to ``$GITHUB_STEP_SUMMARY``, or print it when that is unset."""
    ap = argparse.ArgumentParser(description="Write a client's job summary for GitHub Actions.")
    ap.add_argument("--output-dir", required=True, help="Folder with the client's CSV outputs.")
    ap.add_argument("--client", required=True, help="Client ID shown in the heading.")
    args = ap.parse_args(argv)
    text = build_summary(args.client, safe_path(args.output_dir))
    summary = os.getenv("GITHUB_STEP_SUMMARY")
    if not summary:
        print(text)
        return
    with open(summary, "a", encoding="utf-8") as fh:
        fh.write(text)


if __name__ == "__main__":
    main()
