"""Catalog of the instruments actually available in ``data/``.

The catalog joins the reference file (``data/info.csv``: symbol, type, full
name, for stocks the symbol of their BVC sector index in ``Sector``, and the
quotation ``Currency``) with the download manifests (``data/<type>/_manifest.csv``: file, span,
retrieval time, status). Only instruments whose manifest status is ``OK`` and
whose CSV exists on disk are listed, so the dashboard never offers a symbol it
cannot load.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from app.data.calendar import PROJECT_ROOT

DATA_DIR = PROJECT_ROOT / "data"
REFERENCE_FILE = DATA_DIR / "info.csv"
MANIFEST_NAME = "_manifest.csv"
TYPE_DIRS = {"Stock": "stock", "Index": "index"}

CATALOG_COLUMNS = [
    "symbol", "type", "name", "sector", "currency", "path", "rows", "first_date", "last_date", "days_behind",
    "has_volume", "retrieved_at", "source",
]
DEFAULT_CURRENCY = "MAD"


def load_catalog(data_dir: str | Path = DATA_DIR) -> pd.DataFrame:
    """One row per loadable instrument, sorted by type then symbol."""

    root = Path(data_dir)
    reference = _reference_columns(root / "info.csv")
    frames: list[pd.DataFrame] = []
    for type_name, folder in TYPE_DIRS.items():
        manifest_path = root / folder / MANIFEST_NAME
        if not manifest_path.is_file():
            continue
        manifest = pd.read_csv(manifest_path, dtype={"symbol": str, "file": str})
        manifest = manifest[manifest["status"].astype(str).str.upper() == "OK"].copy()
        manifest["type"] = type_name
        manifest["path"] = [root / folder / str(file) for file in manifest["file"]]
        manifest = manifest[[path.is_file() for path in manifest["path"]]]
        manifest["name"] = manifest["symbol"].map(reference["asset"]).fillna(manifest.get("name"))
        manifest["sector"] = manifest["symbol"].map(reference["sector"])
        manifest["currency"] = manifest["symbol"].map(reference["currency"]).astype(object).fillna(DEFAULT_CURRENCY)
        frames.append(manifest)
    if not frames:
        return pd.DataFrame(columns=CATALOG_COLUMNS)
    catalog = pd.concat(frames, ignore_index=True)
    for column in CATALOG_COLUMNS:
        if column not in catalog.columns:
            catalog[column] = pd.NA
    blank = catalog["name"].isna() | (catalog["name"].astype(str).str.strip() == "")
    catalog.loc[blank, "name"] = catalog.loc[blank, "symbol"]
    # Sessions are not known here: calendar days between this series' last bar and the freshest one in data/.
    last = pd.to_datetime(catalog["last_date"], errors="coerce")
    catalog["days_behind"] = (last.max() - last).dt.days
    return catalog[CATALOG_COLUMNS].sort_values(["type", "symbol"], ignore_index=True)


def _reference_columns(path: Path) -> dict[str, dict[str, str]]:
    """Non-empty ``asset`` / ``sector`` / ``currency`` values of the reference file, keyed by symbol."""

    columns: dict[str, dict[str, str]] = {"asset": {}, "sector": {}, "currency": {}}
    if not path.is_file():
        return columns
    reference = pd.read_csv(path, dtype=str, keep_default_na=False)
    reference.columns = [str(column).strip().lower() for column in reference.columns]
    if "symbol" not in reference.columns:
        return columns
    symbols = reference["symbol"].str.strip()
    for column in columns:
        if column in reference.columns:
            columns[column] = {s: v.strip() for s, v in zip(symbols, reference[column]) if v.strip()}
    return columns
