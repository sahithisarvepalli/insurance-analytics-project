"""Unit tests for src.kaggle_ingest — column mapping, derivation, and ingest logic."""

from __future__ import annotations

import hashlib
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
import yaml

from src.file_contract import SourceFileError
from src.kaggle_ingest import (
    _derive_members,
    _derive_providers,
    _ensure_kaggle_credentials,
    download_dataset,
    load_kaggle_data,
)

# ────────────────────────────────────────────────────────────────────────────
# Helpers
# ────────────────────────────────────────────────────────────────────────────


def _sample_claims() -> pd.DataFrame:
    """Return a minimal claims DataFrame for testing."""
    return pd.DataFrame(
        {
            "member_id": [1, 2, 3, 1],
            "provider_id": [10, 10, 20, 20],
            "paid_amount": [100.0, 200.0, 150.0, 50.0],
            "service_date": ["2023-01-01"] * 4,
            "diagnosis_code": ["Z00"] * 4,
            "procedure_code": ["99213"] * 4,
            "billed_amount": [120.0, 220.0, 170.0, 60.0],
            "allowed_amount": [110.0, 210.0, 160.0, 55.0],
            "place_of_service": ["Office"] * 4,
        }
    )


def _sample_claims_with_demographics() -> pd.DataFrame:
    """Return a claims DataFrame that includes Kaggle demographic columns."""
    return pd.DataFrame(
        {
            "member_id": [1, 2, 3, 1],
            "provider_id": [10, 10, 20, 20],
            "paid_amount": [100.0, 200.0, 150.0, 50.0],
            "age": [30, 45, 25, 30],
            "gender": ["M", "F", "M", "M"],
            "region": ["East", "West", "North", "East"],
            "service_date": ["2023-01-01"] * 4,
            "diagnosis_code": ["Z00"] * 4,
            "procedure_code": ["99213"] * 4,
            "billed_amount": [120.0, 220.0, 170.0, 60.0],
            "allowed_amount": [110.0, 210.0, 160.0, 55.0],
            "place_of_service": ["Office"] * 4,
        }
    )


# ────────────────────────────────────────────────────────────────────────────
# _derive_members
# ────────────────────────────────────────────────────────────────────────────


@pytest.mark.unit
def test_derive_members_returns_one_row_per_unique_member():
    claims = _sample_claims()
    members = _derive_members(claims)
    assert len(members) == claims["member_id"].nunique()


@pytest.mark.unit
def test_derive_members_required_columns_present():
    members = _derive_members(_sample_claims())
    for col in ("member_id", "dob", "gender", "region", "effective_date"):
        assert col in members.columns, f"Missing column: {col}"


@pytest.mark.unit
def test_derive_members_ids_match_claims():
    claims = _sample_claims()
    members = _derive_members(claims)
    assert set(members["member_id"]) == set(claims["member_id"].unique())


@pytest.mark.unit
def test_derive_members_uses_age_column_when_present():
    """When claims carry an 'age' column the derived dob must reflect it."""
    claims = _sample_claims_with_demographics()
    members = _derive_members(claims)
    # DOB should not be NaT when age is available
    assert members["dob"].notna().all()


@pytest.mark.unit
def test_derive_members_uses_gender_column_when_present():
    claims = _sample_claims_with_demographics()
    members = _derive_members(claims)
    assert set(members["gender"]).issubset({"M", "F"})


@pytest.mark.unit
def test_derive_members_uses_region_column_when_present():
    claims = _sample_claims_with_demographics()
    members = _derive_members(claims)
    assert set(members["region"]).issubset({"East", "West", "North", "South"})


@pytest.mark.unit
def test_derive_members_leaves_missing_demographics_empty():
    claims = _sample_claims()
    members = _derive_members(claims)
    for col in ("gender", "region", "dob", "effective_date"):
        assert members[col].isna().all(), col


@pytest.mark.unit
def test_derive_members_is_deterministic():
    """Derivation must produce identical results on repeated calls (no randomness)."""
    claims = _sample_claims_with_demographics()
    m1 = _derive_members(claims)
    m2 = _derive_members(claims)
    pd.testing.assert_frame_equal(m1, m2)


# ────────────────────────────────────────────────────────────────────────────
# _derive_providers
# ────────────────────────────────────────────────────────────────────────────


@pytest.mark.unit
def test_derive_providers_returns_one_row_per_unique_provider():
    claims = _sample_claims()
    providers = _derive_providers(claims)
    assert len(providers) == claims["provider_id"].nunique()


@pytest.mark.unit
def test_derive_providers_required_columns_present():
    providers = _derive_providers(_sample_claims())
    for col in ("provider_id", "specialty", "in_network", "region"):
        assert col in providers.columns, f"Missing column: {col}"


@pytest.mark.unit
def test_derive_providers_ids_match_claims():
    claims = _sample_claims()
    providers = _derive_providers(claims)
    assert set(providers["provider_id"]) == set(claims["provider_id"].unique())


@pytest.mark.unit
def test_derive_providers_leaves_attributes_empty():
    providers = _derive_providers(_sample_claims())
    assert providers[["specialty", "in_network", "region"]].isna().all().all()


@pytest.mark.unit
def test_derive_providers_is_deterministic():
    """Derivation must produce identical results on repeated calls (no randomness)."""
    claims = _sample_claims()
    p1 = _derive_providers(claims)
    p2 = _derive_providers(claims)
    pd.testing.assert_frame_equal(p1, p2)


# ────────────────────────────────────────────────────────────────────────────
# _ensure_kaggle_credentials
# ────────────────────────────────────────────────────────────────────────────


@pytest.mark.unit
def test_ensure_kaggle_credentials_passes_with_env_vars(monkeypatch):
    monkeypatch.setenv("KAGGLE_USERNAME", "user")
    monkeypatch.setenv("KAGGLE_KEY", "key123")
    _ensure_kaggle_credentials()  # should not raise


@pytest.mark.unit
def test_ensure_kaggle_credentials_raises_when_no_credentials(monkeypatch, tmp_path):
    monkeypatch.delenv("KAGGLE_USERNAME", raising=False)
    monkeypatch.delenv("KAGGLE_KEY", raising=False)
    with patch("pathlib.Path.home", return_value=tmp_path):
        with pytest.raises(EnvironmentError, match="Kaggle credentials not found"):
            _ensure_kaggle_credentials()


@pytest.mark.unit
def test_ensure_kaggle_credentials_passes_with_kaggle_json(monkeypatch, tmp_path):
    monkeypatch.delenv("KAGGLE_USERNAME", raising=False)
    monkeypatch.delenv("KAGGLE_KEY", raising=False)
    kaggle_dir = tmp_path / ".kaggle"
    kaggle_dir.mkdir()
    (kaggle_dir / "kaggle.json").write_text('{"username":"u","key":"k"}')
    with patch("pathlib.Path.home", return_value=tmp_path):
        _ensure_kaggle_credentials()  # should not raise


# ────────────────────────────────────────────────────────────────────────────
# download_dataset
# ────────────────────────────────────────────────────────────────────────────


@pytest.mark.unit
def test_download_dataset_calls_kaggle_api(monkeypatch, tmp_path):
    monkeypatch.setenv("KAGGLE_USERNAME", "user")
    monkeypatch.setenv("KAGGLE_KEY", "key")

    mock_api = MagicMock()
    mock_kaggle = MagicMock()
    mock_kaggle.api = mock_api

    with patch.dict("sys.modules", {"kaggle": mock_kaggle}):
        result = download_dataset("owner", "dataset", str(tmp_path))

    mock_api.authenticate.assert_called_once()
    mock_api.dataset_download_files.assert_called_once_with(
        "owner/dataset",
        path=str(tmp_path),
        unzip=True,
        quiet=False,
    )
    assert result == str(tmp_path)


@pytest.mark.unit
def test_download_dataset_raises_without_credentials(monkeypatch, tmp_path):
    monkeypatch.delenv("KAGGLE_USERNAME", raising=False)
    monkeypatch.delenv("KAGGLE_KEY", raising=False)
    with patch("pathlib.Path.home", return_value=tmp_path):
        with pytest.raises(EnvironmentError):
            download_dataset("owner", "dataset", str(tmp_path))


# ────────────────────────────────────────────────────────────────────────────
# load_kaggle_data
# ────────────────────────────────────────────────────────────────────────────


_CHARGES = {"claims": {"charges": "paid_amount"}}


def _write_config(tmp_path, active_dataset="test_ds", extra_files=None, col_map=None):
    """Write a minimal Kaggle YAML config to a temp file and return its path.

    The default map names the amount in ``_write_claims_csv``; pass ``{}`` for a file
    that already uses the pipeline's column names.
    """
    files = extra_files or {"claims": "claims.csv"}
    config = {
        "active_dataset": active_dataset,
        "datasets": {
            active_dataset: {
                "owner": "test_owner",
                "dataset": "test_dataset",
                "dest_dir": str(tmp_path / "kaggle"),
                "files": files,
                "column_map": _CHARGES if col_map is None else col_map,
            }
        },
    }
    path = tmp_path / "kaggle.yaml"
    path.write_text(yaml.safe_dump(config))
    return str(path)


def _write_claims_csv(dest_dir):
    """Write a minimal claims CSV to dest_dir and return the path."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / "claims.csv"
    df = pd.DataFrame(
        {
            "charges": [100.0, 200.0],
            "sex": ["M", "F"],
            "age": [30, 45],
            "region": ["East", "West"],
        }
    )
    df.to_csv(path, index=False)
    return path


@pytest.mark.unit
def test_load_kaggle_data_raises_when_no_active_dataset(tmp_path):
    cfg_path = tmp_path / "kaggle.yaml"
    cfg_path.write_text(yaml.safe_dump({"datasets": {}}))
    with pytest.raises(ValueError, match="active_dataset"):
        load_kaggle_data(str(cfg_path))


@pytest.mark.unit
def test_load_kaggle_data_raises_when_active_dataset_not_in_config(tmp_path):
    cfg_path = tmp_path / "kaggle.yaml"
    cfg_path.write_text(yaml.safe_dump({"active_dataset": "missing", "datasets": {}}))
    with pytest.raises(KeyError, match="missing"):
        load_kaggle_data(str(cfg_path))


@pytest.mark.unit
def test_load_kaggle_data_raises_when_claims_file_not_found(tmp_path, monkeypatch):
    dest_dir = tmp_path / "kaggle"
    dest_dir.mkdir()
    # download_dataset is a no-op so the configured claims.csv is never created
    monkeypatch.setattr("src.kaggle_ingest.download_dataset", lambda *a, **kw: None)
    cfg_path = _write_config(tmp_path, extra_files={"claims": "claims.csv"})
    with pytest.raises(FileNotFoundError, match="claims.csv"):
        load_kaggle_data(cfg_path)


@pytest.mark.unit
def test_load_kaggle_data_raises_when_no_claims_configured(tmp_path):
    dest_dir = tmp_path / "kaggle"
    dest_dir.mkdir()
    (dest_dir / "members.csv").write_text("member_id\n1\n")
    cfg_path = _write_config(tmp_path, extra_files={"members": "members.csv"})
    with pytest.raises(ValueError, match="claims"):
        load_kaggle_data(cfg_path)


@pytest.mark.unit
def test_load_kaggle_data_returns_all_three_roles(tmp_path):
    dest_dir = tmp_path / "kaggle"
    _write_claims_csv(dest_dir)
    cfg_path = _write_config(
        tmp_path,
        col_map={"claims": {"charges": "paid_amount", "sex": "gender"}},
    )
    result = load_kaggle_data(cfg_path)
    assert set(result.keys()) == {"members", "providers", "claims"}


@pytest.mark.unit
def test_load_kaggle_data_column_mapping_applied(tmp_path):
    dest_dir = tmp_path / "kaggle"
    _write_claims_csv(dest_dir)
    cfg_path = _write_config(
        tmp_path,
        col_map={"claims": {"charges": "paid_amount", "sex": "gender"}},
    )
    result = load_kaggle_data(cfg_path)
    assert "paid_amount" in result["claims"].columns
    assert "gender" in result["claims"].columns
    assert "charges" not in result["claims"].columns


@pytest.mark.unit
def test_load_kaggle_data_members_derived_when_absent(tmp_path):
    dest_dir = tmp_path / "kaggle"
    _write_claims_csv(dest_dir)
    cfg_path = _write_config(
        tmp_path,
        col_map={"claims": {"charges": "paid_amount"}},
    )
    result = load_kaggle_data(cfg_path)
    assert "members" in result
    assert not result["members"].empty


@pytest.mark.unit
def test_load_kaggle_data_providers_derived_when_absent(tmp_path):
    dest_dir = tmp_path / "kaggle"
    _write_claims_csv(dest_dir)
    cfg_path = _write_config(
        tmp_path,
    )
    result = load_kaggle_data(cfg_path)
    assert "providers" in result
    assert not result["providers"].empty


@pytest.mark.unit
def test_load_kaggle_data_uses_cached_data_without_downloading(tmp_path, monkeypatch):
    """load_kaggle_data must not call download when CSV files are already present."""
    dest_dir = tmp_path / "kaggle"
    _write_claims_csv(dest_dir)
    cfg_path = _write_config(tmp_path)

    download_called = []

    def fake_download(owner, dataset, dest_dir):
        download_called.append(True)
        return dest_dir

    monkeypatch.setattr("src.kaggle_ingest.download_dataset", fake_download)
    load_kaggle_data(cfg_path)
    assert not download_called, "download_dataset should not be called when cache exists"


@pytest.mark.unit
def test_load_kaggle_data_triggers_download_when_configured_file_absent(tmp_path, monkeypatch):
    """A stale cache dir with a different CSV must still trigger a download."""
    dest_dir = tmp_path / "kaggle"
    dest_dir.mkdir(parents=True)
    # Put an unrelated CSV in the cache dir — the configured claims.csv is missing
    (dest_dir / "unrelated.csv").write_text("x\n1\n")
    cfg_path = _write_config(tmp_path)

    download_called = []

    def fake_download(owner, dataset, dest):
        download_called.append(True)
        # Write the expected file so the subsequent read succeeds
        _write_claims_csv(dest_dir)
        return dest

    monkeypatch.setattr("src.kaggle_ingest.download_dataset", fake_download)
    load_kaggle_data(cfg_path)
    assert download_called, "download_dataset should be called when configured file is absent"


@pytest.mark.unit
def test_load_kaggle_data_derived_members_use_kaggle_demographics(tmp_path):
    """Members derived from Kaggle claims must reflect age, gender, and region columns."""
    dest_dir = tmp_path / "kaggle"
    dest_dir.mkdir(parents=True)
    claims_path = dest_dir / "claims.csv"
    pd.DataFrame(
        {
            "member_id": [1, 2],
            "provider_id": [10, 10],
            "paid_amount": [100.0, 200.0],
            "age": [30, 45],
            "gender": ["M", "F"],
            "region": ["East", "West"],
        }
    ).to_csv(claims_path, index=False)
    cfg_path = _write_config(tmp_path, col_map={})
    result = load_kaggle_data(cfg_path)
    members = result["members"]
    assert members["dob"].notna().all(), "dob must be derived from age"
    assert set(members["gender"]).issubset({"M", "F"})
    assert set(members["region"]).issubset({"East", "West"})


@pytest.mark.unit
def test_load_kaggle_data_fk_validation_raises_when_members_missing_member_id_column(tmp_path):
    """Explicit members file without member_id column must raise ValueError."""
    dest_dir = tmp_path / "kaggle"
    dest_dir.mkdir(parents=True)
    _write_claims_csv(dest_dir)
    # members file that lacks member_id
    members_path = dest_dir / "members.csv"
    pd.DataFrame({"name": ["Alice"]}).to_csv(members_path, index=False)

    cfg_path = _write_config(
        tmp_path,
        extra_files={"claims": "claims.csv", "members": "members.csv"},
    )
    with pytest.raises(ValueError, match="member_id"):
        load_kaggle_data(cfg_path)


@pytest.mark.unit
def test_load_kaggle_data_fk_validation_raises_when_members_have_missing_ids(tmp_path):
    """Claims referencing member_ids absent from the members table must raise ValueError."""
    dest_dir = tmp_path / "kaggle"
    dest_dir.mkdir(parents=True)
    # Claims reference member_ids 1 and 2
    claims_path = dest_dir / "claims.csv"
    pd.DataFrame(
        {
            "member_id": [1, 2],
            "provider_id": [10, 10],
            "paid_amount": [100.0, 200.0],
        }
    ).to_csv(claims_path, index=False)
    # Members table only covers member_id=1
    members_path = dest_dir / "members.csv"
    pd.DataFrame({"member_id": [1]}).to_csv(members_path, index=False)

    cfg_path = _write_config(
        tmp_path,
        extra_files={"claims": "claims.csv", "members": "members.csv"},
        col_map={},
    )
    with pytest.raises(ValueError, match="missing member_id"):
        load_kaggle_data(cfg_path)


@pytest.mark.unit
def test_load_kaggle_data_fk_validation_raises_when_providers_missing_provider_id_column(
    tmp_path,
):
    """Explicit providers file without provider_id column must raise ValueError."""
    dest_dir = tmp_path / "kaggle"
    dest_dir.mkdir(parents=True)
    _write_claims_csv(dest_dir)
    providers_path = dest_dir / "providers.csv"
    pd.DataFrame({"specialty": ["PCP"]}).to_csv(providers_path, index=False)

    cfg_path = _write_config(
        tmp_path,
        extra_files={"claims": "claims.csv", "providers": "providers.csv"},
    )
    with pytest.raises(ValueError, match="provider_id"):
        load_kaggle_data(cfg_path)


@pytest.mark.unit
def test_load_kaggle_data_fk_validation_raises_when_providers_have_missing_ids(tmp_path):
    """Claims referencing provider_ids absent from providers table must raise ValueError."""
    dest_dir = tmp_path / "kaggle"
    dest_dir.mkdir(parents=True)
    claims_path = dest_dir / "claims.csv"
    pd.DataFrame(
        {
            "member_id": [1, 1],
            "provider_id": [10, 20],
            "paid_amount": [100.0, 200.0],
        }
    ).to_csv(claims_path, index=False)
    # Providers table only covers provider_id=10
    providers_path = dest_dir / "providers.csv"
    pd.DataFrame({"provider_id": [10]}).to_csv(providers_path, index=False)

    cfg_path = _write_config(
        tmp_path,
        extra_files={"claims": "claims.csv", "providers": "providers.csv"},
        col_map={},
    )
    with pytest.raises(ValueError, match="missing provider_id"):
        load_kaggle_data(cfg_path)


@pytest.mark.unit
def test_a_code_missing_from_the_value_map_stops_the_load(tmp_path):
    """A new state code must not load as an empty region."""
    dest_dir = tmp_path / "kaggle"
    dest_dir.mkdir()
    pd.DataFrame({"state": [5, 99, None], "paid_amount": [1.0, 2.0, 3.0]}).to_csv(
        dest_dir / "claims.csv", index=False
    )
    cfg_path = _write_config(tmp_path, col_map={"claims": {"state": "region"}})
    config = yaml.safe_load(open(cfg_path, encoding="utf-8"))
    config["datasets"]["test_ds"]["value_map"] = {"claims": {"region": {5: "CA"}}}
    with open(cfg_path, "w", encoding="utf-8") as fh:
        yaml.safe_dump(config, fh)
    with pytest.raises(ValueError, match="region.*99"):
        load_kaggle_data(cfg_path)


# ────────────────────────────────────────────────────────────────────────────
# File contract: a Kaggle file fails loudly, as a client file does
# ────────────────────────────────────────────────────────────────────────────


@pytest.mark.unit
def test_a_renamed_source_column_stops_the_load(tmp_path):
    """A mapped column the source renamed must not load as an empty column."""
    dest_dir = tmp_path / "kaggle"
    dest_dir.mkdir()
    pd.DataFrame({"charges": [1.0], "gender_code": ["M"]}).to_csv(
        dest_dir / "claims.csv", index=False
    )
    cfg_path = _write_config(
        tmp_path, col_map={"claims": {"charges": "paid_amount", "sex": "gender"}}
    )
    with pytest.raises(SourceFileError, match="'sex' is in the column map but not in the file"):
        load_kaggle_data(cfg_path)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("column", "values", "message"),
    [
        ("charges", ["100", "N/A"], r"'paid_amount' has 1 value\(s\) that are not a number"),
        ("charges", ["100", ""], r"'paid_amount' has 1 empty value"),
        ("member_id", ["M1", ""], r"'member_id' has 1 empty value"),
        (
            "service_date",
            ["2023-01-01", "31/01/2023"],
            r"'service_date' has 1 value\(s\) that are not a date",
        ),
    ],
)
def test_a_bad_value_stops_the_load(tmp_path, column, values, message):
    dest_dir = tmp_path / "kaggle"
    dest_dir.mkdir()
    claims = pd.DataFrame(
        {"charges": ["100", "200"], "member_id": ["M1", "M2"], "service_date": ["2023-01-01"] * 2}
    )
    claims[column] = values
    claims.to_csv(dest_dir / "claims.csv", index=False)
    cfg_path = _write_config(tmp_path)
    with pytest.raises(SourceFileError, match=message):
        load_kaggle_data(cfg_path, run_date="2024-01-01")


@pytest.mark.unit
def test_a_file_without_an_amount_stops_the_load(tmp_path):
    dest_dir = tmp_path / "kaggle"
    dest_dir.mkdir()
    pd.DataFrame({"member_id": [1]}).to_csv(dest_dir / "claims.csv", index=False)
    cfg_path = _write_config(tmp_path, col_map={})
    with pytest.raises(SourceFileError, match="'paid_amount' is missing"):
        load_kaggle_data(cfg_path)


@pytest.mark.unit
def test_a_claim_repeated_across_split_files_stops_the_load(tmp_path):
    dest_dir = tmp_path / "kaggle"
    dest_dir.mkdir()
    for name in ("inpatient", "outpatient"):
        pd.DataFrame({"ClaimID": ["CLM1"], "charges": [10.0]}).to_csv(
            dest_dir / f"{name}.csv", index=False
        )
    cfg_path = _write_config(
        tmp_path,
        extra_files={"claims": {"Inpatient": "inpatient.csv", "Outpatient": "outpatient.csv"}},
        col_map={"claims": {"ClaimID": "claim_id", "charges": "paid_amount"}},
    )
    with pytest.raises(SourceFileError, match="'claim_id' repeats an earlier claim on 1 row"):
        load_kaggle_data(cfg_path)


def _pin_config(cfg_path: str, pins: dict) -> None:
    """Add *pins* to the one dataset in the config at *cfg_path*."""
    with open(cfg_path, encoding="utf-8") as fh:
        config = yaml.safe_load(fh)
    config["datasets"][config["active_dataset"]]["pins"] = pins
    with open(cfg_path, "w", encoding="utf-8") as fh:
        yaml.safe_dump(config, fh)


@pytest.mark.unit
def test_a_pinned_file_loads(tmp_path):
    path = _write_claims_csv(tmp_path / "kaggle")
    cfg_path = _write_config(tmp_path)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    _pin_config(cfg_path, {"claims.csv": {"rows": 2, "sha256": sha}})
    assert len(load_kaggle_data(cfg_path)["claims"]) == 2


@pytest.mark.unit
def test_a_new_version_of_a_pinned_file_stops_the_load(tmp_path):
    path = _write_claims_csv(tmp_path / "kaggle")
    cfg_path = _write_config(tmp_path)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    _pin_config(cfg_path, {"claims.csv": {"rows": 2, "sha256": sha}})
    with open(path, "a", encoding="utf-8") as fh:
        fh.write("300.0,F,50,North\n")
    with pytest.raises(SourceFileError, match="expected 2 rows .* found 3 rows"):
        load_kaggle_data(cfg_path)


@pytest.mark.unit
def test_every_configured_kaggle_file_is_pinned():
    with open("config/kaggle.yaml", encoding="utf-8") as fh:
        datasets = yaml.safe_load(fh)["datasets"]
    for name, dataset in datasets.items():
        files = dataset["files"].values()
        names = [
            f for entry in files for f in (entry.values() if isinstance(entry, dict) else [entry])
        ]
        pins = dataset.get("pins", {})
        for filename in names:
            assert set(pins.get(filename, {})) == {"rows", "sha256"}, f"{name}: {filename}"
