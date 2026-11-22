import pandas as pd
import pytest

from app.data.catalog import load_catalog
from app.risk.metrics import common_calendar_returns

MANIFEST_HEADER = "symbol,name,type,file,rows,first_date,last_date,has_volume,retrieved_at,source,status,message\n"


def _write_data_dir(root):
    (root / "stock").mkdir()
    (root / "index").mkdir()
    (root / "info.csv").write_text(
        "Symbol,Type,Asset,Sector\nATW,Stock,ATTIJARIWAFA BANK,BANK\nMASI,Index,MASI,\n", encoding="utf-8"
    )
    (root / "stock" / "_manifest.csv").write_text(
        MANIFEST_HEADER
        + "ATW,manifest name,Stock,ATW.csv,2,2024-01-02,2024-01-03,True,2026-11-15T00:00:00Z,TradingView CSEMA,OK,\n"
        + "NEW,NEW CO,Stock,NEW.csv,2,2024-01-02,2024-01-03,True,2026-11-15T00:00:00Z,TradingView CSEMA,OK,\n"
        + "BAD,BAD CO,Stock,BAD.csv,0,,,False,2026-11-15T00:00:00Z,TradingView CSEMA,FAILED,no data\n"
        + "GONE,GONE CO,Stock,GONE.csv,2,2024-01-02,2024-01-03,True,2026-11-15T00:00:00Z,TradingView CSEMA,OK,\n",
        encoding="utf-8",
    )
    (root / "index" / "_manifest.csv").write_text(
        MANIFEST_HEADER
        + "MASI,MASI,Index,MASI.csv,2,2024-01-02,2024-01-03,False,2026-11-15T00:00:00Z,TradingView CSEMA,OK,\n",
        encoding="utf-8",
    )
    for path in (root / "stock" / "ATW.csv", root / "stock" / "NEW.csv", root / "stock" / "BAD.csv", root / "index" / "MASI.csv"):
        path.write_text("datetime,open,high,low,close\n2024-01-02,1,1,1,1\n", encoding="utf-8")
    # GONE.csv is listed in the manifest but missing on disk.


def test_catalog_lists_only_loadable_instruments(tmp_path):
    _write_data_dir(tmp_path)
    catalog = load_catalog(tmp_path)
    assert list(zip(catalog["type"], catalog["symbol"])) == [("Index", "MASI"), ("Stock", "ATW"), ("Stock", "NEW")]


def test_catalog_prefers_reference_name_and_falls_back_to_manifest(tmp_path):
    _write_data_dir(tmp_path)
    names = load_catalog(tmp_path).set_index("symbol")["name"]
    assert names["ATW"] == "ATTIJARIWAFA BANK"  # from info.csv
    assert names["NEW"] == "NEW CO"  # not in info.csv -> manifest name


def test_catalog_currency_defaults_to_mad_and_days_behind_is_relative(tmp_path):
    _write_data_dir(tmp_path)
    (tmp_path / "info.csv").write_text(
        "Symbol,Type,Asset,Sector,Currency\nATW,Stock,ATTIJARIWAFA BANK,BANK,MAD\nMASI,Index,MASI,,EUR\n", encoding="utf-8"
    )
    manifest = tmp_path / "stock" / "_manifest.csv"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace("NEW,NEW CO,Stock,NEW.csv,2,2024-01-02,2024-01-03",
                                                                     "NEW,,Stock,NEW.csv,2,2023-12-01,2023-12-04"), encoding="utf-8")
    catalog = load_catalog(tmp_path).set_index("symbol")
    assert catalog.loc["MASI", "currency"] == "EUR"
    assert catalog.loc["NEW", "currency"] == "MAD"  # not in info.csv
    assert catalog.loc["NEW", "name"] == "NEW"  # blank name falls back to the symbol
    assert catalog.loc["ATW", "days_behind"] == 0
    assert catalog.loc["NEW", "days_behind"] == 30  # 2023-12-04 -> 2024-01-03


def test_catalog_carries_the_sector_index(tmp_path):
    _write_data_dir(tmp_path)
    sectors = load_catalog(tmp_path).set_index("symbol")["sector"]
    assert sectors["ATW"] == "BANK"
    assert pd.isna(sectors["MASI"]) and pd.isna(sectors["NEW"])


def test_catalog_is_empty_without_manifests(tmp_path):
    assert load_catalog(tmp_path).empty


def test_common_calendar_returns_skip_gaps_instead_of_spanning_them():
    sessions = pd.DatetimeIndex(["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"])
    liquid = pd.Series([100.0, 101.0, 102.0, 103.0, 104.0], index=sessions)
    # Thin series: no trade on 01-03, so the 01-04 price change spans two sessions.
    thin = pd.Series([10.0, 11.0, 12.1, 13.31], index=sessions[[0, 1, 3, 4]])
    # Off-calendar date must be ignored.
    thin.loc[pd.Timestamp("2024-01-06")] = 99.0

    returns = common_calendar_returns({"liquid": liquid, "thin": thin}, sessions)

    # 01-02: both traded on 01-01 and 01-02. 01-03, 01-04: thin has no consecutive pair. 01-05: both.
    assert list(returns.index) == [pd.Timestamp("2024-01-02"), pd.Timestamp("2024-01-05")]
    assert returns.loc["2024-01-02", "thin"] == pytest.approx(0.10)
    assert returns.loc["2024-01-05", "thin"] == pytest.approx(0.10)
    assert returns.loc["2024-01-05", "liquid"] == pytest.approx(104 / 103 - 1)
    assert not returns.isna().any().any()


def test_common_calendar_returns_requires_input():
    with pytest.raises(ValueError):
        common_calendar_returns({}, pd.DatetimeIndex([]))
