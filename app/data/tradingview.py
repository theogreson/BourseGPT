"""Download daily history from TradingView for Casablanca Stock Exchange instruments.

TradingView lists the Bourse de Casablanca under the exchange code ``CSEMA``. The
tickers used there match the ``Symbol`` column of the instrument reference file
(``info.csv``), so that file drives what gets downloaded.

Usage (from the project root)::

    python -m app.data.tradingview --type Index
    python -m app.data.tradingview --type Stock --out data/stock
    python -m app.data.tradingview --symbols MASI BANK "P&G"

Files are written in the same layout as the existing ``*_tradingview_*.csv``
files (``datetime,open,high,low,close[,volume]``) so that
:func:`app.data.normalization.load_market_csv` reads them unchanged. A
``_manifest.csv`` is written next to the data with provenance (retrieval time,
row count, date span) for every symbol.

Requires the optional ``tvdatafeed`` dependency::

    python -m pip install -e ".[ingest]"
"""

from __future__ import annotations

import argparse
import csv
import logging
import sys
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REFERENCE = PROJECT_ROOT / "data" / "info.csv"
DEFAULT_OUTPUT = PROJECT_ROOT / "data" / "index"
EXCHANGE = "CSEMA"
SOURCE = "TradingView"
MAX_BARS = 10_000
MANIFEST_NAME = "_manifest.csv"

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Instrument:
    symbol: str
    type: str
    name: str


@dataclass
class DownloadRecord:
    symbol: str
    name: str
    type: str
    file: str
    rows: int
    first_date: str
    last_date: str
    has_volume: bool
    retrieved_at: str
    source: str
    status: str
    message: str = ""


def read_instruments(reference: Path = DEFAULT_REFERENCE, *, types: set[str] | None = None) -> list[Instrument]:
    """Read ``info.csv`` (``Symbol,Type,Asset``) and optionally filter on ``Type``."""

    if not reference.is_file():
        raise FileNotFoundError(f"Instrument reference file not found: {reference}")
    wanted = {t.lower() for t in types} if types else None
    instruments: list[Instrument] = []
    with reference.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            symbol = (row.get("Symbol") or "").strip()
            kind = (row.get("Type") or "").strip()
            if not symbol:
                continue
            if wanted and kind.lower() not in wanted:
                continue
            instruments.append(Instrument(symbol=symbol, type=kind, name=(row.get("Asset") or "").strip()))
    return instruments


def normalize_history(raw: pd.DataFrame) -> pd.DataFrame:
    """Turn a tvDatafeed frame into the project's daily CSV layout.

    * index becomes a plain ``datetime`` date column (TradingView stamps daily
      bars with the session open time, which is irrelevant for daily data);
    * duplicate dates are dropped (last wins) and rows are sorted;
    * the ``volume`` column is removed entirely when TradingView reports no
      volume at all (indices), so that downstream code sees "unavailable"
      rather than fabricated zeros.
    """

    data = raw.copy()
    data.index = pd.to_datetime(data.index).normalize()
    data.index.name = "datetime"
    data = data[~data.index.duplicated(keep="last")].sort_index()
    columns = ["open", "high", "low", "close"]
    volume = data["volume"] if "volume" in data.columns else None
    if volume is not None and volume.fillna(0).ne(0).any():
        columns.append("volume")
    out = data[columns].reset_index()
    out["datetime"] = out["datetime"].dt.strftime("%Y-%m-%d")
    return out


def download_symbol(tv: object, symbol: str, *, exchange: str = EXCHANGE, n_bars: int = MAX_BARS, retries: int = 2, pause: float = 2.0) -> pd.DataFrame | None:
    """Fetch daily bars for one symbol, retrying on empty responses."""

    from tvDatafeed import Interval  # imported lazily so the module imports without the dependency

    for attempt in range(1, retries + 2):
        try:
            frame = tv.get_hist(symbol=symbol, exchange=exchange, interval=Interval.in_daily, n_bars=n_bars)
        except Exception as error:  # the library raises generic exceptions on socket issues
            logger.warning("%s: attempt %d failed: %s", symbol, attempt, error)
            frame = None
        if frame is not None and not frame.empty:
            return frame
        if attempt <= retries:
            time.sleep(pause * attempt)
    return None


def download_instruments(
    instruments: list[Instrument],
    output_dir: Path,
    *,
    exchange: str = EXCHANGE,
    n_bars: int = MAX_BARS,
    pause: float = 1.0,
    username: str | None = None,
    password: str | None = None,
) -> list[DownloadRecord]:
    """Download every instrument into ``output_dir`` and write a manifest."""

    try:
        from tvDatafeed import TvDatafeed
    except ImportError as error:  # pragma: no cover - depends on the environment
        raise SystemExit(
            "tvdatafeed is not installed. Run: python -m pip install -e \".[ingest]\""
        ) from error

    output_dir.mkdir(parents=True, exist_ok=True)
    tv = TvDatafeed(username, password) if username else TvDatafeed()
    records: list[DownloadRecord] = []
    for position, instrument in enumerate(instruments, start=1):
        logger.info("[%d/%d] %s (%s)", position, len(instruments), instrument.symbol, instrument.name)
        retrieved_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        raw = download_symbol(tv, instrument.symbol, exchange=exchange, n_bars=n_bars)
        file_name = f"{instrument.symbol}.csv"
        if raw is None:
            records.append(
                DownloadRecord(
                    symbol=instrument.symbol, name=instrument.name, type=instrument.type, file="",
                    rows=0, first_date="", last_date="", has_volume=False,
                    retrieved_at=retrieved_at, source=f"{SOURCE} {exchange}", status="FAILED",
                    message="no data returned",
                )
            )
            logger.error("%s: no data returned", instrument.symbol)
            continue
        history = normalize_history(raw)
        history.to_csv(output_dir / file_name, index=False)
        records.append(
            DownloadRecord(
                symbol=instrument.symbol, name=instrument.name, type=instrument.type, file=file_name,
                rows=len(history), first_date=history["datetime"].iloc[0], last_date=history["datetime"].iloc[-1],
                has_volume="volume" in history.columns, retrieved_at=retrieved_at,
                source=f"{SOURCE} {exchange}", status="OK",
            )
        )
        time.sleep(pause)
    write_manifest(records, output_dir / MANIFEST_NAME)
    return records


def write_manifest(records: list[DownloadRecord], path: Path) -> None:
    """Write (or merge into) the manifest so earlier downloads are not lost."""

    new = pd.DataFrame([asdict(record) for record in records])
    if path.is_file():
        previous = pd.read_csv(path, dtype=str, keep_default_na=False)
        previous = previous[~previous["symbol"].isin(new["symbol"])]
        new = pd.concat([previous, new.astype(str)], ignore_index=True)
    new.sort_values("symbol").to_csv(path, index=False)


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--reference", type=Path, default=DEFAULT_REFERENCE, help="instrument reference CSV (Symbol,Type,Asset)")
    parser.add_argument("--type", action="append", dest="types", help="instrument type to download (repeatable), e.g. Index or Stock")
    parser.add_argument("--symbols", nargs="*", help="explicit symbols to download instead of filtering the reference file")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT, help="output directory")
    parser.add_argument("--exchange", default=EXCHANGE)
    parser.add_argument("--n-bars", type=int, default=MAX_BARS)
    parser.add_argument("--pause", type=float, default=1.0, help="seconds to wait between symbols")
    parser.add_argument("--username", help="optional TradingView login (more bars for paid accounts)")
    parser.add_argument("--password")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    types = set(args.types) if args.types else ({"Index"} if not args.symbols else None)
    instruments = read_instruments(args.reference, types=types)
    if args.symbols:
        wanted = {s.upper() for s in args.symbols}
        known = {i.symbol.upper(): i for i in instruments}
        instruments = [known.get(s, Instrument(symbol=s, type="", name="")) for s in sorted(wanted)]
    if not instruments:
        logger.error("No instruments selected.")
        return 1
    records = download_instruments(
        instruments, args.out, exchange=args.exchange, n_bars=args.n_bars, pause=args.pause,
        username=args.username, password=args.password,
    )
    ok = [r for r in records if r.status == "OK"]
    failed = [r for r in records if r.status != "OK"]
    logger.info("Done: %d downloaded, %d failed -> %s", len(ok), len(failed), args.out)
    for record in failed:
        logger.warning("FAILED %s: %s", record.symbol, record.message)
    return 0 if not failed else 2


if __name__ == "__main__":
    sys.exit(main())
