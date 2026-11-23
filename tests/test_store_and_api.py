"""CSV store and REST API on a tiny hand-built data directory.

The PostgreSQL round trip at the bottom runs only when ``TEST_DATABASE_URL``
points at a disposable database (it empties the tables), e.g. the compose ``db``
service published on a local port.
"""

import os

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.data.store import CsvStore, PostgresStore, UnknownSymbolError

MANIFEST_HEADER = "symbol,name,type,file,rows,first_date,last_date,has_volume,retrieved_at,source,status,message\n"
SESSIONS = pd.bdate_range("2023-01-02", periods=300)


def _prices(closes: np.ndarray, volume: bool) -> str:
    frame = pd.DataFrame(
        {"datetime": SESSIONS[: len(closes)].strftime("%Y-%m-%d"), "open": closes, "high": closes * 1.01,
         "low": closes * 0.99, "close": closes}
    )
    if volume:
        frame["volume"] = 1000.0
    return frame.to_csv(index=False)


@pytest.fixture()
def data_dir(tmp_path):
    (tmp_path / "stock").mkdir()
    (tmp_path / "index").mkdir()
    (tmp_path / "info.csv").write_text(
        "Symbol,Type,Asset,Sector,Currency\nATW,Stock,ATTIJARIWAFA BANK,BANK,MAD\nNEJ,Stock,AUTO NEJMA,,MAD\n"
        "MASI,Index,MASI,,MAD\n",
        encoding="utf-8",
    )
    rng = np.random.default_rng(0)
    liquid = 100 * np.cumprod(1 + rng.normal(0, 0.01, 300))
    (tmp_path / "stock" / "ATW.csv").write_text(_prices(liquid, volume=True), encoding="utf-8")
    (tmp_path / "index" / "MASI.csv").write_text(_prices(liquid * 100, volume=False), encoding="utf-8")
    # NEJ: one trade every 10 sessions -> coverage 10 % -> ILLIQUID.
    sparse = pd.DataFrame({"datetime": SESSIONS[::10].strftime("%Y-%m-%d"), "open": 50.0, "high": 51.0,
                           "low": 49.0, "close": np.linspace(50, 51, 30), "volume": 10.0})
    (tmp_path / "stock" / "NEJ.csv").write_text(sparse.to_csv(index=False), encoding="utf-8")
    ok = ",2023-01-02,{last},{vol},2026-11-22T00:00:00Z,TradingView CSEMA,OK,\n"
    full, nej_last = SESSIONS[-1].strftime("%Y-%m-%d"), SESSIONS[::10][-1].strftime("%Y-%m-%d")
    (tmp_path / "stock" / "_manifest.csv").write_text(
        MANIFEST_HEADER + "ATW,ATW,Stock,ATW.csv,300" + ok.format(last=full, vol=True)
        + "NEJ,NEJ,Stock,NEJ.csv,30" + ok.format(last=nej_last, vol=True),
        encoding="utf-8",
    )
    (tmp_path / "index" / "_manifest.csv").write_text(
        MANIFEST_HEADER + "MASI,MASI,Index,MASI.csv,300" + ok.format(last=full, vol=False), encoding="utf-8"
    )
    return tmp_path


# --- CSV store ---------------------------------------------------------------------------


def test_csv_store_loads_the_normalized_layout(data_dir):
    store = CsvStore(data_dir)
    atw = store.load("ATW")
    assert list(atw.columns) == ["symbol", "open", "high", "low", "close", "volume", "source"]
    assert len(atw) == 300 and atw["source"].iloc[0] == "TradingView CSEMA"
    assert "volume" not in store.load("MASI").columns  # no fabricated zeros for an index
    assert len(store.calendar()) == 300


def test_csv_store_rejects_unknown_symbols(data_dir):
    with pytest.raises(UnknownSymbolError):
        CsvStore(data_dir).load("XXX")


def test_csv_store_version_changes_when_a_file_changes(data_dir):
    store = CsvStore(data_dir)
    before = store.version()
    path = data_dir / "stock" / "ATW.csv"
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    assert store.version() != before


# --- API ---------------------------------------------------------------------------------


@pytest.fixture()
def client(data_dir):
    return TestClient(create_app(CsvStore(data_dir)))


def test_health_and_instruments(client):
    assert client.get("/health").json() == {"status": "ok", "store": "csv", "instruments": 3}
    instruments = {item["symbol"]: item for item in client.get("/instruments").json()}
    assert set(instruments) == {"ATW", "NEJ", "MASI"}
    assert instruments["ATW"]["name"] == "ATTIJARIWAFA BANK"
    assert instruments["ATW"]["sector"] == "BANK"


def test_prices_window_and_data_status(client):
    body = client.get("/market/prices/atw", params={"start": "2023-01-02", "end": "2023-01-06"}).json()
    assert body["symbol"] == "ATW"
    assert [bar["date"] for bar in body["prices"]] == ["2023-01-02", "2023-01-03", "2023-01-04", "2023-01-05", "2023-01-06"]
    assert body["data_status"]["observations"] == 5
    assert body["data_status"]["source"] == "TradingView CSEMA"
    masi = client.get("/market/prices/MASI", params={"end": "2023-01-03"}).json()
    assert masi["prices"][0]["volume"] is None


def test_unknown_symbol_and_bad_window(client):
    assert client.get("/market/prices/XXX").status_code == 404
    assert client.get("/risk/summary/ATW", params={"start": "2024-01-01", "end": "2023-01-01"}).status_code == 422
    assert client.get("/risk/summary/ATW", params={"start": "not-a-date"}).status_code == 422


def test_risk_summary_ok_on_a_liquid_series(client):
    body = client.get("/risk/summary/ATW").json()
    assert body["data_status"]["liquidity_status"] == "LIQUID"
    assert body["risk"]["status"] == "OK"
    assert body["risk"]["observations"] == 299
    assert 0 < body["risk"]["historical_var_95"] < body["risk"]["historical_var_99"]
    assert "not investment advice" in body["disclaimer"]


def test_risk_summary_refuses_an_illiquid_series(client):
    body = client.get("/risk/summary/NEJ").json()
    assert body["data_status"]["liquidity_status"] == "ILLIQUID"
    assert body["risk"]["status"] == "UNAVAILABLE"
    assert body["risk"]["historical_var_95"] is None and body["risk"]["annualized_volatility"] is None
    assert any("ILLIQUID" in reason for reason in body["risk"]["reasons"])


def test_risk_summary_too_short_window_is_unavailable(client):
    body = client.get("/risk/summary/ATW", params={"end": "2023-03-31"}).json()
    assert body["risk"]["status"] == "UNAVAILABLE"
    assert body["risk"]["historical_var_95"] is None


# --- PostgreSQL round trip (opt-in) ------------------------------------------------------


@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")
def test_postgres_store_matches_csv_store(data_dir):
    from app.data.load_db import load_database

    dsn = os.environ["TEST_DATABASE_URL"]
    counts = load_database(dsn, data_dir)
    assert counts == {"instruments": 3, "prices": 630, "skipped": 0}

    csv_store, pg_store = CsvStore(data_dir), PostgresStore(dsn)
    for symbol in ("ATW", "NEJ", "MASI"):
        pd.testing.assert_frame_equal(pg_store.load(symbol), csv_store.load(symbol), check_freq=False)
    pd.testing.assert_index_equal(pg_store.calendar(), csv_store.calendar(), check_names=False)
    columns = ["symbol", "type", "name", "sector", "currency", "first_date", "last_date", "days_behind", "source"]
    pd.testing.assert_frame_equal(pg_store.catalog()[columns], csv_store.catalog()[columns], check_dtype=False)
    assert TestClient(create_app(pg_store)).get("/risk/summary/NEJ").json()["risk"]["status"] == "UNAVAILABLE"
