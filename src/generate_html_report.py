"""Generate an interactive HTML dashboard from insurance pipeline CSV outputs.

Reads the same CSVs produced by ``src/transform.py`` and ``src/model.py`` and
assembles a self-contained, single-file HTML dashboard with interactive Plotly
charts.  The Plotly JS bundle is embedded inline from the installed package so
no web server or internet connection is required to view the file.

Charts included
---------------
* **KPIs** — paid totals and claim counts by member region, split by network status.
* **Monthly Trends** — paid totals over time by member region, or for all regions
  combined when a region has too few claims in a month.
* **Paid-to-Billed** — billed / allowed / paid amounts side-by-side with paid-to-billed %.
* **Network Utilization** — pie chart of in-network vs out-of-network claims.
* **Diagnosis Summary** — top-10 ICD codes ranked by paid total.
* **Providers** — the ten providers with the highest paid totals.
* **Chronic Conditions** — paid amount per member and members, by condition.
* **Model Metrics** — how well the model finds high-cost members it was not trained on.

Groups with fewer than 11 claims are never shown (see ``src/privacy.py``).
A tab is left out, and named at the top of the page, when the source file has no data
for it (see ``src/source_data.py``). Amounts carry the source file's own name.

One line under the header says whether the claim count and total match the loaded data,
from the checks ``src/dw_load.py`` saved.

Usage
-----
    python -m src.generate_html_report \\
        --output-dir outputs/client_a \\
        --client-name "Client A" \\
        --out outputs/client_a/dashboard.html
"""

from __future__ import annotations

import argparse
import html as html_mod
import os
import pathlib
from datetime import UTC, datetime

import pandas as pd

from .paths import safe_path
from .privacy import MIN_CLAIMS, suppress_small_groups
from .source_data import DEFAULT_AMOUNT, not_supplied, read_amount_name, read_data_check

try:
    import plotly
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots

    _PLOTLY_AVAILABLE = True
except ImportError:  # pragma: no cover
    _PLOTLY_AVAILABLE = False


# ── Colour palette ─────────────────────────────────────────────────────────────
_BLUE = "#1565C0"
_LIGHT_BLUE = "#42A5F5"
_ORANGE = "#EF6C00"
_GREEN = "#2E7D32"
_RED = "#C62828"
_GREY = "#757575"

# Charts show the regions with the highest totals, so they stay readable.
_MAX_REGIONS = 10


def _normalize_network(value: object) -> str:
    """Return ``'In-Network'``, ``'Out-of-Network'`` or ``'Unknown'`` for any encoding."""
    if pd.isna(value):
        return "Unknown"
    s = str(value).strip().lower()
    if s in ("true", "1", "yes"):
        return "In-Network"
    return "Out-of-Network"


def _network_color(label: str) -> str:
    return {"Out-of-Network": _ORANGE, "Unknown": _GREY}.get(label, _BLUE)


# ── HTML page template ─────────────────────────────────────────────────────────
_HTML_TEMPLATE = """\
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{client_name} — Insurance Analytics Dashboard</title>
  <style>
    *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: #F5F7FA;
      color: #212121;
    }}
    header {{
      background: {brand_color};
      color: #fff;
      padding: 18px 28px 14px;
      display: flex;
      align-items: baseline;
      gap: 16px;
    }}
    header h1 {{ font-size: 1.4rem; font-weight: 600; }}
    header small {{ font-size: 0.78rem; opacity: 0.8; }}
    .tabs {{
      display: flex;
      flex-wrap: wrap;
      gap: 4px;
      padding: 14px 20px 0;
      background: #fff;
      border-bottom: 2px solid #E3E8F0;
    }}
    .tab-btn {{
      padding: 8px 18px;
      border: none;
      background: transparent;
      cursor: pointer;
      font-size: 0.88rem;
      font-weight: 500;
      color: #555;
      border-bottom: 3px solid transparent;
      margin-bottom: -2px;
      transition: color 0.15s, border-color 0.15s;
    }}
    .tab-btn:hover {{ color: {brand_color}; }}
    .tab-btn.active {{
      color: {brand_color};
      border-bottom-color: {brand_color};
    }}
    .tab-pane {{ display: none; padding: 20px; }}
    .tab-pane.active {{ display: block; }}
    .card {{
      background: #fff;
      border-radius: 8px;
      padding: 20px;
      box-shadow: 0 1px 4px rgba(0,0,0,0.08);
    }}
    .metric-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
      gap: 16px;
      margin-bottom: 20px;
    }}
    .metric-card {{
      background: #fff;
      border-radius: 8px;
      padding: 16px 20px;
      box-shadow: 0 1px 4px rgba(0,0,0,0.08);
      border-left: 4px solid {brand_color};
    }}
    .metric-card .label {{ font-size: 0.78rem; color: #888; text-transform: uppercase; letter-spacing: 0.04em; }}
    .metric-card .value {{ font-size: 1.5rem; font-weight: 700; color: #212121; margin-top: 4px; }}
    .metric-card .sub {{ font-size: 0.78rem; color: #666; margin-top: 2px; }}
    .no-data {{
      display: flex;
      align-items: center;
      justify-content: center;
      height: 200px;
      color: #aaa;
      font-size: 1rem;
      font-style: italic;
    }}
    .data-note {{ padding: 12px 20px 0; background: #fff; color: #212121; font-size: 0.85rem; }}
    .data-check {{ padding: 12px 20px 0; background: #fff; color: #2E7D32; font-size: 0.85rem; }}
    .data-check.failed {{ color: #C62828; }}
    .left-out {{ padding: 12px 20px 0; background: #fff; color: #666; font-size: 0.85rem; }}
    footer {{
      text-align: center;
      padding: 20px;
      font-size: 0.75rem;
      color: #aaa;
    }}
  </style>
  {plotly_js}
</head>
<body>
  <header>
    <h1>📊 {client_name} — Insurance Analytics Dashboard</h1>
    <small>Generated {timestamp} UTC</small>
  </header>

  {data_note}
  {notes}
  <div class="tabs">
    {tab_buttons}
  </div>

  {tab_panes}

  <footer>
    Generated by the Insurance Analytics Pipeline ·
    <a href="https://github.com/sahithisarvepalli/insurance-analytics-project" style="color:{brand_color}">
      insurance-analytics-project
    </a>
  </footer>

  <script>
    function showTab(id) {{
      document.querySelectorAll('.tab-pane').forEach(p => p.classList.remove('active'));
      document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
      document.getElementById('pane-' + id).classList.add('active');
      document.querySelector('[data-tab="' + id + '"]').classList.add('active');
    }}
    // Activate the first tab on load
    document.addEventListener('DOMContentLoaded', function() {{
      var first = document.querySelector('.tab-btn');
      if (first) showTab(first.getAttribute('data-tab'));
    }});
  </script>
</body>
</html>
"""


# ── Helper: read CSV safely ────────────────────────────────────────────────────


def _read_csv(filename: str, output_dir: str) -> pd.DataFrame | None:
    """Return a DataFrame for *filename* inside *output_dir*, or None if absent."""
    path = os.path.join(output_dir, filename)
    return pd.read_csv(path) if os.path.exists(path) else None


def _fig_div(fig: go.Figure) -> str:
    """Convert a Plotly figure to an HTML div without the surrounding page markup."""
    return fig.to_html(
        full_html=False,
        include_plotlyjs=False,
        config={"displayModeBar": True, "responsive": True},
    )


def _fig_card(fig: go.Figure) -> str:
    """Wrap a Plotly figure in a dashboard card."""
    return f'<div class="card">{_fig_div(fig)}</div>'


_ALL_HIDDEN = (
    '<div class="no-data">Not shown: the groups here are too small to publish '
    f"(fewer than {MIN_CLAIMS} claims).</div>"
)


def _hidden_note(before: pd.DataFrame, after: pd.DataFrame) -> str:
    """Return a line saying that small groups were left out, or '' if none were."""
    if len(after) == len(before):
        return ""
    return (
        '<p style="margin-top:12px;font-size:0.78rem;color:#666;">'
        f"Groups with fewer than {MIN_CLAIMS} claims are not shown, to protect privacy.</p>"
    )


# ── Chart builders ─────────────────────────────────────────────────────────────


def _kpi_cards(df: pd.DataFrame, label: str, has_network: bool) -> str:
    """Return the headline cards above the KPI charts."""
    paid_total = df["paid_total"].sum()
    total_claims = df["claims"].sum()

    return f"""
    <div class="metric-grid">
      <div class="metric-card">
        <div class="label">Total {label}</div>
        <div class="value">${paid_total:,.0f}</div>
        <div class="sub">across all regions</div>
      </div>
      <div class="metric-card">
        <div class="label">Total Claims</div>
        <div class="value">{total_claims:,}</div>
        <div class="sub">{"all network statuses" if has_network else "all regions"}</div>
      </div>
      <div class="metric-card">
        <div class="label">Average {label} per claim</div>
        <div class="value">${paid_total / max(total_claims, 1):,.2f}</div>
        <div class="sub">Total {label} / total claims</div>
      </div>
    </div>
    """


def _kpis_content(df: pd.DataFrame | None, amount: str = DEFAULT_AMOUNT) -> str:
    """Return HTML content for the KPIs tab."""
    if df is None or df.empty:
        return '<div class="no-data">No KPI data available.</div>'

    has_network = bool(df["in_network"].notna().any())
    amount = html_mod.escape(amount)
    metric_html = _kpi_cards(df, amount, has_network)

    all_regions = df.groupby("member_region")[["claims", "paid_total"]].sum().reset_index()
    region_df = suppress_small_groups(all_regions, ["member_region"])
    if region_df.empty:
        return metric_html + _ALL_HIDDEN
    note = _hidden_note(all_regions, region_df)

    # Cap to top 10 regions by paid total so charts stay readable for datasets
    # with many distinct region values (e.g. individual hospital names).
    top_regions = region_df.nlargest(_MAX_REGIONS, "paid_total")["member_region"].tolist()
    region_df = region_df[region_df["member_region"].isin(top_regions)]

    # Normalise in_network to a canonical label so colours are consistent
    # regardless of whether the column holds bool, int, or string values.
    df = df.copy()
    df["_nw_label"] = "All claims"
    title = f"Total {amount} by Region"
    if has_network:
        title += " & Network"
        df["_nw_label"] = df["in_network"].map(_normalize_network)
    all_splits = df
    df = suppress_small_groups(all_splits, ["member_region", "_nw_label"])
    note = note or _hidden_note(all_splits, df)
    df = df[df["member_region"].isin(top_regions)]
    network_labels = sorted(df["_nw_label"].unique())

    fig = make_subplots(
        rows=1,
        cols=2,
        subplot_titles=(
            title,
            "Claims Count by Region",
        ),
        horizontal_spacing=0.12,
    )

    for network in network_labels:
        sub = df[df["_nw_label"] == network]
        by_region = sub.groupby("member_region")["paid_total"].sum().reset_index()
        fig.add_trace(
            go.Bar(
                name=network,
                x=by_region["member_region"],
                y=by_region["paid_total"],
                marker_color=_network_color(network),
                showlegend=has_network,
            ),
            row=1,
            col=1,
        )

    fig.add_trace(
        go.Bar(
            name="Claims",
            x=region_df["member_region"],
            y=region_df["claims"],
            marker_color=_LIGHT_BLUE,
            showlegend=False,
        ),
        row=1,
        col=2,
    )

    fig.update_layout(
        height=420,
        barmode="group",
        margin={"t": 50, "b": 40, "l": 60, "r": 20},
        paper_bgcolor="white",
        plot_bgcolor="#F8FAFD",
        legend={"orientation": "h", "y": -0.15},
    )
    fig.update_yaxes(tickprefix="$", row=1, col=1)

    return metric_html + _fig_card(fig) + note


def _monthly_content(df: pd.DataFrame | None, amount: str = DEFAULT_AMOUNT) -> str:
    """Return HTML content for the Monthly Trends tab."""
    if df is None or df.empty:
        return '<div class="no-data">No monthly trend data available.</div>'

    df = df.copy()
    df["month"] = pd.to_datetime(df["month"])

    # Aggregate across in_network so each region has one line per month,
    # avoiding duplicate x-values when the CSV is grouped by
    # [month, member_region, in_network].
    df = df.groupby(["month", "member_region"])[["paid_total", "claims"]].sum().reset_index()

    df["member_region"] = df["member_region"].astype(str)

    # Cap to top 10 regions by total paid to keep the chart fast regardless of
    # how many distinct regions (e.g. hospital names) are in the dataset.
    top_regions = (
        df.groupby("member_region")["paid_total"].sum().nlargest(_MAX_REGIONS).index.tolist()
    )
    top_df = df[df["member_region"].isin(top_regions)]

    # A region's month can be a single claim, so its "total" would be one patient's
    # bill. If any point is that small, plot all regions combined instead.
    note = ""
    scope = "by Region"
    if (top_df["claims"] < MIN_CLAIMS).any():
        scope = "for All Regions"
        months = df.groupby("month")[["paid_total", "claims"]].sum().reset_index()
        df = suppress_small_groups(months, ["month"]).assign(member_region="All regions")
        if df.empty:
            return _ALL_HIDDEN
        note = _hidden_note(months, df)
    else:
        df = top_df

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        subplot_titles=(
            f"Monthly total {html_mod.escape(amount)} {scope}",
            f"Monthly Claim Count {scope}",
        ),
        vertical_spacing=0.12,
    )

    regions = sorted(df["member_region"].dropna().unique())
    palette = [_BLUE, _ORANGE, _GREEN, _RED, _GREY, _LIGHT_BLUE]
    for i, region in enumerate(regions):
        sub = df[df["member_region"] == region].sort_values("month")
        color = palette[i % len(palette)]
        fig.add_trace(
            go.Scatter(
                x=sub["month"],
                y=sub["paid_total"],
                name=region,
                mode="lines+markers",
                line={"color": color, "width": 2},
                marker={"size": 5},
            ),
            row=1,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=sub["month"],
                y=sub["claims"],
                name=region,
                mode="lines+markers",
                line={"color": color, "width": 2, "dash": "dot"},
                marker={"size": 5},
                showlegend=False,
            ),
            row=2,
            col=1,
        )

    fig.update_layout(
        height=520,
        margin={"t": 60, "b": 40, "l": 70, "r": 20},
        paper_bgcolor="white",
        plot_bgcolor="#F8FAFD",
        legend={"orientation": "h", "y": -0.12},
    )
    fig.update_yaxes(tickprefix="$", row=1, col=1)

    return _fig_card(fig) + note


def _paid_to_billed_content(df: pd.DataFrame | None, amount: str = DEFAULT_AMOUNT) -> str:
    """Return HTML content for the Paid-to-Billed tab."""
    if df is None or df.empty:
        return '<div class="no-data">No paid-to-billed data available.</div>'

    df = df.copy()

    # Aggregate to region level (collapse in_network) and cap to top 10 by paid_total.
    # This keeps the chart readable even when there are thousands of distinct regions
    # (e.g. individual hospital names from a healthcare admissions dataset).
    region_agg = (
        df.groupby("member_region", dropna=False)
        .agg(
            claims=("claims", "sum"),
            billed_total=("billed_total", "sum"),
            allowed_total=("allowed_total", "sum"),
            paid_total=("paid_total", "sum"),
        )
        .reset_index()
    )
    all_regions = region_agg
    region_agg = suppress_small_groups(all_regions, ["member_region"])
    if region_agg.empty:
        return _ALL_HIDDEN
    note = _hidden_note(all_regions, region_agg)
    top_regions = region_agg.nlargest(_MAX_REGIONS, "paid_total")["member_region"].tolist()
    region_agg = region_agg[region_agg["member_region"].isin(top_regions)]

    # Recompute paid-to-billed on the aggregated totals (billed may be 0 for some datasets).
    billed_pos = region_agg["billed_total"] > 0
    region_agg["paid_to_billed_pct"] = (
        (region_agg["paid_total"] / region_agg["billed_total"].where(billed_pos) * 100)
        .where(billed_pos)
        .round(2)
    )

    has_paid_to_billed = region_agg["paid_to_billed_pct"].notna().any()
    # A bar of zeros says nothing, so billed and allowed need a value above 0.
    has_billed = bool((region_agg["billed_total"] > 0).any())
    has_allowed = bool((region_agg["allowed_total"] > 0).any())

    x_labels = region_agg["member_region"].astype(str)

    cols = 2 if has_paid_to_billed else 1
    amount = html_mod.escape(amount.capitalize())
    subplot_titles = ["Amounts by Region (Top 10)"]
    if has_paid_to_billed:
        subplot_titles.append("Paid-to-Billed % by Region")
    fig = make_subplots(
        rows=1,
        cols=cols,
        subplot_titles=subplot_titles,
        horizontal_spacing=0.14,
    )

    # Always show Paid.  Add Billed and Allowed when the dataset carries them
    # so the chart renders the full "billed vs allowed vs paid" comparison.
    if has_billed:
        fig.add_trace(
            go.Bar(name="Billed", x=x_labels, y=region_agg["billed_total"], marker_color=_BLUE),
            row=1,
            col=1,
        )
    if has_allowed:
        fig.add_trace(
            go.Bar(
                name="Allowed", x=x_labels, y=region_agg["allowed_total"], marker_color=_LIGHT_BLUE
            ),
            row=1,
            col=1,
        )
    fig.add_trace(
        go.Bar(name=amount, x=x_labels, y=region_agg["paid_total"], marker_color=_GREEN),
        row=1,
        col=1,
    )

    if has_paid_to_billed:
        fig.add_trace(
            go.Bar(
                name="Paid-to-Billed %",
                x=x_labels,
                y=region_agg["paid_to_billed_pct"],
                marker_color=_ORANGE,
                text=region_agg["paid_to_billed_pct"].round(1).astype(str) + "%",
                textposition="outside",
            ),
            row=1,
            col=2,
        )

    fig.update_layout(
        height=440,
        barmode="group",
        margin={"t": 50, "b": 80, "l": 70, "r": 20},
        paper_bgcolor="white",
        plot_bgcolor="#F8FAFD",
        legend={"orientation": "h", "y": -0.25},
    )
    fig.update_yaxes(tickprefix="$", row=1, col=1)
    if has_paid_to_billed:
        fig.update_yaxes(ticksuffix="%", range=[0, 110], row=1, col=2)
    fig.update_xaxes(tickangle=-30)

    return _fig_card(fig) + note


def _network_content(df: pd.DataFrame | None, amount: str = DEFAULT_AMOUNT) -> str:
    """Return HTML content for the Network Utilization tab."""
    if df is None or df.empty:
        return '<div class="no-data">No network utilization data available.</div>'

    all_networks = df
    df = suppress_small_groups(all_networks, ["in_network"])
    if df.empty:
        return _ALL_HIDDEN

    labels = df["in_network"].map(_normalize_network)
    colors = [_network_color(lb) for lb in labels]

    fig = make_subplots(
        rows=1,
        cols=2,
        specs=[[{"type": "pie"}, {"type": "bar"}]],
        subplot_titles=("Claims Split", f"Total {html_mod.escape(amount)} by Network"),
    )

    fig.add_trace(
        go.Pie(
            labels=labels,
            values=df["claims"],
            marker_colors=colors,
            hole=0.4,
            textinfo="percent+label",
        ),
        row=1,
        col=1,
    )

    fig.add_trace(
        go.Bar(
            name=f"Total {html_mod.escape(amount)}",
            x=labels,
            y=df["paid_total"],
            marker_color=colors,
            text=df["utilization_pct"].round(1).astype(str) + "% util.",
            textposition="outside",
        ),
        row=1,
        col=2,
    )

    fig.update_layout(
        height=420,
        margin={"t": 50, "b": 40, "l": 60, "r": 20},
        paper_bgcolor="white",
        plot_bgcolor="#F8FAFD",
        showlegend=False,
    )
    fig.update_yaxes(tickprefix="$", row=1, col=2)

    return _fig_card(fig) + _hidden_note(all_networks, df)


def _diagnosis_content(df: pd.DataFrame | None, amount: str = DEFAULT_AMOUNT) -> str:
    """Return HTML content for the Diagnosis Summary tab."""
    if df is None or df.empty:
        return '<div class="no-data">No diagnosis data available.</div>'

    shown = suppress_small_groups(df, ["diagnosis_code"])
    if shown.empty:
        return _ALL_HIDDEN
    top10 = shown.nlargest(10, "paid_total").copy()
    top10["diagnosis_code"] = top10["diagnosis_code"].fillna("Unknown").astype(str)

    fig = make_subplots(
        rows=1,
        cols=2,
        subplot_titles=(
            f"Top 10 Diagnosis Codes — Total {html_mod.escape(amount)}",
            "Claims Count",
        ),
        horizontal_spacing=0.14,
    )

    fig.add_trace(
        go.Bar(
            x=top10["paid_total"],
            y=top10["diagnosis_code"],
            orientation="h",
            marker_color=_BLUE,
            name=f"Total {html_mod.escape(amount)}",
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Bar(
            x=top10["claims"],
            y=top10["diagnosis_code"],
            orientation="h",
            marker_color=_LIGHT_BLUE,
            name="Claims",
        ),
        row=1,
        col=2,
    )

    fig.update_layout(
        height=420,
        margin={"t": 50, "b": 40, "l": 80, "r": 20},
        paper_bgcolor="white",
        plot_bgcolor="#F8FAFD",
        yaxis={"autorange": "reversed"},
        yaxis2={"autorange": "reversed"},
        showlegend=False,
    )
    # ICD-9 codes such as 4019 are labels; without this Plotly draws a number line.
    fig.update_yaxes(type="category")
    fig.update_xaxes(tickprefix="$", row=1, col=1)

    return _fig_card(fig) + _hidden_note(df, shown)


def _large_enough(df: pd.DataFrame, key: str) -> pd.DataFrame:
    """Return the rows of *df* with enough claims and enough members to publish.

    Many claims can still belong to one person, so a group counts as its claims or its
    members, whichever is fewer. Counting it that way inside the suppression, not as a
    filter after it, keeps the hidden groups from being worked out as a difference.
    """
    sized = df.assign(_size=df[["claims", "members"]].min(axis=1))
    return suppress_small_groups(sized, [key], count="_size").drop(columns="_size")


def _two_bars(
    df: pd.DataFrame, label: str, bars: list[tuple[str, str, str]], left_margin: int
) -> go.Figure:
    """Draw two bar charts side by side with one row per *label*, first row on top.

    Each bar is ``(column, title, colour)``. The first one is in dollars.
    """
    fig = make_subplots(
        rows=1, cols=2, subplot_titles=[title for _, title, _ in bars], horizontal_spacing=0.05
    )
    for col, (column, title, colour) in enumerate(bars, start=1):
        fig.add_trace(
            go.Bar(x=df[column], y=df[label], orientation="h", marker_color=colour, name=title),
            row=1,
            col=col,
        )
    fig.update_layout(
        height=460,
        margin={"t": 50, "b": 40, "l": left_margin, "r": 20},
        paper_bgcolor="white",
        plot_bgcolor="#F8FAFD",
        showlegend=False,
    )
    fig.update_yaxes(autorange="reversed", type="category")
    fig.update_yaxes(showticklabels=False, row=1, col=2)
    fig.update_xaxes(tickprefix="$", row=1, col=1)
    return fig


def _provider_content(df: pd.DataFrame | None, amount: str = DEFAULT_AMOUNT) -> str:
    """Return HTML content for the Providers tab."""
    if df is None or df.empty:
        return '<div class="no-data">No provider data available.</div>'

    shown = _large_enough(df, "source_id")
    if shown.empty:
        return _ALL_HIDDEN
    top10 = shown.nlargest(10, "paid_total").astype({"source_id": str})
    title = f"Top 10 Providers — Total {html_mod.escape(amount)}"
    fig = _two_bars(
        top10,
        "source_id",
        [("paid_total", title, _BLUE), ("claims", "Claims Count", _LIGHT_BLUE)],
        left_margin=100,
    )
    return _fig_card(fig) + _hidden_note(df, shown)


def _condition_content(df: pd.DataFrame | None, amount: str = DEFAULT_AMOUNT) -> str:
    """Return HTML content for the Chronic Conditions tab."""
    if df is None or df.empty:
        return '<div class="no-data">No chronic condition data available.</div>'

    shown = _large_enough(df, "condition")
    if shown.empty:
        return _ALL_HIDDEN
    rows = shown.sort_values("paid_per_member", ascending=False)
    rows = rows.assign(condition=rows["condition"].fillna("None listed"))
    title = f"{html_mod.escape(amount.capitalize())} per Member"
    fig = _two_bars(
        rows,
        "condition",
        [("paid_per_member", title, _BLUE), ("members", "Members", _LIGHT_BLUE)],
        left_margin=190,
    )
    overlap = (
        '<p style="margin-top:12px;font-size:0.78rem;color:#666;">'
        "A member with several conditions counts under each, so the bars overlap.</p>"
    )
    return _fig_card(fig) + overlap + _hidden_note(df, shown)


# Below this AUC the ranking is too close to guessing to act on.
_USEFUL_AUC = 0.6


def _no_signal_note(df: pd.DataFrame) -> str:
    """Return a warning when the model ranks members little better than guessing."""
    auc = pd.to_numeric(df.loc[df["measure"] == "AUC", "result"], errors="coerce")
    if auc.empty or auc.isna().all() or auc.iloc[0] >= _USEFUL_AUC:
        return ""
    return (
        '<p style="margin-bottom:16px;padding:10px 14px;background:#FFF4E5;border-radius:6px;">'
        f"With an AUC of {auc.iloc[0]:.2f}, this model is little better than guessing on this "
        "data, so do not use it to pick members. The figures show what the data can and cannot "
        "predict.</p>"
    )


def _model_content(df: pd.DataFrame | None) -> str:
    """Return HTML content for the Model Metrics tab."""
    if df is None or df.empty:
        return '<div class="no-data">No model metrics available. Run src.model first.</div>'

    cell = "padding:8px 16px;border-bottom:1px solid #eee;"
    rows_html = "".join(
        f'<tr><td style="{cell}">{html_mod.escape(str(measure))}</td>'
        f'<td style="{cell}font-weight:700;">{html_mod.escape(str(result))}</td>'
        f'<td style="{cell}color:#555;">{html_mod.escape(str(meaning))}</td></tr>'
        for measure, result, meaning in df[["measure", "result", "meaning"]].to_numpy()
    )

    return f"""
    <div class="card">
      <h3 style="margin-bottom:16px;color:#555;font-size:0.95rem;text-transform:uppercase;letter-spacing:0.05em;">
        Predictive Model — High-Cost Member Classification
      </h3>
      <p style="margin-bottom:16px;">A logistic regression predicts which members are in the top 10%
      by total amount. It is tested on members it was not trained on.</p>
      {_no_signal_note(df)}
      <table style="width:100%;border-collapse:collapse;font-size:0.9rem;">
        {rows_html}
      </table>
    </div>
    """


# ── Plotly JS embed helper ─────────────────────────────────────────────────────


def _get_plotly_js_tag() -> str:
    """Return a ``<script>`` tag containing the embedded Plotly JS bundle.

    Reads the bundle shipped with the installed ``plotly`` package so the
    resulting HTML is fully self-contained and works without any internet
    connection.

    Raises
    ------
    FileNotFoundError
        If the expected Plotly package data file cannot be located.  This
        typically means the installed version of plotly is too old or the
        package layout has changed.  Re-install with
        ``pip install 'plotly>=5.18.0,<6.0.0'``.
    """
    candidate = pathlib.Path(plotly.__file__).parent / "package_data" / "plotly.min.js"
    if candidate.exists():
        js = candidate.read_text(encoding="utf-8")
        return f"<script>{js}</script>"
    raise FileNotFoundError(
        f"Plotly JS bundle not found at '{candidate}'.  "
        "Re-install plotly with: pip install 'plotly>=5.18.0,<6.0.0'"
    )


# ── Dashboard assembly ─────────────────────────────────────────────────────────

_TABS = [
    ("kpis", "📈 KPIs"),
    ("monthly", "📅 Monthly Trends"),
    ("paid_to_billed", "💰 Paid-to-Billed"),
    ("network", "🌐 Network"),
    ("diagnosis", "🏥 Diagnosis"),
    ("providers", "🩺 Providers"),
    ("conditions", "❤️ Chronic Conditions"),
    ("model", "🤖 Model Metrics"),
]


# Each CSV tab: the summary it shows and the function that draws it.
_CSV_TABS = {
    "kpis": ("kpis", _kpis_content),
    "monthly": ("monthly", _monthly_content),
    "paid_to_billed": ("paid_to_billed", _paid_to_billed_content),
    "network": ("network_summary", _network_content),
    "diagnosis": ("diagnosis_summary", _diagnosis_content),
    "providers": ("provider_summary", _provider_content),
    "conditions": ("condition_summary", _condition_content),
}


def _build_tab_content(output_dir: str) -> tuple[dict[str, str], list[str]]:
    """Return HTML for each tab, and the tabs the source file has no data for."""
    amount = read_amount_name(output_dir)
    content: dict[str, str] = {}
    missing: list[str] = []
    for tab_id, (summary, draw) in _CSV_TABS.items():
        df = _read_csv(f"{summary}.csv", output_dir)
        if not_supplied(summary, df):
            missing.append(tab_id)
        else:
            content[tab_id] = draw(df, amount)
    content["model"] = _model_content(_read_csv("model_metrics.csv", output_dir))
    return content, missing


def _notes(output_dir: str, missing: list[str]) -> str:
    """Return the lines under the header: the data check result and the tabs left out."""
    notes = ""
    if result := read_data_check(output_dir):
        passed, message = result
        css = "data-check" if passed else "data-check failed"
        notes += f'<p class="{css}">{html_mod.escape(message)}</p>'
    if missing:
        names = ", ".join(tab_id.replace("_", " ") for tab_id in missing)
        notes += (
            f'<p class="left-out">Not shown, because the source file lacks the data: {names}.</p>'
        )
    return notes


def generate_dashboard(
    output_dir: str, client_name: str, brand_color: str = _BLUE, data_note: str = ""
) -> str:
    """Build a self-contained HTML dashboard string from pipeline CSV outputs.

    Parameters
    ----------
    output_dir:
        Directory containing the CSV files produced by ``src/transform.py``.
    client_name:
        Human-readable client name shown in the page header.
    brand_color:
        Hex colour used for the header and tab accents.
    data_note:
        Where the data comes from and how it may be used, shown under the header.

    Returns
    -------
    str
        Full HTML document as a string.
    """
    if not _PLOTLY_AVAILABLE:
        raise ImportError(
            "plotly is required to generate the HTML dashboard.  "
            "Install it with:  pip install 'plotly>=5.18.0,<6.0.0'"
        )

    tab_content_map, missing = _build_tab_content(output_dir)
    tabs = [(tab_id, label) for tab_id, label in _TABS if tab_id in tab_content_map]
    tab_buttons = "\n    ".join(
        f'<button class="tab-btn" data-tab="{tab_id}" onclick="showTab(\'{tab_id}\')">'
        f"{label}</button>"
        for tab_id, label in tabs
    )

    tab_panes = "\n  ".join(
        f'<div id="pane-{tab_id}" class="tab-pane">{tab_content_map[tab_id]}</div>'
        for tab_id, _ in tabs
    )

    timestamp = datetime.now(tz=UTC).strftime("%Y-%m-%d %H:%M")
    plotly_js = _get_plotly_js_tag()

    return _HTML_TEMPLATE.format(
        client_name=html_mod.escape(client_name),
        brand_color=brand_color,
        timestamp=timestamp,
        plotly_js=plotly_js,
        data_note=f'<p class="data-note">{html_mod.escape(data_note)}</p>' if data_note else "",
        notes=_notes(output_dir, missing),
        tab_buttons=tab_buttons,
        tab_panes=tab_panes,
    )


# ── CLI entry-point ────────────────────────────────────────────────────────────


def main(
    out: str,
    output_dir: str = "outputs",
    client_name: str = "Insurance Analytics",
    data_note: str = "",
) -> None:
    """Generate an interactive HTML dashboard and write it to *out*.

    Parameters
    ----------
    out:
        Destination path for the HTML file.
    output_dir:
        Directory containing the pipeline CSV outputs to read.
    client_name:
        Client name shown in the page header.
    data_note:
        Where the data comes from, shown under the header.
    """
    html = generate_dashboard(output_dir, client_name, data_note=data_note)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(html)
    print(f"[{client_name}] HTML dashboard written → {out}")


def cli(argv: list[str] | None = None) -> None:
    """Command-line entry point. Paths must stay inside the project folder."""
    ap = argparse.ArgumentParser(
        description="Generate an interactive HTML dashboard from pipeline CSV outputs."
    )
    ap.add_argument(
        "--out",
        default=None,
        help="Output HTML file path (default: <output-dir>/dashboard.html).",
    )
    ap.add_argument(
        "--output-dir",
        default="outputs",
        help="Directory containing pipeline CSV outputs (default: outputs).",
    )
    ap.add_argument(
        "--client-name",
        default="Insurance Analytics",
        help="Client name for the dashboard header (default: Insurance Analytics).",
    )
    ap.add_argument(
        "--data-note",
        default="",
        help="Where the data comes from, shown under the header (default: nothing).",
    )
    args = ap.parse_args(argv)
    output_dir = safe_path(args.output_dir)
    out_path = safe_path(args.out or os.path.join(args.output_dir, "dashboard.html"))
    main(
        out_path,
        output_dir=output_dir,
        client_name=args.client_name,
        data_note=args.data_note,
    )


if __name__ == "__main__":
    cli()
