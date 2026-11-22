"""Market-data provider interface.

A provider turns a symbol into daily bars in the project's CSV layout
(``datetime`` as ``YYYY-MM-DD`` text, ``open, high, low, close`` and ``volume``
only when the source really reports it, sorted, one row per date). Everything
downstream (files, manifest, incremental updates) only talks to this interface,
so a second source can be added without touching the pipeline.

Providers must **not** repair data: no forward-filling, no fabricated volume.
Returning ``None`` means "no data", never "empty but OK".
"""

from __future__ import annotations

from abc import ABC, abstractmethod

import pandas as pd

PROJECT_COLUMNS = ("datetime", "open", "high", "low", "close")


class MarketDataProvider(ABC):
    """Source of daily OHLC(V) history for exchange-listed instruments."""

    #: Human-readable source label written to the manifest, e.g. ``"TradingView CSEMA"``.
    name: str

    @abstractmethod
    def fetch_daily(self, symbol: str, *, n_bars: int) -> pd.DataFrame | None:
        """The most recent ``n_bars`` daily bars of ``symbol`` in the project layout, or ``None``."""


def check_project_layout(frame: pd.DataFrame) -> pd.DataFrame:
    """Raise if ``frame`` is not in the project layout; return it unchanged otherwise."""

    missing = [column for column in PROJECT_COLUMNS if column not in frame.columns]
    if missing:
        raise ValueError(f"Provider frame is missing columns: {', '.join(missing)}")
    extra = set(frame.columns).difference(PROJECT_COLUMNS).difference({"volume"})
    if extra:
        raise ValueError(f"Provider frame has unexpected columns: {', '.join(sorted(extra))}")
    dates = frame["datetime"]
    if dates.duplicated().any() or not dates.is_monotonic_increasing:
        raise ValueError("Provider frame dates must be unique and sorted.")
    return frame
