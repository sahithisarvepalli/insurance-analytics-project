"""A bad client file fails loudly, naming the client, the file and the column (backlog task #3).

Covers the three ways a client's layout drifts: a column goes missing, a new
column appears, or a column's values change type. No database needed.
"""

from __future__ import annotations

import pandas as pd
import pytest
import yaml

from src.client_ingest import ClientFileError, load_client_data

_MAP = {
    "claim_no": "claim_id",
    "patient_id": "member_id",
    "physician_id": "provider_id",
    "service_dt": "service_date",
    "icd_code": "diagnosis_code",
    "cpt_code": "procedure_code",
    "charge_amt": "paid_amount",
}


def _good_claims() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "claim_no": ["C1", "C2", "C3"],
            "patient_id": ["M1", "M2", "M1"],
            "physician_id": ["P01", "P02", "P01"],
            "service_dt": ["2023-01-10", "2023-01-15", "2023-02-01"],
            "icd_code": ["E11.9", "I10", "M54.5"],
            "cpt_code": ["99213", "93000", "27447"],
            "charge_amt": ["120.50", "250", "98"],
        }
    )


def _load(tmp_path, claims: pd.DataFrame, **extra_cfg):
    csv = tmp_path / "claims.csv"
    claims.to_csv(csv, index=False)
    cfg = {
        "client_id": "acme",
        "files": {"claims": str(csv)},
        "column_map": {"claims": _MAP},
        **extra_cfg,
    }
    path = tmp_path / "acme.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return load_client_data(str(path)), str(csv)


def test_good_file_loads(tmp_path):
    result, _ = _load(tmp_path, _good_claims())
    claims = result["claims"]
    assert len(claims) == 3
    assert claims["paid_amount"].tolist() == [120.5, 250.0, 98.0]
    assert claims["service_date"].iloc[0] == pd.Timestamp("2023-01-10")


def test_missing_column_names_client_file_and_column(tmp_path):
    with pytest.raises(ClientFileError) as err:
        _load(tmp_path, _good_claims().drop(columns=["service_dt"]))
    msg = str(err.value)
    assert "acme" in msg
    assert "claims.csv" in msg
    assert "column 'service_date' is missing" in msg
    assert err.value.client_id == "acme"


def test_missing_column_is_not_filled_with_a_made_up_value(tmp_path):
    # Before: service_date became 2023-01-01, diagnosis Z00, procedure 99213.
    with pytest.raises(ClientFileError, match="'diagnosis_code' is missing"):
        _load(tmp_path, _good_claims().drop(columns=["icd_code"]))


def test_extra_column_is_reported(tmp_path):
    with pytest.raises(ClientFileError, match="column 'copay_amt' is not in the client config"):
        _load(tmp_path, _good_claims().assign(copay_amt="10"))


def test_extra_column_listed_as_ignored_is_dropped(tmp_path):
    result, _ = _load(
        tmp_path,
        _good_claims().assign(copay_amt="10"),
        ignore_columns={"claims": ["copay_amt"]},
    )
    assert "copay_amt" not in result["claims"].columns


def test_wrong_type_names_column_line_and_value(tmp_path):
    bad = _good_claims()
    bad.loc[1, "charge_amt"] = "N/A"
    bad.loc[2, "service_dt"] = "31/02/2023"
    with pytest.raises(ClientFileError) as err:
        _load(tmp_path, bad)
    msg = str(err.value)
    assert "column 'paid_amount' has 1 value(s) that are not a number (line 3: 'N/A')" in msg
    assert "column 'service_date' has 1 value(s) that are not a date (line 4: '31/02/2023')" in msg


def test_blank_required_value_is_reported(tmp_path):
    bad = _good_claims()
    bad.loc[0, "patient_id"] = ""
    with pytest.raises(ClientFileError, match="'member_id' has 1 empty value"):
        _load(tmp_path, bad)


def test_all_problems_reported_together(tmp_path):
    bad = _good_claims().drop(columns=["cpt_code"]).assign(note="x")
    bad.loc[0, "charge_amt"] = "abc"
    with pytest.raises(ClientFileError) as err:
        _load(tmp_path, bad)
    assert len(err.value.problems) == 3


def test_defaults_are_refused(tmp_path):
    claims = _good_claims()
    with pytest.raises(ValueError, match="Values must come from the client's file"):
        _load(
            tmp_path,
            claims,
            defaults={"claims": {"billed_amount": 0.0}},
        )


def test_custom_date_format(tmp_path):
    claims = _good_claims().assign(service_dt=["10/01/2023", "15/01/2023", "01/02/2023"])
    result, _ = _load(tmp_path, claims, date_format="%d/%m/%Y")
    assert result["claims"]["service_date"].iloc[1] == pd.Timestamp("2023-01-15")


def test_provider_flag_must_be_yes_or_no(tmp_path):
    providers = tmp_path / "providers.csv"
    pd.DataFrame({"physician_id": ["P01", "P02"], "in_network": ["Y", "maybe"]}).to_csv(
        providers, index=False
    )
    claims = tmp_path / "claims.csv"
    _good_claims().to_csv(claims, index=False)
    cfg = {
        "client_id": "acme",
        "files": {"claims": str(claims), "providers": str(providers)},
        "column_map": {"claims": _MAP, "providers": {"physician_id": "provider_id"}},
    }
    path = tmp_path / "acme.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    with pytest.raises(
        ClientFileError, match="'in_network' has 1 value\\(s\\) that are not a flag"
    ):
        load_client_data(str(path))


def test_repeated_claim_id_is_reported(tmp_path):
    claims = _good_claims()
    claims["claim_no"] = ["C1", "C2", " C1"]
    with pytest.raises(
        ClientFileError, match=r"'claim_id' repeats .* 1 row\(s\) \(line 4: ' C1'\)"
    ):
        _load(tmp_path, claims)


def test_blank_claim_ids_are_not_repeats(tmp_path):
    claims = _good_claims()
    claims["claim_no"] = ["C1", "", ""]
    result, _ = _load(tmp_path, claims)
    assert len(result["claims"]) == 3


@pytest.mark.parametrize("date", ["1900-01-01", "2027-01-02"])
def test_date_outside_the_warehouse_range_is_reported(tmp_path, monkeypatch, date):
    monkeypatch.setenv("RUN_DATE", "2026-01-01")
    claims = _good_claims()
    claims.loc[2, "service_dt"] = date
    with pytest.raises(
        ClientFileError, match=rf"1 date\(s\) outside 1990-01-01 to 2027-01-01 \(line 4: '{date}'"
    ):
        _load(tmp_path, claims)


def test_coverage_that_ends_before_it_starts_is_reported(tmp_path):
    members = tmp_path / "members.csv"
    pd.DataFrame(
        {
            "patient_id": ["M1", "M2"],
            "effective_date": ["2023-01-01", "2023-06-01"],
            "termination_date": ["2023-12-31", "2023-05-31"],
        }
    ).to_csv(members, index=False)
    claims = tmp_path / "claims.csv"
    _good_claims().to_csv(claims, index=False)
    cfg = {
        "client_id": "acme",
        "files": {"claims": str(claims), "members": str(members)},
        "column_map": {"claims": _MAP, "members": {"patient_id": "member_id"}},
    }
    path = tmp_path / "acme.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    with pytest.raises(
        ClientFileError,
        match=r"'termination_date' is before 'effective_date' on 1 row\(s\) \(line 3: '2023-05-31'\)",
    ):
        load_client_data(str(path))
