"""Incremental update with a fake provider (no network)."""

import pandas as pd
import pytest

from app.data.providers import MarketDataProvider, check_project_layout
from app.data.tradingview import (
    Instrument,
    bars_to_fetch,
    download_instruments,
    merge_incremental,
    update_instruments,
)

ATW = Instrument(symbol="ATW", type="Stock", name="ATTIJARIWAFA BANK")


def bars(dates, closes, volume=True) -> pd.DataFrame:
    frame = pd.DataFrame({"datetime": dates, "open": closes, "high": closes, "low": closes, "close": closes})
    if volume:
        frame["volume"] = 100.0
    return frame


DATES = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2026-11-02", "2026-11-20")]  # 15 sessions
CLOSES = [100.0 + i for i in range(len(DATES))]


class FakeProvider(MarketDataProvider):
    name = "Fake"

    def __init__(self, history: pd.DataFrame | None):
        self.history = history
        self.requests: list[int] = []

    def fetch_daily(self, symbol, *, n_bars):
        self.requests.append(n_bars)
        return None if self.history is None else check_project_layout(self.history.tail(n_bars).reset_index(drop=True))


def test_merge_appends_new_bars_and_replaces_the_last_stored_one():
    stored = bars(DATES[:10], CLOSES[:9] + [999.0])  # last stored bar captured mid-session
    merged = merge_incremental(stored, bars(DATES, CLOSES))
    assert merged.reason == ""
    assert merged.history["datetime"].tolist() == DATES
    assert merged.history["close"].tolist() == CLOSES  # 999 replaced by the final close
    assert merged.added == 5


def test_merge_detects_a_retroactive_adjustment():
    stored = bars(DATES[:10], CLOSES[:10])
    adjusted = bars(DATES, [c * 0.977 for c in CLOSES])  # the BOA case: whole history shifted by 2.3 %
    merged = merge_incremental(stored, adjusted)
    assert merged.history is None and "2.30%" in merged.reason


def test_merge_requires_overlap_and_same_columns():
    stored = bars(DATES[:5], CLOSES[:5])
    assert "overlap" in merge_incremental(stored, bars(DATES[8:], CLOSES[8:])).reason
    assert "columns changed" in merge_incremental(stored, bars(DATES, CLOSES, volume=False)).reason


def test_bars_to_fetch_covers_the_gap_plus_overlap():
    # 2026-11-13 (Fri) -> 2026-11-20 (Fri): 5 new sessions, + 10 overlap + 10 margin
    assert bars_to_fetch("2026-11-13", pd.Timestamp("2026-11-20")) == 25


def test_update_fetches_little_and_appends(tmp_path):
    download_instruments([ATW], tmp_path, provider=FakeProvider(bars(DATES[:10], CLOSES[:10])), pause=0)
    provider = FakeProvider(bars(DATES, CLOSES))
    records = update_instruments([ATW], tmp_path, provider=provider, today=pd.Timestamp("2026-11-20"), pause=0)
    assert provider.requests == [25]  # not the full 10,000 bars
    assert records[0].message == "incremental +5 bars"
    assert records[0].last_date == "2026-11-20" and records[0].rows == 15
    stored = pd.read_csv(tmp_path / "ATW.csv")
    assert stored["close"].tolist() == CLOSES
    manifest = pd.read_csv(tmp_path / "_manifest.csv")
    assert manifest.loc[0, "last_date"] == "2026-11-20"


def test_update_redownloads_everything_after_an_adjustment(tmp_path):
    download_instruments([ATW], tmp_path, provider=FakeProvider(bars(DATES[:10], CLOSES[:10])), pause=0)
    provider = FakeProvider(bars(DATES, [c * 0.977 for c in CLOSES]))
    records = update_instruments([ATW], tmp_path, provider=provider, today=pd.Timestamp("2026-11-20"), pause=0)
    assert len(provider.requests) == 2 and provider.requests[1] == 10_000  # incremental attempt, then full
    assert records[0].message.startswith("full re-download: stored history changed")
    assert pd.read_csv(tmp_path / "ATW.csv")["close"].tolist() == pytest.approx([c * 0.977 for c in CLOSES])


def test_update_keeps_stored_data_when_the_source_is_down(tmp_path):
    download_instruments([ATW], tmp_path, provider=FakeProvider(bars(DATES[:10], CLOSES[:10])), pause=0)
    before = pd.read_csv(tmp_path / "_manifest.csv", dtype=str)
    records = update_instruments([ATW], tmp_path, provider=FakeProvider(None), today=pd.Timestamp("2026-11-20"), pause=0)
    assert records[0].status == "OK" and records[0].last_date == DATES[9]
    assert records[0].retrieved_at == before.loc[0, "retrieved_at"]  # freshness is not faked
    assert "stored history kept" in records[0].message
    assert len(pd.read_csv(tmp_path / "ATW.csv")) == 10


def test_update_downloads_new_symbols_in_full(tmp_path):
    provider = FakeProvider(bars(DATES, CLOSES))
    records = update_instruments([ATW], tmp_path, provider=provider, today=pd.Timestamp("2026-11-20"), pause=0)
    assert provider.requests == [10_000]
    assert records[0].message == "full download (no stored history)" and records[0].rows == 15


def test_provider_layout_is_enforced():
    with pytest.raises(ValueError, match="missing"):
        check_project_layout(pd.DataFrame({"datetime": ["2026-01-02"], "close": [1.0]}))
    with pytest.raises(ValueError, match="sorted"):
        check_project_layout(bars(["2026-01-05", "2026-01-02"], [1.0, 2.0]))
