"""Data-quality and liquidity checks for normalized daily OHLC(V) series.

Two kinds of findings are reported and kept apart on purpose:

* **Data errors** (duplicate dates, missing values, non-positive prices,
  incoherent OHLC): the series is unfit for any calculation. ``is_valid`` is
  ``False``.
* **Liquidity findings** (coverage of the trading calendar, gaps, share of
  zero returns, zero-volume price moves): the series may be perfectly correct
  yet unsuitable for *daily* risk metrics, because the source only emits a bar
  on days with a trade. These do not affect ``is_valid``; they set
  ``liquidity_status``.

Liquidity thresholds (documented here, tuned on the 2012–2026 BVC universe):

====================  ===========================================================
``LIQUID``            coverage >= 0.85 **and** zero-return share <= 0.25
``ILLIQUID``          coverage <  0.50 **or**  zero-return share >  0.40
``THIN``              everything in between
``INSUFFICIENT``      fewer than 2 distinct dates (nothing can be assessed)
====================  ===========================================================

``coverage`` is the number of observed dates that belong to the trading calendar
divided by the number of expected trading days in the observed span (see
:mod:`app.data.calendar`). Observed dates outside the calendar are reported as
``off_calendar_days`` and excluded from coverage. When no calendar is given, the
rule-based one is used and coverage is slightly underestimated.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import pandas as pd

from app.data.calendar import expected_trading_days

LIQUID_MIN_COVERAGE = 0.85
LIQUID_MAX_ZERO_RETURN_SHARE = 0.25
ILLIQUID_MAX_COVERAGE = 0.50
ILLIQUID_MIN_ZERO_RETURN_SHARE = 0.40
LONG_GAP_DAYS = 7  # calendar days; a normal weekend + one holiday never exceeds this


@dataclass(frozen=True)
class ValidationReport:
    rows: int
    duplicate_dates: int
    missing_values: int
    invalid_prices: int
    inconsistent_ohlc: int
    first_date: str
    last_date: str
    expected_days: int
    missing_days: int
    off_calendar_days: int
    coverage: float
    gaps_over_7d: int
    max_gap_days: int
    zero_return_share: float
    zero_volume_price_moves: int
    liquidity_status: str
    calendar_source: str
    warnings: tuple[str, ...]

    @property
    def is_valid(self) -> bool:
        return not any(
            (self.duplicate_dates, self.missing_values, self.invalid_prices, self.inconsistent_ohlc)
        )

    def to_dict(self) -> dict:
        payload = asdict(self)
        payload["is_valid"] = self.is_valid
        payload["warnings"] = " | ".join(self.warnings)
        return payload


def classify_liquidity(coverage: float, zero_return_share: float, distinct_dates: int) -> str:
    """Apply the thresholds documented in the module docstring."""

    if distinct_dates < 2:
        return "INSUFFICIENT"
    if coverage < ILLIQUID_MAX_COVERAGE or zero_return_share > ILLIQUID_MIN_ZERO_RETURN_SHARE:
        return "ILLIQUID"
    if coverage >= LIQUID_MIN_COVERAGE and zero_return_share <= LIQUID_MAX_ZERO_RETURN_SHARE:
        return "LIQUID"
    return "THIN"


def validate_market_data(
    data: pd.DataFrame,
    *,
    calendar: pd.DatetimeIndex | None = None,
) -> ValidationReport:
    """Validate normalized daily OHLC(V) data without silently repairing it.

    ``calendar`` is the exchange trading calendar used to compute coverage
    (ideally :func:`app.data.calendar.reference_calendar`). Without it the
    rule-based calendar is used.
    """

    required = {"open", "high", "low", "close"}
    missing_columns = required.difference(data.columns)
    if missing_columns:
        raise ValueError(f"Missing normalized columns: {', '.join(sorted(missing_columns))}")

    numeric = data[sorted(required)].apply(pd.to_numeric, errors="coerce")
    duplicate_dates = int(data.index.duplicated().sum())
    missing_values = int(numeric.isna().sum().sum())
    invalid_prices = int((numeric <= 0).sum().sum())
    inconsistent_ohlc = int(
        (
            (numeric["high"] < numeric[["open", "close"]].max(axis=1))
            | (numeric["low"] > numeric[["open", "close"]].min(axis=1))
            | (numeric["high"] < numeric["low"])
        ).sum()
    )

    # --- calendar coverage and gaps -------------------------------------------------
    dates = pd.DatetimeIndex(pd.to_datetime(data.index, errors="coerce").dropna().normalize().unique()).sort_values()
    distinct = len(dates)
    if distinct:
        first, last = dates[0], dates[-1]
        expected = expected_trading_days(first, last, calendar)
        expected_days = int(len(expected))
        missing_days = int(len(expected.difference(dates)))
        off_calendar_days = int(len(dates.difference(expected)))
        coverage = float((distinct - off_calendar_days) / expected_days) if expected_days else 0.0
        first_date, last_date = first.strftime("%Y-%m-%d"), last.strftime("%Y-%m-%d")
    else:
        expected_days = missing_days = off_calendar_days = 0
        coverage = 0.0
        first_date = last_date = ""
    if distinct >= 2:
        gaps = pd.Series(dates[1:] - dates[:-1]).dt.days
        gaps_over_7d = int((gaps > LONG_GAP_DAYS).sum())
        max_gap_days = int(gaps.max())
    else:
        gaps_over_7d = max_gap_days = 0

    # --- activity ------------------------------------------------------------------
    close = pd.to_numeric(data["close"], errors="coerce")
    close = close[~data.index.duplicated(keep="last")].sort_index()
    moves = close.diff().dropna()
    zero_return_share = float((moves == 0).mean()) if len(moves) else 0.0
    zero_volume_price_moves = 0
    if "volume" in data.columns:
        volume = pd.to_numeric(data["volume"], errors="coerce")
        volume = volume[~data.index.duplicated(keep="last")].sort_index()
        zero_volume_price_moves = int(((volume.reindex(moves.index) == 0) & (moves != 0)).sum())

    status = classify_liquidity(coverage, zero_return_share, distinct)

    # --- warnings ------------------------------------------------------------------
    warnings: list[str] = []
    if "volume" not in data.columns:
        warnings.append("Volume is unavailable; volume-based metrics cannot be computed.")
    elif data["volume"].isna().any():
        warnings.append("Some volume observations are missing.")
    if duplicate_dates:
        warnings.append("Duplicate dates must be resolved before computing returns.")
    if status == "ILLIQUID":
        warnings.append(
            f"Illiquid series: {coverage:.0%} of trading days observed, {zero_return_share:.0%} zero returns, "
            f"max gap {max_gap_days} days. Daily risk metrics are not meaningful."
        )
    elif status == "THIN":
        warnings.append(
            f"Thinly traded series: {coverage:.0%} of trading days observed, {zero_return_share:.0%} zero returns. "
            "Interpret daily risk metrics with caution."
        )
    if zero_volume_price_moves:
        warnings.append(f"{zero_volume_price_moves} price changes occurred on zero-volume days.")
    if off_calendar_days:
        warnings.append(f"{off_calendar_days} observations fall outside the trading calendar.")

    return ValidationReport(
        rows=len(data),
        duplicate_dates=duplicate_dates,
        missing_values=missing_values,
        invalid_prices=invalid_prices,
        inconsistent_ohlc=inconsistent_ohlc,
        first_date=first_date,
        last_date=last_date,
        expected_days=expected_days,
        missing_days=missing_days,
        off_calendar_days=off_calendar_days,
        coverage=coverage,
        gaps_over_7d=gaps_over_7d,
        max_gap_days=max_gap_days,
        zero_return_share=zero_return_share,
        zero_volume_price_moves=zero_volume_price_moves,
        liquidity_status=status,
        calendar_source="reference" if calendar is not None else "rule-based",
        warnings=tuple(warnings),
    )
