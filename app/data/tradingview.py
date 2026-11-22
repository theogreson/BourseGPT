"""Download daily history from TradingView for Casablanca Stock Exchange instruments.

TradingView lists the Bourse de Casablanca under the exchange code ``CSEMA``. The
tickers used there match the ``Symbol`` column of the instrument reference file
(``info.csv``), so that file drives what gets downloaded.

Usage (from the project root)::

    python -m app.data.tradingview --type Index
    python -m app.data.tradingview --type Stock --out data/stock
    python -m app.data.tradingview --symbols MASI BANK "P&G"
    python -m app.data.tradingview --type Stock --out data/stock --update   # incremental

``--update`` fetches only the bars after each manifest ``last_date`` (plus a
short overlap). If the overlap no longer matches what is stored, TradingView
re-adjusted the history and the series is downloaded again in full; see
:func:`merge_incremental`. Limits and terms of the source: ``docs/data_sources.md``.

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

import numpy as np
import pandas as pd

from app.data.providers import MarketDataProvider, check_project_layout

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REFERENCE = PROJECT_ROOT / "data" / "info.csv"
DEFAULT_OUTPUT = PROJECT_ROOT / "data" / "index"
EXCHANGE = "CSEMA"
SOURCE = "TradingView"
MAX_BARS = 10_000
MANIFEST_NAME = "_manifest.csv"
UPDATE_OVERLAP = 10  # stored bars re-fetched to detect retroactive adjustments
UPDATE_MARGIN = 10  # extra bars requested on top of the sessions since the last date
ADJUSTMENT_TOLERANCE = 1e-6  # relative change on the overlap that triggers a full re-download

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


class TradingViewProvider(MarketDataProvider):
    """:class:`MarketDataProvider` backed by the unofficial ``tvdatafeed`` client (see docs/data_sources.md)."""

    def __init__(
        self,
        exchange: str = EXCHANGE,
        *,
        username: str | None = None,
        password: str | None = None,
        retries: int = 2,
        pause: float = 2.0,
    ) -> None:
        self.exchange = exchange
        self.name = f"{SOURCE} {exchange}"
        self._credentials = (username, password)
        self._retries = retries
        self._pause = pause
        self._client: object | None = None

    def _tv(self) -> object:
        if self._client is None:
            try:
                from tvDatafeed import TvDatafeed
            except ImportError as error:  # pragma: no cover - depends on the environment
                raise SystemExit('tvdatafeed is not installed. Run: python -m pip install -e ".[ingest]"') from error
            username, password = self._credentials
            self._client = TvDatafeed(username, password) if username else TvDatafeed()
        return self._client

    def fetch_daily(self, symbol: str, *, n_bars: int) -> pd.DataFrame | None:
        raw = download_symbol(
            self._tv(), symbol, exchange=self.exchange, n_bars=min(n_bars, MAX_BARS),
            retries=self._retries, pause=self._pause,
        )
        return None if raw is None else check_project_layout(normalize_history(raw))


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _record(instrument: Instrument, history: pd.DataFrame, source: str, retrieved_at: str, message: str = "") -> DownloadRecord:
    return DownloadRecord(
        symbol=instrument.symbol, name=instrument.name, type=instrument.type, file=f"{instrument.symbol}.csv",
        rows=len(history), first_date=history["datetime"].iloc[0], last_date=history["datetime"].iloc[-1],
        has_volume="volume" in history.columns, retrieved_at=retrieved_at, source=source, status="OK", message=message,
    )


def _failed(instrument: Instrument, source: str, retrieved_at: str, message: str) -> DownloadRecord:
    return DownloadRecord(
        symbol=instrument.symbol, name=instrument.name, type=instrument.type, file="", rows=0, first_date="",
        last_date="", has_volume=False, retrieved_at=retrieved_at, source=source, status="FAILED", message=message,
    )


def _download_full(provider: MarketDataProvider, instrument: Instrument, output_dir: Path, n_bars: int, message: str = "") -> DownloadRecord:
    retrieved_at = _now()
    history = provider.fetch_daily(instrument.symbol, n_bars=n_bars)
    if history is None:
        logger.error("%s: no data returned", instrument.symbol)
        return _failed(instrument, provider.name, retrieved_at, "no data returned")
    history.to_csv(output_dir / f"{instrument.symbol}.csv", index=False)
    return _record(instrument, history, provider.name, retrieved_at, message)


def download_instruments(
    instruments: list[Instrument],
    output_dir: Path,
    *,
    provider: MarketDataProvider | None = None,
    exchange: str = EXCHANGE,
    n_bars: int = MAX_BARS,
    pause: float = 1.0,
    username: str | None = None,
    password: str | None = None,
) -> list[DownloadRecord]:
    """Download the full history of every instrument into ``output_dir`` and write a manifest."""

    provider = provider or TradingViewProvider(exchange, username=username, password=password)
    output_dir.mkdir(parents=True, exist_ok=True)
    records: list[DownloadRecord] = []
    for position, instrument in enumerate(instruments, start=1):
        logger.info("[%d/%d] %s (%s)", position, len(instruments), instrument.symbol, instrument.name)
        records.append(_download_full(provider, instrument, output_dir, n_bars))
        time.sleep(pause)
    write_manifest(records, output_dir / MANIFEST_NAME)
    return records


# --- incremental update ------------------------------------------------------------------


@dataclass(frozen=True)
class MergeResult:
    history: pd.DataFrame | None  # None -> a full re-download is required, see ``reason``
    added: int
    reason: str


def bars_to_fetch(last_date: str, today: pd.Timestamp, overlap: int = UPDATE_OVERLAP) -> int:
    """Bars to request so the answer covers every session since ``last_date`` plus ``overlap`` stored bars."""

    sessions_since = len(pd.bdate_range(pd.Timestamp(last_date), pd.Timestamp(today))) - 1
    return max(sessions_since, 0) + overlap + UPDATE_MARGIN


def merge_incremental(existing: pd.DataFrame, fetched: pd.DataFrame, *, tolerance: float = ADJUSTMENT_TOLERANCE) -> MergeResult:
    """Append ``fetched`` bars to ``existing`` after checking that the overlap did not change.

    * Bars stored **before** the last stored date must match the fetched ones
      (relative tolerance ``tolerance`` on open/high/low/close). A mismatch means
      TradingView re-adjusted the history (corporate action), so the whole series
      must be downloaded again: appending would splice two price bases together.
    * The **last** stored bar is replaced by the fetched one when present: it may
      have been captured during the session and be incomplete.
    * A change in columns (volume appearing or disappearing) also forces a full download.
    """

    if list(existing.columns) != list(fetched.columns):
        return MergeResult(None, 0, f"columns changed ({', '.join(existing.columns)} -> {', '.join(fetched.columns)})")
    last = existing["datetime"].iloc[-1]
    prices = ["open", "high", "low", "close"]
    common = existing[existing["datetime"] < last].merge(fetched, on="datetime", suffixes=("_old", "_new"))
    if common.empty:
        return MergeResult(None, 0, "fetched bars do not overlap the stored history")
    old = common[[f"{c}_old" for c in prices]].to_numpy(dtype=float)
    new = common[[f"{c}_new" for c in prices]].to_numpy(dtype=float)
    change = float(np.max(np.abs(new - old) / np.abs(old)))
    if change > tolerance:
        return MergeResult(None, 0, f"stored history changed by up to {change:.2%} (retroactive adjustment)")
    newer = fetched[fetched["datetime"] >= last]
    kept = existing[existing["datetime"] < last] if last in set(newer["datetime"]) else existing
    history = pd.concat([kept, newer[newer["datetime"] > kept["datetime"].iloc[-1]]], ignore_index=True)
    return MergeResult(history, len(history) - len(existing), "")


def update_instruments(
    instruments: list[Instrument],
    output_dir: Path,
    *,
    provider: MarketDataProvider | None = None,
    today: pd.Timestamp | None = None,
    pause: float = 1.0,
    n_bars: int = MAX_BARS,
) -> list[DownloadRecord]:
    """Fetch only the bars after each manifest ``last_date``; fall back to a full download when needed."""

    provider = provider or TradingViewProvider()
    today = pd.Timestamp(today or datetime.now(timezone.utc).date())
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / MANIFEST_NAME
    previous: dict[str, dict] = {}
    if manifest_path.is_file():
        frame = pd.read_csv(manifest_path, dtype=str, keep_default_na=False)
        previous = {row["symbol"]: row for row in frame.to_dict("records")}

    records: list[DownloadRecord] = []
    for position, instrument in enumerate(instruments, start=1):
        path = output_dir / f"{instrument.symbol}.csv"
        prior = previous.get(instrument.symbol)
        if not path.is_file() or prior is None or prior.get("status") != "OK":
            logger.info("[%d/%d] %s: no usable stored history, full download", position, len(instruments), instrument.symbol)
            records.append(_download_full(provider, instrument, output_dir, n_bars, "full download (no stored history)"))
            time.sleep(pause)
            continue
        existing = pd.read_csv(path, dtype={"datetime": str})
        retrieved_at = _now()
        fetched = provider.fetch_daily(instrument.symbol, n_bars=bars_to_fetch(existing["datetime"].iloc[-1], today))
        if fetched is None:
            logger.warning("%s: update returned no data; stored history kept", instrument.symbol)
            records.append(_kept(prior, f"update failed {retrieved_at}: no data; stored history kept"))
            time.sleep(pause)
            continue
        merged = merge_incremental(existing, fetched)
        if merged.history is None:
            logger.warning("%s: %s -> full re-download", instrument.symbol, merged.reason)
            records.append(_download_full(provider, instrument, output_dir, n_bars, f"full re-download: {merged.reason}"))
        else:
            merged.history.to_csv(path, index=False)
            logger.info("[%d/%d] %s: +%d bars", position, len(instruments), instrument.symbol, merged.added)
            records.append(_record(instrument, merged.history, provider.name, retrieved_at, f"incremental +{merged.added} bars"))
        time.sleep(pause)
    write_manifest(records, manifest_path)
    return records


def _kept(prior: dict, message: str) -> DownloadRecord:
    """The previous manifest row, unchanged except for the message (``retrieved_at`` stays the old one)."""

    return DownloadRecord(
        symbol=prior["symbol"], name=prior["name"], type=prior["type"], file=prior["file"], rows=int(prior["rows"]),
        first_date=prior["first_date"], last_date=prior["last_date"], has_volume=prior["has_volume"] == "True",
        retrieved_at=prior["retrieved_at"], source=prior["source"], status=prior["status"], message=message,
    )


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
    parser.add_argument("--update", action="store_true", help="only fetch bars after each manifest last_date (incremental)")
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
    provider = TradingViewProvider(args.exchange, username=args.username, password=args.password)
    if args.update:
        records = update_instruments(instruments, args.out, provider=provider, pause=args.pause, n_bars=args.n_bars)
    else:
        records = download_instruments(instruments, args.out, provider=provider, n_bars=args.n_bars, pause=args.pause)
    ok = [r for r in records if r.status == "OK"]
    failed = [r for r in records if r.status != "OK"]
    logger.info("Done: %d downloaded, %d failed -> %s", len(ok), len(failed), args.out)
    for record in failed:
        logger.warning("FAILED %s: %s", record.symbol, record.message)
    return 0 if not failed else 2


if __name__ == "__main__":
    sys.exit(main())
