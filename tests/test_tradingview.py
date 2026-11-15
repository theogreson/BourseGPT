import pandas as pd

from app.data.normalization import load_market_csv
from app.data.tradingview import DownloadRecord, normalize_history, read_instruments, write_manifest


def test_read_instruments_filters_by_type(tmp_path):
    reference = tmp_path / "info.csv"
    reference.write_text(
        "Symbol,Type,Asset\nATW,Stock,ATTIJARIWAFA BANK\nMASI,Index,MASI\nP&G,Index,MASI PETROLE ET GAZ\n",
        encoding="utf-8",
    )
    indices = read_instruments(reference, types={"Index"})
    assert [i.symbol for i in indices] == ["MASI", "P&G"]
    assert indices[1].name == "MASI PETROLE ET GAZ"
    assert len(read_instruments(reference)) == 3


def test_normalize_history_drops_time_duplicates_and_zero_volume():
    index = pd.to_datetime(["2024-01-03 09:00", "2024-01-02 09:00", "2024-01-03 09:00"])
    raw = pd.DataFrame(
        {
            "symbol": "CSEMA:MASI",
            "open": [2.0, 1.0, 3.0],
            "high": [2.5, 1.5, 3.5],
            "low": [1.5, 0.5, 2.5],
            "close": [2.2, 1.2, 3.2],
            "volume": [0.0, 0.0, 0.0],
        },
        index=index,
    )
    out = normalize_history(raw)
    assert list(out.columns) == ["datetime", "open", "high", "low", "close"]
    assert out["datetime"].tolist() == ["2024-01-02", "2024-01-03"]
    assert out["close"].tolist() == [1.2, 3.2]


def test_normalize_history_keeps_real_volume_and_roundtrips(tmp_path):
    raw = pd.DataFrame(
        {"open": [1.0], "high": [1.0], "low": [1.0], "close": [1.0], "volume": [500.0]},
        index=pd.to_datetime(["2024-01-02 09:00"]),
    )
    out = normalize_history(raw)
    assert "volume" in out.columns
    path = tmp_path / "ATW.csv"
    out.to_csv(path, index=False)
    loaded = load_market_csv(path, source="TradingView")
    assert loaded.index[0] == pd.Timestamp("2024-01-02")
    assert loaded["volume"].iloc[0] == 500.0


def test_write_manifest_merges_previous_entries(tmp_path):
    path = tmp_path / "_manifest.csv"

    def record(symbol: str, rows: int) -> DownloadRecord:
        return DownloadRecord(
            symbol=symbol, name=symbol, type="Index", file=f"{symbol}.csv", rows=rows,
            first_date="2012-03-26", last_date="2026-11-13", has_volume=False,
            retrieved_at="2026-11-15T00:00:00Z", source="TradingView CSEMA", status="OK",
        )

    write_manifest([record("MASI", 10), record("BANK", 5)], path)
    write_manifest([record("BANK", 7)], path)
    manifest = pd.read_csv(path)
    assert manifest["symbol"].tolist() == ["BANK", "MASI"]
    assert manifest.set_index("symbol").loc["BANK", "rows"] == 7
