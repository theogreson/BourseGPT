from __future__ import annotations

from pathlib import Path

import pandas as pd


_COLUMN_ALIASES = {
    "datetime": "date",
    "time": "date",
    "open": "open",
    "high": "high",
    "low": "low",
    "close": "close",
    "volume": "volume",
}


def load_market_csv(
    path: str | Path,
    *,
    symbol: str | None = None,
    source: str = "unknown",
) -> pd.DataFrame:
    """Load a market CSV into one consistent daily OHLCV schema.

    Both the TradingView (lower-case, ``datetime``) and archive (title-case,
    ``Time``) formats are accepted. Missing volume is represented by NA rather
    than by fabricated zeros.
    """

    csv_path = Path(path)
    if not csv_path.is_file():
        raise FileNotFoundError(f"Market data file does not exist: {csv_path}")

    raw = pd.read_csv(csv_path)
    normalized_names = {
        column: _COLUMN_ALIASES.get(str(column).strip().lower(), str(column).strip().lower())
        for column in raw.columns
    }
    data = raw.rename(columns=normalized_names)
    required = {"date", "open", "high", "low", "close"}
    missing = required.difference(data.columns)
    if missing:
        raise ValueError(
            f"{csv_path.name} is missing required columns: {', '.join(sorted(missing))}"
        )

    columns = ["date", "open", "high", "low", "close"]
    if "volume" in data.columns:
        columns.append("volume")
    data = data[columns].copy()
    data["date"] = pd.to_datetime(data["date"], errors="coerce").dt.normalize()
    for column in columns[1:]:
        data[column] = pd.to_numeric(data[column], errors="coerce")

    data["symbol"] = symbol or csv_path.stem.split("_")[0].upper()
    data["source"] = source
    data = data.set_index("date").sort_index()
    return data[["symbol", "open", "high", "low", "close", "volume", "source"]].copy() if "volume" in data else data[["symbol", "open", "high", "low", "close", "source"]].copy()
