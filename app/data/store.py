"""Where the dashboard and the API read market data from.

Two interchangeable stores return the **same** frames, so nothing above this
module knows which one is in use:

* :class:`CsvStore` — the files in ``data/`` (catalog from the manifests, prices
  from one CSV per instrument). Used for local work and by the tests.
* :class:`PostgresStore` — the ``instruments`` / ``prices`` tables filled by
  ``python -m app.data.load_db``. Used by the deployed stack.

:func:`get_store` picks PostgreSQL when the ``DATABASE_URL`` environment
variable is set and the CSV files otherwise.

Every store exposes ``version()``: a string that changes whenever the data
changes (file modification times, or the time of the last database load), so
callers can use it as a cache key.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Protocol

import pandas as pd

from app.data.calendar import reference_calendar
from app.data.catalog import CATALOG_COLUMNS, DATA_DIR, TYPE_DIRS, load_catalog
from app.data.normalization import load_market_csv

CALENDAR_SYMBOL = "MASI"  # see app.data.calendar: the MASI session dates are the BVC calendar
PRICE_COLUMNS = ["symbol", "open", "high", "low", "close", "volume", "source"]


class UnknownSymbolError(KeyError):
    """The symbol is not in the store's catalog."""


class MarketStore(Protocol):
    name: str

    def catalog(self) -> pd.DataFrame: ...

    def load(self, symbol: str) -> pd.DataFrame: ...

    def calendar(self) -> pd.DatetimeIndex | None: ...

    def version(self) -> str: ...


class CsvStore:
    """Read ``data/`` directly (manifests + one CSV per instrument)."""

    name = "csv"

    def __init__(self, data_dir: str | Path = DATA_DIR) -> None:
        self.data_dir = Path(data_dir)

    def catalog(self) -> pd.DataFrame:
        return load_catalog(self.data_dir)

    def load(self, symbol: str) -> pd.DataFrame:
        rows = self.catalog()
        match = rows[rows["symbol"] == symbol]
        if match.empty:
            raise UnknownSymbolError(symbol)
        row = match.iloc[0]
        return load_market_csv(row["path"], symbol=symbol, source=str(row["source"]))

    def calendar(self) -> pd.DatetimeIndex | None:
        return reference_calendar(self.data_dir / TYPE_DIRS["Index"] / f"{CALENDAR_SYMBOL}.csv")

    def version(self) -> str:
        files = [self.data_dir / "info.csv"]
        for folder in TYPE_DIRS.values():
            files.extend(sorted((self.data_dir / folder).glob("*.csv")))
        stamps = []
        for path in files:
            try:
                stamps.append(f"{path.name}:{path.stat().st_mtime_ns}")
            except OSError:
                continue
        return "csv:" + hashlib.sha1("|".join(stamps).encode()).hexdigest()


class PostgresStore:
    """Read the tables written by :mod:`app.data.load_db` (read-only use)."""

    name = "postgres"

    def __init__(self, dsn: str, *, connect_timeout: int = 5) -> None:
        self.dsn = dsn
        self.connect_timeout = connect_timeout

    def _query(self, sql: str, params: tuple = ()) -> list[tuple]:
        import psycopg  # imported here so the CSV path does not need the driver

        with psycopg.connect(self.dsn, connect_timeout=self.connect_timeout) as connection:
            with connection.cursor() as cursor:
                cursor.execute(sql, params)
                return cursor.fetchall()

    def catalog(self) -> pd.DataFrame:
        rows = self._query(
            "SELECT symbol, type, name, sector, currency, rows, first_date, last_date, has_volume, "
            "retrieved_at, source FROM instruments"
        )
        columns = ["symbol", "type", "name", "sector", "currency", "rows", "first_date", "last_date",
                   "has_volume", "retrieved_at", "source"]
        catalog = pd.DataFrame(rows, columns=columns)
        if catalog.empty:
            return pd.DataFrame(columns=CATALOG_COLUMNS)
        catalog["path"] = None
        for column in ("first_date", "last_date"):
            catalog[column] = catalog[column].map(lambda d: d.isoformat() if d is not None else None)
        last = pd.to_datetime(catalog["last_date"], errors="coerce")
        catalog["days_behind"] = (last.max() - last).dt.days
        return catalog[CATALOG_COLUMNS].sort_values(["type", "symbol"], ignore_index=True)

    def load(self, symbol: str) -> pd.DataFrame:
        meta = self._query("SELECT source, has_volume FROM instruments WHERE symbol = %s", (symbol,))
        if not meta:
            raise UnknownSymbolError(symbol)
        source, has_volume = meta[0]
        rows = self._query(
            "SELECT date, open, high, low, close, volume FROM prices WHERE symbol = %s ORDER BY date", (symbol,)
        )
        data = pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "volume"])
        data["date"] = pd.to_datetime(data["date"])
        for column in ("open", "high", "low", "close", "volume"):
            data[column] = pd.to_numeric(data[column], errors="coerce").astype(float)
        data["symbol"] = symbol
        data["source"] = source
        data = data.set_index("date")
        # Same layout as load_market_csv: no volume column when the source file had none.
        columns = PRICE_COLUMNS if has_volume else [c for c in PRICE_COLUMNS if c != "volume"]
        return data[columns].copy()

    def calendar(self) -> pd.DatetimeIndex | None:
        rows = self._query("SELECT date FROM prices WHERE symbol = %s ORDER BY date", (CALENDAR_SYMBOL,))
        if not rows:
            return None
        return pd.DatetimeIndex(pd.to_datetime([row[0] for row in rows]))

    def version(self) -> str:
        loaded_at, count = self._query("SELECT max(loaded_at), count(*) FROM instruments")[0]
        return f"postgres:{loaded_at}:{count}"


def get_store() -> MarketStore:
    """PostgreSQL when ``DATABASE_URL`` is set, the CSV files in ``data/`` otherwise."""

    dsn = os.environ.get("DATABASE_URL", "").strip()
    return PostgresStore(dsn) if dsn else CsvStore()


__all__ = ["CsvStore", "MarketStore", "PostgresStore", "UnknownSymbolError", "get_store"]
