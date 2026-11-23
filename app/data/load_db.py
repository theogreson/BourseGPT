"""Copy ``data/`` into PostgreSQL so the deployed app does not need the CSV files.

Usage::

    python -m app.data.load_db --data-dir data            # DATABASE_URL from the environment
    python -m app.data.load_db --database-url postgresql://owner:pw@host:5432/boursegpt

The load is a **full refresh in one transaction**: the tables are emptied and
refilled from the catalog (:func:`app.data.catalog.load_catalog`), then
committed. Readers keep seeing the previous data until the commit, and a
failure leaves the previous data untouched. A full refresh (rather than an
upsert) is deliberate: TradingView back-adjusts whole histories retroactively
(see ``docs/data_sources.md``), so old rows cannot be trusted to stay valid.

Values are copied as they are, **without repair**: missing prices stay NULL and
are reported by :mod:`app.data.validation` when the series is read back. The
only file refused is one with duplicate dates, because ``(symbol, date)`` is the
primary key.

Run it with the database *owner* account. The dashboard and API connect with a
separate read-only role (``deploy/postgres/initdb/10-reader-role.sh``).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import pandas as pd

from app.data.catalog import DATA_DIR, load_catalog
from app.data.normalization import load_market_csv

SCHEMA = """
CREATE TABLE IF NOT EXISTS instruments (
    symbol       text PRIMARY KEY,
    type         text NOT NULL CHECK (type IN ('Stock', 'Index')),
    name         text,
    sector       text,
    currency     text,
    source       text,
    retrieved_at text,
    rows         integer NOT NULL,
    first_date   date,
    last_date    date,
    has_volume   boolean NOT NULL,
    loaded_at    timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS prices (
    symbol text NOT NULL REFERENCES instruments (symbol) ON DELETE CASCADE,
    date   date NOT NULL,
    open   double precision,
    high   double precision,
    low    double precision,
    close  double precision,
    volume double precision,
    PRIMARY KEY (symbol, date)
);
"""


def _text(value: object) -> str | None:
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        return None
    text = str(value).strip()
    return text or None


def _number(value: object) -> float | None:
    return None if pd.isna(value) else float(value)


def load_database(dsn: str, data_dir: str | Path = DATA_DIR) -> dict[str, int]:
    """Replace the database contents with ``data_dir``; returns counts for the log."""

    import psycopg

    catalog = load_catalog(data_dir)
    if catalog.empty:
        raise RuntimeError(f"No loadable instrument in {data_dir} (manifests missing or empty).")

    frames: dict[str, pd.DataFrame] = {}
    skipped: list[str] = []
    for row in catalog.itertuples():
        frame = load_market_csv(row.path, symbol=row.symbol, source=str(row.source))
        if frame.index.isna().any() or frame.index.duplicated().any():
            skipped.append(row.symbol)
            print(f"  skipped {row.symbol}: missing or duplicate dates", file=sys.stderr)
            continue
        frames[row.symbol] = frame

    with psycopg.connect(dsn, connect_timeout=10) as connection:
        with connection.cursor() as cursor:
            cursor.execute(SCHEMA)
            cursor.execute("TRUNCATE prices, instruments")
            for row in catalog.itertuples():
                frame = frames.get(row.symbol)
                if frame is None:
                    continue
                cursor.execute(
                    "INSERT INTO instruments (symbol, type, name, sector, currency, source, retrieved_at, rows, "
                    "first_date, last_date, has_volume) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        row.symbol, row.type, _text(row.name), _text(row.sector), _text(row.currency),
                        _text(row.source), _text(row.retrieved_at), len(frame),
                        frame.index.min().date(), frame.index.max().date(), "volume" in frame.columns,
                    ),
                )
                volume = frame["volume"] if "volume" in frame.columns else pd.Series(None, index=frame.index)
                with cursor.copy("COPY prices (symbol, date, open, high, low, close, volume) FROM STDIN") as copy:
                    for date, o, h, l, c, v in zip(
                        frame.index, frame["open"], frame["high"], frame["low"], frame["close"], volume
                    ):
                        copy.write_row((row.symbol, date.date(), _number(o), _number(h), _number(l), _number(c), _number(v)))
        connection.commit()

    return {
        "instruments": len(frames),
        "prices": int(sum(len(frame) for frame in frames.values())),
        "skipped": len(skipped),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", default=str(DATA_DIR), help="folder with info.csv, stock/ and index/")
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL"),
                        help="PostgreSQL URL of the owner account (default: $DATABASE_URL)")
    args = parser.parse_args(argv)
    if not args.database_url:
        parser.error("set DATABASE_URL or pass --database-url")
    counts = load_database(args.database_url, args.data_dir)
    print(f"Loaded {counts['instruments']} instruments, {counts['prices']:,} price rows "
          f"({counts['skipped']} skipped) from {args.data_dir}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
