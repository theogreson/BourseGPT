"""Run the validator over every series in one or more data folders.

Usage::

    python -m app.data.quality                 # data/stock and data/index
    python -m app.data.quality data/stock      # one folder

Writes ``_quality.csv`` next to the data (one row per symbol, all
:class:`~app.data.validation.ValidationReport` fields) and prints a summary.
The MASI series is used as the trading calendar when present.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import pandas as pd

from app.data.calendar import PROJECT_ROOT, reference_calendar
from app.data.normalization import load_market_csv
from app.data.validation import ValidationReport, validate_market_data

QUALITY_NAME = "_quality.csv"
DEFAULT_DIRS = (PROJECT_ROOT / "data" / "stock", PROJECT_ROOT / "data" / "index")

logger = logging.getLogger(__name__)


def assess_directory(directory: Path, calendar: pd.DatetimeIndex | None) -> pd.DataFrame:
    rows: list[dict] = []
    for path in sorted(directory.glob("*.csv")):
        if path.name.startswith("_"):
            continue
        try:
            report: ValidationReport = validate_market_data(load_market_csv(path, source="TradingView"), calendar=calendar)
        except Exception as error:  # keep going; record the failure
            logger.error("%s: %s", path.name, error)
            rows.append({"symbol": path.stem, "file": path.name, "error": str(error)})
            continue
        rows.append({"symbol": path.stem, "file": path.name, **report.to_dict()})
    frame = pd.DataFrame(rows)
    if not frame.empty:
        for column in ("coverage", "zero_return_share"):
            if column in frame.columns:
                frame[column] = frame[column].astype(float).round(4)
        frame.to_csv(directory / QUALITY_NAME, index=False)
    return frame


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("directories", nargs="*", type=Path, default=list(DEFAULT_DIRS))
    parser.add_argument("--calendar", type=Path, help="reference series for the trading calendar (default: data/index/MASI.csv)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    calendar = reference_calendar(args.calendar) if args.calendar else reference_calendar()
    logger.info("calendar: %s", f"reference ({len(calendar)} sessions)" if calendar is not None else "rule-based")
    exit_code = 0
    for directory in args.directories:
        if not directory.is_dir():
            logger.error("not a directory: %s", directory)
            exit_code = 1
            continue
        frame = assess_directory(directory, calendar)
        if frame.empty:
            logger.warning("%s: no series found", directory)
            continue
        invalid = int((~frame.get("is_valid", pd.Series(dtype=bool)).fillna(False).astype(bool)).sum())
        counts = frame.get("liquidity_status", pd.Series(dtype=str)).value_counts().to_dict()
        logger.info("%s: %d series, %d invalid, liquidity %s -> %s", directory, len(frame), invalid, counts, directory / QUALITY_NAME)
        if invalid:
            exit_code = 2
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
