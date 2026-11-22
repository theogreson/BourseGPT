"""Catalog of the instruments actually available in ``data/``.

The catalog joins the reference file (``data/info.csv``: symbol, type, full
name, and for stocks the symbol of their BVC sector index in ``Sector``) with the download manifests (``data/<type>/_manifest.csv``: file, span,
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
    "symbol", "type", "name", "sector", "path", "rows", "first_date", "last_date", "has_volume", "retrieved_at", "source",
]


def load_catalog(data_dir: str | Path = DATA_DIR) -> pd.DataFrame:
    """One row per loadable instrument, sorted by type then symbol."""

    root = Path(data_dir)
    names, sectors = _reference_columns(root / "info.csv")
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
        reference_name = manifest["symbol"].map(names)
        manifest["name"] = reference_name.where(reference_name.notna(), manifest.get("name"))
        manifest["sector"] = manifest["symbol"].map(sectors)
        frames.append(manifest)
    if not frames:
        return pd.DataFrame(columns=CATALOG_COLUMNS)
    catalog = pd.concat(frames, ignore_index=True)
    for column in CATALOG_COLUMNS:
        if column not in catalog.columns:
            catalog[column] = pd.NA
    catalog["name"] = catalog["name"].fillna(catalog["symbol"])
    return catalog[CATALOG_COLUMNS].sort_values(["type", "symbol"], ignore_index=True)


def _reference_columns(path: Path) -> tuple[dict[str, str], dict[str, str]]:
    """``(names, sectors)`` keyed by symbol; sectors only for rows with a non-empty ``Sector``."""

    if not path.is_file():
        return {}, {}
    reference = pd.read_csv(path, dtype=str, keep_default_na=False)
    reference.columns = [str(column).strip().lower() for column in reference.columns]
    if "symbol" not in reference.columns:
        return {}, {}
    symbols = reference["symbol"].str.strip()
    names = dict(zip(symbols, reference["asset"].str.strip())) if "asset" in reference.columns else {}
    sectors: dict[str, str] = {}
    if "sector" in reference.columns:
        sectors = {s: v.strip() for s, v in zip(symbols, reference["sector"]) if v.strip()}
    return names, sectors
