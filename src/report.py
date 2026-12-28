"""Generate an insurance compliance Excel summary report from the transform and model outputs.

The report conforms to standard insurance analytics reporting requirements and
includes the following worksheets:

* **KPIs** — claim counts, paid totals, and averages segmented by age band,
  member region, and network status.
* **Monthly** — monthly trend summary of claims and paid amounts.
* **PaidToBilled** — paid, allowed, and billed amounts with derived paid-to-billed
  percentage and allowed ratio percentage by region and network status.
* **NetworkUtilization** — in-network vs out-of-network claim counts, costs,
  and network penetration percentages.
* **DiagnosisSummary** — claims and costs ranked by ICD diagnosis code.
* **Providers** — claims, members and costs of each provider.
* **ChronicConditions** — members and costs by chronic condition.
* **Model_Metrics** — how well the model finds high-cost members it was not trained on.

A worksheet or column the source file has no data for is left out. Amounts carry the
source file's own name.
"""

import argparse
import os

import pandas as pd

from .paths import safe_path
from .source_data import not_supplied, read_amount_name, supplied_columns


def _read_output(filename: str, output_dir: str = "outputs") -> pd.DataFrame | None:
    """Read a CSV from *output_dir*; return None if absent."""
    path = os.path.join(output_dir, filename)
    return pd.read_csv(path) if os.path.exists(path) else None


_REQUIRED_KPI_COLUMNS = {
    "age_band",
    "member_region",
    "in_network",
    "claims",
    "paid_total",
    "paid_avg",
}
_REQUIRED_MONTHLY_COLUMNS = {"month", "member_region", "in_network", "claims", "paid_total"}
_REQUIRED_PAID_TO_BILLED_COLUMNS = {
    "member_region",
    "in_network",
    "claims",
    "billed_total",
    "allowed_total",
    "paid_total",
    "paid_to_billed_pct",
    "allowed_ratio_pct",
}
_REQUIRED_NETWORK_COLUMNS = {"in_network", "claims", "paid_total", "paid_avg", "utilization_pct"}
_REQUIRED_DIAGNOSIS_COLUMNS = {"diagnosis_code", "claims", "paid_total", "paid_avg", "billed_total"}
_REQUIRED_PROVIDER_COLUMNS = {"source_id", "claims", "members", "paid_total", "paid_avg"}
_REQUIRED_CONDITION_COLUMNS = {"condition", "members", "claims", "paid_total", "paid_per_member"}


def validate_kpis(df: pd.DataFrame) -> None:
    """Raise ValueError if the KPIs DataFrame is missing required columns."""
    missing = _REQUIRED_KPI_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(f"KPIs output is missing required columns: {sorted(missing)}")


def validate_monthly(df: pd.DataFrame) -> None:
    """Raise ValueError if the monthly DataFrame is missing required columns."""
    missing = _REQUIRED_MONTHLY_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(f"Monthly output is missing required columns: {sorted(missing)}")


def validate_paid_to_billed(df: pd.DataFrame) -> None:
    """Raise ValueError if the paid-to-billed DataFrame is missing required columns."""
    missing = _REQUIRED_PAID_TO_BILLED_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(f"Paid-to-billed output is missing required columns: {sorted(missing)}")


def validate_network_summary(df: pd.DataFrame) -> None:
    """Raise ValueError if the network summary DataFrame is missing required columns."""
    missing = _REQUIRED_NETWORK_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(
            f"Network utilization output is missing required columns: {sorted(missing)}"
        )


def validate_diagnosis_summary(df: pd.DataFrame) -> None:
    """Raise ValueError if the diagnosis summary DataFrame is missing required columns."""
    missing = _REQUIRED_DIAGNOSIS_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(f"Diagnosis summary output is missing required columns: {sorted(missing)}")


def validate_provider_summary(df: pd.DataFrame) -> None:
    """Raise ValueError if the provider summary DataFrame is missing required columns."""
    missing = _REQUIRED_PROVIDER_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(f"Provider summary output is missing required columns: {sorted(missing)}")


def validate_condition_summary(df: pd.DataFrame) -> None:
    """Raise ValueError if the condition summary DataFrame is missing required columns."""
    missing = _REQUIRED_CONDITION_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(f"Condition summary output is missing required columns: {sorted(missing)}")


_SHEET_MAP: dict[str, str] = {
    "kpis": "KPIs",
    "monthly": "Monthly",
    "paid_to_billed": "PaidToBilled",
    "network_summary": "NetworkUtilization",
    "diagnosis_summary": "DiagnosisSummary",
    "provider_summary": "Providers",
    "condition_summary": "ChronicConditions",
    "model_metrics": "Model_Metrics",
}

_VALIDATORS = {
    "kpis": validate_kpis,
    "monthly": validate_monthly,
    "paid_to_billed": validate_paid_to_billed,
    "network_summary": validate_network_summary,
    "diagnosis_summary": validate_diagnosis_summary,
    "provider_summary": validate_provider_summary,
    "condition_summary": validate_condition_summary,
}


def _load_outputs(output_dir: str = "outputs") -> dict[str, pd.DataFrame | None]:
    """Read all pipeline output files from *output_dir*, by key."""
    return {
        "kpis": _read_output("kpis.csv", output_dir),
        "monthly": _read_output("monthly.csv", output_dir),
        "paid_to_billed": _read_output("paid_to_billed.csv", output_dir),
        "network_summary": _read_output("network_summary.csv", output_dir),
        "diagnosis_summary": _read_output("diagnosis_summary.csv", output_dir),
        "provider_summary": _read_output("provider_summary.csv", output_dir),
        "condition_summary": _read_output("condition_summary.csv", output_dir),
        "model_metrics": _read_output("model_metrics.csv", output_dir),
    }


def _validate_outputs(outputs: dict[str, pd.DataFrame | None]) -> None:
    """Run column-level validation for every non-None output DataFrame."""
    for key, validator in _VALIDATORS.items():
        df = outputs.get(key)
        if df is not None:
            validator(df)


def _write_workbook(xl: pd.ExcelWriter, outputs: dict[str, pd.DataFrame | None]) -> int:
    """Write all data sheets to *xl*; return the number of sheets written."""
    sheets_written = 0
    for key, sheet_name in _SHEET_MAP.items():
        df = outputs.get(key)
        if df is not None:
            df.to_excel(xl, sheet_name=sheet_name, index=False)
            sheets_written += 1
    if sheets_written == 0:
        pd.DataFrame({"status": ["No output data available. Run the pipeline first."]}).to_excel(
            xl, sheet_name="Summary", index=False
        )
        sheets_written += 1
    return sheets_written


def main(out, output_dir: str = "outputs", client_name: str = "Insurance Analytics"):
    """Compile insurance compliance KPI outputs into a single Excel workbook.

    Parameters
    ----------
    out:
        Destination path for the Excel workbook.
    output_dir:
        Directory containing the pipeline CSV outputs to read.
    client_name:
        Client name included in the workbook filename and used for logging.
    """
    outputs = _load_outputs(output_dir)
    _validate_outputs(outputs)
    amount = read_amount_name(output_dir)
    outputs = {
        key: supplied_columns(df, amount)
        for key, df in outputs.items()
        if df is not None and not not_supplied(key, df)
    }
    with pd.ExcelWriter(out, engine="openpyxl") as xl:
        _write_workbook(xl, outputs)
    print(f"[{client_name}] Wrote", out)


def cli(argv: list[str] | None = None) -> None:
    """Command-line entry point. Paths must stay inside the project folder."""
    ap = argparse.ArgumentParser(
        description="Generate an insurance compliance Excel report from transform outputs."
    )
    ap.add_argument(
        "--out",
        default=None,
        help="Output Excel file path (default: <output-dir>/insurance_summary.xlsx).",
    )
    ap.add_argument(
        "--output-dir",
        default="outputs",
        help="Directory containing pipeline CSV outputs (default: outputs).",
    )
    ap.add_argument(
        "--client-name",
        default="Insurance Analytics",
        help="Client name for the report (default: Insurance Analytics).",
    )
    args = ap.parse_args(argv)
    output_dir = safe_path(args.output_dir)
    out_path = safe_path(args.out or os.path.join(args.output_dir, "insurance_summary.xlsx"))
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    main(out_path, output_dir=output_dir, client_name=args.client_name)


if __name__ == "__main__":
    cli()
