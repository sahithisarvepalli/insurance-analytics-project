"""Kaggle dataset ingestion — download and map external datasets to the pipeline schema.

Usage
-----
1. Set credentials::

    export KAGGLE_USERNAME=your_username
    export KAGGLE_KEY=your_api_key

   Or place ``~/.kaggle/kaggle.json`` (downloaded from kaggle.com → Account → API).

2. Configure the dataset in ``config/kaggle.yaml`` (select ``active_dataset`` and fill
   the matching ``column_map`` entries). Schema columns the source lacks stay empty.

3. Run the loader::

    python -m src.load
    # or with another config file or dataset:
    python -m src.load --kaggle-config path/to/kaggle.yaml --kaggle-dataset healthcare_admissions
"""

from __future__ import annotations

import csv
import hashlib
import logging
import os
import pathlib

import pandas as pd
import yaml

from .file_contract import SourceFileError, blank, check_contract, describe, repeated_claims
from .run_date import resolve_run_date
from .source_data import amount_name

logger = logging.getLogger(__name__)

_DEFAULT_CONFIG = "config/kaggle.yaml"
_SOURCE_NAME = "Kaggle source"  # how an error names the file
_CODE_COLUMNS = ("diagnosis_code", "procedure_code")

# A Kaggle file has fewer columns than a client file: missing IDs are made up and other
# columns stay empty. The amount is what every report is about, so it is required.
# Every schema column the file does have is still type-checked (src/file_contract.py).
_REQUIRED = {"claims": {"paid_amount": "number"}}
# Keys that, when present, must be filled in: a blank one would load as an empty key.
_NOT_BLANK = {"claims": ("member_id", "provider_id", "service_date")}

# ────────────────────────────────────────────────────────────────────────────
# Credential helpers
# ────────────────────────────────────────────────────────────────────────────


def _ensure_kaggle_credentials() -> None:
    """Verify Kaggle credentials are available; raise ``EnvironmentError`` if missing."""
    if os.getenv("KAGGLE_USERNAME") and os.getenv("KAGGLE_KEY"):
        return
    if (pathlib.Path.home() / ".kaggle" / "kaggle.json").exists():
        return
    raise OSError(
        "Kaggle credentials not found. "
        "Set the KAGGLE_USERNAME and KAGGLE_KEY environment variables, "
        "or place your API token at ~/.kaggle/kaggle.json. "
        "See https://www.kaggle.com/docs/api for instructions."
    )


# ────────────────────────────────────────────────────────────────────────────
# Download
# ────────────────────────────────────────────────────────────────────────────


def download_dataset(owner: str, dataset: str, dest_dir: str = "data/kaggle") -> str:
    """Download a Kaggle dataset, unzip it, and return the destination directory.

    Parameters
    ----------
    owner:
        Kaggle username or organisation that owns the dataset.
    dataset:
        Dataset slug as it appears in the Kaggle URL.
    dest_dir:
        Local directory to store the extracted files.

    Returns
    -------
    str
        Absolute path to *dest_dir* after the download.
    """
    _ensure_kaggle_credentials()
    # Imported here on purpose: `import kaggle` signs in to the Kaggle API as soon as
    # it loads and fails without credentials. A top-level import would break every
    # run that never downloads (client CSV loads, tests), so it stays in this function.
    import kaggle  # noqa: PLC0415  # pylint: disable=import-outside-toplevel

    os.makedirs(dest_dir, exist_ok=True)
    logger.info("Downloading Kaggle dataset %s/%s …", owner, dataset)
    kaggle.api.authenticate()
    kaggle.api.dataset_download_files(
        f"{owner}/{dataset}",
        path=dest_dir,
        unzip=True,
        quiet=False,
    )
    logger.info("Download complete → %s", dest_dir)
    return dest_dir


# ────────────────────────────────────────────────────────────────────────────
# Derivation helpers (used when members / providers are not in the dataset)
# ────────────────────────────────────────────────────────────────────────────


def _derive_members(
    claims_df: pd.DataFrame, run_date: pd.Timestamp | str | None = None
) -> pd.DataFrame:
    """Build a *members* DataFrame from unique ``member_id`` values in claims.

    When the claims data contains demographic columns produced by Kaggle column
    mapping (``age``, ``gender``, ``region``, ``smoker``) those values are used directly.
    Columns the source does not have stay empty.
    """
    unique_claims = claims_df.drop_duplicates(subset=["member_id"]).reset_index(drop=True)
    member_ids = unique_claims["member_id"].values

    # Derive DOB from age on the run date, so a reload for the same date gives the same DOBs.
    # Use 365.25 days/year to account for leap years in the conversion.
    if "age" in unique_claims.columns:
        as_of = resolve_run_date(run_date)
        dob: pd.Series = as_of - pd.to_timedelta(
            pd.to_numeric(unique_claims["age"], errors="coerce") * 365.25,
            unit="D",
        )
    else:
        dob = pd.Series([pd.NaT] * len(unique_claims))

    gender = unique_claims["gender"].values if "gender" in unique_claims.columns else None
    region = unique_claims["region"].values if "region" in unique_claims.columns else None
    smoker = unique_claims["smoker"].values if "smoker" in unique_claims.columns else None

    return pd.DataFrame(
        {
            "member_id": member_ids,
            "person_id": member_ids,
            "dob": dob.values,
            "gender": gender,
            "region": region,
            "smoker": smoker,
            "effective_date": pd.NaT,
            "termination_date": pd.NaT,
        }
    )


def _derive_providers(claims_df: pd.DataFrame) -> pd.DataFrame:
    """Build a *providers* DataFrame from unique ``provider_id`` values in claims.

    A claims file has no provider attributes, so they stay empty.
    """
    provider_ids = claims_df["provider_id"].dropna().unique()
    return pd.DataFrame(
        {
            "provider_id": provider_ids,
            "specialty": None,
            "in_network": None,
            "region": None,
        }
    )


# ────────────────────────────────────────────────────────────────────────────
# Public API helpers
# ────────────────────────────────────────────────────────────────────────────


def _parse_dataset_config(
    config_path: str,
    active_dataset: str | None = None,
) -> tuple[str, str, str, dict, dict]:
    """Read *config_path* and return ``(owner, dataset, dest_dir, files, col_maps)``.

    Parameters
    ----------
    active_dataset:
        Override the ``active_dataset`` key from the YAML file.  Useful for
        selecting a non-default dataset at runtime without editing the config.

    Raises
    ------
    ValueError
        If ``active_dataset`` is missing.
    KeyError
        If the named ``active_dataset`` is not defined under ``datasets``.
    """
    with open(config_path, encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)

    active = active_dataset or cfg.get("active_dataset")
    if not active:
        raise ValueError("'active_dataset' is not set in the Kaggle config.")

    datasets = cfg.get("datasets", {})
    if active not in datasets:
        raise KeyError(
            f"Dataset '{active}' not found in config. Available datasets: {list(datasets.keys())}"
        )

    dataset_cfg = datasets[active]
    owner: str = dataset_cfg["owner"]
    dataset: str = dataset_cfg["dataset"]
    dest_dir: str = dataset_cfg.get("dest_dir", f"data/kaggle/{active}")
    files: dict = dataset_cfg.get("files", {})
    col_maps: dict = dataset_cfg.get("column_map", {})
    return owner, dataset, dest_dir, files, col_maps


def _dataset_options(config_path: str, active_dataset: str | None = None) -> dict:
    """Return the dataset's optional settings: ``value_map``, ``conditions``, ``amount_name``."""
    with open(config_path, encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    return cfg["datasets"][active_dataset or cfg["active_dataset"]]


def kaggle_amount_name(config_path: str, active_dataset: str | None = None) -> str:
    """Return the dataset's own name for the paid amount, such as ``billing amount``.

    ``amount_name`` in the config spells it out when the source column is an abbreviation.
    """
    spelled_out = _dataset_options(config_path, active_dataset).get("amount_name")
    if spelled_out:
        return str(spelled_out)
    col_maps = _parse_dataset_config(config_path, active_dataset)[4]
    return amount_name(col_maps.get("claims", {}))


def _role_paths(files: dict) -> list[tuple[str, str | None, str]]:
    """Return ``(role, place_of_service, filename)`` for every configured file.

    Claims split by setting are listed as ``{place_of_service: filename}``.
    """
    paths: list[tuple[str, str | None, str]] = []
    for role, entry in files.items():
        if isinstance(entry, dict):
            paths += [(role, place, filename) for place, filename in entry.items()]
        else:
            paths.append((role, None, entry))
    return paths


def _needs_download(dest_dir: str, files: dict) -> bool:
    """Return ``True`` when the dataset must be (re-)downloaded."""
    if not os.path.isdir(dest_dir):
        return True
    if files:
        return any(
            not os.path.isfile(os.path.join(dest_dir, filename))
            for _, _, filename in _role_paths(files)
        )
    return not any(f.lower().endswith(".csv") for f in os.listdir(dest_dir))


def _file_pin(path: str) -> dict:
    """Return the data row count and SHA-256 of the file at *path*."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    with open(path, newline="", encoding="utf-8") as fh:
        rows = max(sum(1 for _ in csv.reader(fh)) - 1, 0)
    return {"rows": rows, "sha256": digest.hexdigest()}


def _check_pins(dest_dir: str, files: dict, pins: dict | None) -> None:
    """Raise ``SourceFileError`` if a file is not the version its figures were checked against.

    Kaggle serves the newest version of a dataset. Without a pin, an upstream edit would
    publish different figures from a green run. A new version is taken on purpose, by
    updating ``pins`` in ``config/kaggle.yaml``.
    """
    if not pins:
        return
    problems = []
    for _, _, filename in _role_paths(files):
        expected = pins.get(filename)
        if expected is None:
            problems.append(f"{filename}: no pin in config/kaggle.yaml")
            continue
        path = os.path.join(dest_dir, filename)
        if not os.path.exists(path):
            continue  # _load_role_files names the missing file
        found = _file_pin(path)
        if found != {"rows": int(expected["rows"]), "sha256": str(expected["sha256"])}:
            problems.append(
                f"{filename}: expected {expected['rows']} rows and SHA-256 {expected['sha256']}, "
                f"found {found['rows']} rows and SHA-256 {found['sha256']}"
            )
    if problems:
        raise SourceFileError(_SOURCE_NAME, dest_dir, problems)


def _load_role_files(
    dest_dir: str,
    files: dict,
    col_maps: dict,
    run_date: pd.Timestamp | str | None = None,
) -> dict[str, pd.DataFrame]:
    """Read each configured file, apply its column map and check it against the file contract.

    A file stops the load, with every problem listed, when a mapped column is gone (the
    source changed its layout), a mapped value has the wrong type, the amount or a key
    is blank, or a claim is dated outside the warehouse's range.
    """
    parts: dict[str, list[pd.DataFrame]] = {}
    for role, place, filename in _role_paths(files):
        path = os.path.join(dest_dir, filename)
        if not os.path.exists(path):
            raise FileNotFoundError(
                f"Expected file '{filename}' not found at '{path}'. "
                "Check the 'files' section in config/kaggle.yaml."
            )
        df = _read_source(path, role, col_maps.get(role, {}), run_date)
        if place is not None:
            df["place_of_service"] = place
        parts.setdefault(role, []).append(df)
        logger.info("Loaded %d rows for role '%s' from %s", len(df), role, path)
    result = {
        role: frames[0] if len(frames) == 1 else pd.concat(frames, ignore_index=True)
        for role, frames in parts.items()
    }
    # Each file was checked alone; a claim repeated across split files is caught here.
    if len(parts.get("claims", ())) > 1:
        repeated = repeated_claims(result["claims"])
        if repeated:
            raise SourceFileError(_SOURCE_NAME, dest_dir, repeated)
    return result


def _read_source(
    path: str, role: str, col_map: dict, run_date: pd.Timestamp | str | None
) -> pd.DataFrame:
    """Read one file, rename its columns and raise ``SourceFileError`` if it breaks the contract."""
    # Codes are text: read as a number, diagnosis "0389" would lose its first digit.
    codes = {source: str for source, target in col_map.items() if target in _CODE_COLUMNS}
    # Only blank cells are missing, so a stray "N/A" in an amount is caught, not read as empty.
    raw = pd.read_csv(path, dtype=codes, keep_default_na=False, na_values=[""])
    df = raw.rename(columns=col_map)
    problems = _missing_mapped_columns(raw, col_map) + _check_source(df, role, run_date)
    if problems:
        raise SourceFileError(_SOURCE_NAME, path, problems)
    return df


def _missing_mapped_columns(df: pd.DataFrame, col_map: dict) -> list[str]:
    """Columns the map names that the file no longer has: a renamed column would load empty."""
    return [
        f"column '{source}' is in the column map but not in the file"
        for source in col_map
        if source not in df.columns
    ]


def _check_source(df: pd.DataFrame, role: str, run_date: pd.Timestamp | str | None) -> list[str]:
    """Return one message per broken rule in a mapped Kaggle frame (empty list = OK)."""
    problems = check_contract(df, role, "ISO8601", run_date, required=_REQUIRED.get(role, {}))
    for col in _NOT_BLANK.get(role, ()):
        if col in df.columns:
            empty = blank(df[col])
            if empty.any():
                problems.append(
                    f"column '{col}' has {int(empty.sum())} empty value(s) "
                    f"({describe(df[col], empty)})"
                )
    return problems


def _apply_value_maps(result: dict[str, pd.DataFrame], value_maps: dict) -> None:
    """Replace the source's coded values with labels, in place.

    A code the map does not list raises: leaving it out would hide those members.
    """
    for role, columns in value_maps.items():
        for column, labels in columns.items():
            values = result[role][column]
            mapped = values.map(labels)
            unknown = values[values.notna() & mapped.isna()].unique()
            if len(unknown):
                raise ValueError(
                    f"Column '{column}' in {role} has codes missing from value_map in the "
                    f"Kaggle config: {sorted(map(str, unknown))[:10]}"
                )
            result[role][column] = mapped


def _member_conditions(members: pd.DataFrame, settings: dict) -> pd.DataFrame:
    """Turn one yes/no column per condition into one row per member and condition they have."""
    present = {str(value) for value in settings["present"]}
    rows = [
        pd.DataFrame(
            {
                "member_id": members.loc[members[column].astype(str).isin(present), "member_id"],
                "condition": label,
            }
        )
        for column, label in settings["columns"].items()
    ]
    return pd.concat(rows, ignore_index=True)


def _ensure_claims_keys(
    result: dict[str, pd.DataFrame], run_date: pd.Timestamp | str | None = None
) -> dict[str, pd.DataFrame]:
    """Ensure claims has member_id / provider_id; derive missing member/provider tables."""
    claims_df = result["claims"]
    if "member_id" not in claims_df.columns:
        claims_df = claims_df.assign(member_id=range(1, len(claims_df) + 1))
        logger.info("No member_id in claims — assigned sequential IDs.")
    made_up_provider = "provider_id" not in claims_df.columns
    if made_up_provider:
        claims_df = claims_df.assign(provider_id=1)
        logger.info("No provider_id in claims — assigned provider_id=1 for all rows.")
    result["claims"] = claims_df

    if "members" not in result:
        logger.info("No members file configured — deriving members from claims data.")
        result["members"] = _derive_members(result["claims"], run_date)
    if "providers" not in result:
        logger.info("No providers file configured — deriving providers from claims data.")
        result["providers"] = _derive_providers(result["claims"])
    _keep_source_ids(result, made_up_provider)
    return result


def _keep_source_ids(result: dict[str, pd.DataFrame], made_up_provider: bool) -> None:
    """Keep the source's own IDs, because loading replaces text IDs with numbers.

    A made-up provider has no source ID, so reports know there is nothing to compare.
    """
    members, providers = result["members"], result["providers"]
    if "member_id" in members and "person_id" not in members:
        result["members"] = members.assign(person_id=members["member_id"])
    if "provider_id" in providers and "source_id" not in providers:
        source_id = None if made_up_provider else providers["provider_id"]
        result["providers"] = providers.assign(source_id=source_id)


def _validate_member_fk(result: dict[str, pd.DataFrame]) -> None:
    """Raise ``ValueError`` if claims references member_id values missing from members."""
    members_df = result["members"]
    if "member_id" not in members_df.columns:
        raise ValueError(
            "Configured 'members' file must include a 'member_id' column matching "
            "'claims.member_id'. Either add this column to the members file or "
            "remove the members file from the Kaggle config to let it be derived "
            "from claims."
        )
    missing_ids = set(result["claims"]["member_id"].dropna()) - set(
        members_df["member_id"].dropna()
    )
    if missing_ids:
        sample_str = ", ".join(map(str, sorted(missing_ids)[:10]))
        raise ValueError(
            "The 'members' table is missing member_id values that are referenced "
            f"in the 'claims' table. Total missing: {len(missing_ids)}. "
            f"Example missing member_id values: {sample_str}"
        )


def _validate_provider_fk(result: dict[str, pd.DataFrame]) -> None:
    """Raise ``ValueError`` if claims references provider_id values missing from providers."""
    providers_df = result["providers"]
    if "provider_id" not in providers_df.columns:
        raise ValueError(
            "Configured 'providers' file must include a 'provider_id' column matching "
            "'claims.provider_id'. Either add this column to the providers file or "
            "remove the providers file from the Kaggle config to let it be derived "
            "from claims."
        )
    missing_ids = set(result["claims"]["provider_id"].dropna()) - set(
        providers_df["provider_id"].dropna()
    )
    if missing_ids:
        sample_str = ", ".join(map(str, sorted(missing_ids)[:10]))
        raise ValueError(
            "The 'providers' table is missing provider_id values that are referenced "
            f"in the 'claims' table. Total missing: {len(missing_ids)}. "
            f"Example missing provider_id values: {sample_str}"
        )


# ────────────────────────────────────────────────────────────────────────────
# Public API
# ────────────────────────────────────────────────────────────────────────────


def load_kaggle_data(
    config_path: str = _DEFAULT_CONFIG,
    active_dataset: str | None = None,
    run_date: pd.Timestamp | str | None = None,
) -> dict[str, pd.DataFrame]:
    """Download (if needed) and map a Kaggle dataset to the pipeline schema.

    Reads ``config_path`` (default: ``config/kaggle.yaml``) to determine which
    dataset to use, where to cache it, and how to rename its columns.

    Parameters
    ----------
    active_dataset:
        Override the ``active_dataset`` key from the YAML.  Useful for
        selecting ``healthcare_admissions`` instead of the default
        ``insurance_charges`` without editing the config file.
    run_date:
        Date the run is for. When members are derived from an ``age`` column,
        their date of birth is worked out back from this date.

    Returns
    -------
    dict[str, pd.DataFrame]
        Keys are ``"members"``, ``"providers"``, and ``"claims"``, plus
        ``"conditions"`` if the config lists condition columns.  If the
        dataset config does not supply separate members or providers files they
        are derived automatically from the claims data.

    Raises
    ------
    ValueError
        If ``active_dataset`` is missing from the config or the config contains
        no ``claims`` file mapping.
    KeyError
        If the named ``active_dataset`` is not defined under ``datasets``.
    FileNotFoundError
        If a configured file is absent after the download step.
    EnvironmentError
        If Kaggle credentials cannot be located.
    """
    owner, dataset, dest_dir, files, col_maps = _parse_dataset_config(config_path, active_dataset)

    if _needs_download(dest_dir, files):
        download_dataset(owner, dataset, dest_dir)
    else:
        logger.info("Using cached Kaggle data from %s", dest_dir)

    options = _dataset_options(config_path, active_dataset)
    _check_pins(dest_dir, files, options.get("pins"))
    result = _load_role_files(dest_dir, files, col_maps, run_date)

    if "claims" not in result:
        raise ValueError(
            "Kaggle config must include at least a 'claims' file mapping. "
            "Check the 'files' section in config/kaggle.yaml."
        )

    _apply_value_maps(result, options.get("value_map", {}))
    result = _ensure_claims_keys(result, run_date)

    if "members" in files:
        _validate_member_fk(result)
    if "conditions" in options:
        result["conditions"] = _member_conditions(result["members"], options["conditions"])
    if "providers" in files:
        _validate_provider_fk(result)

    return result
