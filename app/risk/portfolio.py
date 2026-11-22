"""Multi-instrument analysis: constant-weight portfolios and correlation matrices.

Conventions
-----------
* **Alignment**: every component is put on one trading calendar with
  :func:`app.risk.metrics.common_calendar_returns`. A session is kept only when
  *every* component traded on it and on the previous session, so no return
  spans a gap. The sessions dropped this way are reported
  (``dropped_sessions``); their moves are *not* in the portfolio series.
* **Weights**: long-only by default, must sum to 1 (tolerance ``1e-6``). No
  silent renormalisation: bad weights raise.
* **Rebalancing**: daily to constant weights, so the portfolio return on a
  session is ``sum_i w_i * r_i``. This is the textbook convention for 1-day
  VaR; a buy-and-hold portfolio would drift away from the weights.
* **Metrics**: identical to :func:`app.risk.metrics.summarize_risk`
  (historical VaR with the lower order statistic, zero-mean normal VaR,
  ``sqrt(252)`` annualisation). Drawdown is on the compounded wealth index.
* **Liquidity**: any ``ILLIQUID`` / ``INSUFFICIENT`` component makes the
  portfolio ``UNAVAILABLE``; a ``THIN`` one makes it ``CAUTION``. The
  correlation matrix keeps ``LIQUID`` instruments only.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from app.risk.metrics import (
    ANNUALIZATION,
    HISTORICAL_VAR_METHOD,
    LIQUIDITY_CAUTION,
    LIQUIDITY_OK,
    MIN_OBSERVATIONS,
    common_calendar_returns,
    historical_var,
    parametric_var,
)

WEIGHT_TOLERANCE = 1e-6
MIN_CORRELATION_OBSERVATIONS = 60
REBALANCING = "daily, constant weights"


def validate_weights(weights: Mapping[str, float], *, allow_short: bool = False) -> dict[str, float]:
    """Return the weights as floats or raise ``ValueError`` explaining what is wrong."""

    if not weights:
        raise ValueError("At least one weight is required.")
    cleaned = {str(symbol): float(weight) for symbol, weight in weights.items()}
    if not all(np.isfinite(list(cleaned.values()))):
        raise ValueError("Weights must be finite numbers.")
    if not allow_short and any(weight < 0 for weight in cleaned.values()):
        raise ValueError("Negative weights (short positions) are not allowed.")
    total = sum(cleaned.values())
    if abs(total - 1) > WEIGHT_TOLERANCE:
        raise ValueError(f"Weights must sum to 1, got {total:.6f}.")
    return cleaned


def portfolio_returns(returns: pd.DataFrame, weights: Mapping[str, float]) -> pd.Series:
    """Daily-rebalanced portfolio return ``sum_i w_i r_i`` on already aligned returns."""

    cleaned = validate_weights(weights, allow_short=True)
    missing = set(cleaned).difference(returns.columns)
    if missing:
        raise ValueError(f"No returns for: {', '.join(sorted(missing))}.")
    vector = pd.Series(cleaned)
    return (returns[vector.index] * vector).sum(axis=1).rename("portfolio")


@dataclass(frozen=True)
class PortfolioSummary:
    status: str  # OK | CAUTION | UNAVAILABLE
    reasons: tuple[str, ...]
    weights: tuple[tuple[str, float], ...]
    liquidity: tuple[tuple[str, str | None], ...]
    observations: int
    window_start: str
    window_end: str
    calendar_sessions: int  # sessions in the window, minus the first one (no return for it)
    dropped_sessions: int  # sessions without a return for every component
    limiting_symbol: str | None  # component whose history starts last
    rebalancing: str
    annualization: int
    historical_var_method: str
    parametric_var_method: str
    annualized_volatility: float | None
    historical_var_95: float | None
    historical_var_99: float | None
    parametric_var_95: float | None
    parametric_var_99: float | None
    maximum_drawdown: float | None
    cumulative_return: float | None
    returns: pd.Series = field(repr=False, compare=False)


def summarize_portfolio(
    closes: Mapping[str, pd.Series],
    weights: Mapping[str, float],
    calendar: pd.DatetimeIndex,
    *,
    liquidity: Mapping[str, str | None] | None = None,
    allow_short: bool = False,
    start: str | pd.Timestamp | None = None,
    end: str | pd.Timestamp | None = None,
    min_observations: int = MIN_OBSERVATIONS,
    annualization: int = ANNUALIZATION,
) -> PortfolioSummary:
    """Risk summary of a constant-weight portfolio; conventions in the module docstring."""

    cleaned = validate_weights(weights, allow_short=allow_short)
    missing = set(cleaned).difference(closes)
    if missing:
        raise ValueError(f"No close series for: {', '.join(sorted(missing))}.")
    sessions = _sessions(calendar, start, end)
    aligned = common_calendar_returns({symbol: closes[symbol] for symbol in cleaned}, sessions)
    series = portfolio_returns(aligned, cleaned) if len(aligned) else pd.Series(dtype=float, name="portfolio")
    observations = len(series)
    window_sessions = _window_sessions(sessions, closes, cleaned)
    calendar_sessions = max(len(window_sessions) - 1, 0)

    statuses = {symbol: (liquidity or {}).get(symbol) for symbol in cleaned}
    status, reasons = "OK", []
    if observations < min_observations:
        status = "UNAVAILABLE"
        reasons.append(f"{observations} common return observations; at least {min_observations} required.")
    blocking = sorted(s for s, v in statuses.items() if v is not None and v not in LIQUIDITY_OK | LIQUIDITY_CAUTION)
    thin = sorted(s for s, v in statuses.items() if v in LIQUIDITY_CAUTION)
    unknown = sorted(s for s, v in statuses.items() if v is None)
    if blocking:
        status = "UNAVAILABLE"
        reasons.append(f"Illiquid or insufficient components: {', '.join(blocking)}.")
    if thin:
        status = "CAUTION" if status == "OK" else status
        reasons.append(f"Thinly traded components: {', '.join(thin)}.")
    if unknown:
        reasons.append(f"Liquidity not assessed for: {', '.join(unknown)}.")

    common = dict(
        status=status,
        reasons=tuple(reasons),
        weights=tuple(cleaned.items()),
        liquidity=tuple(statuses.items()),
        observations=observations,
        window_start=series.index.min().strftime("%Y-%m-%d") if observations else "",
        window_end=series.index.max().strftime("%Y-%m-%d") if observations else "",
        calendar_sessions=calendar_sessions,
        dropped_sessions=max(calendar_sessions - observations, 0),
        limiting_symbol=_limiting_symbol(closes, cleaned),
        rebalancing=REBALANCING,
        annualization=annualization,
        historical_var_method=f"empirical quantile, numpy method='{HISTORICAL_VAR_METHOD}'",
        parametric_var_method="normal, zero mean, sample std (ddof=1)",
        returns=series,
    )
    if status == "UNAVAILABLE":
        return PortfolioSummary(
            **common,
            annualized_volatility=None,
            historical_var_95=None,
            historical_var_99=None,
            parametric_var_95=None,
            parametric_var_99=None,
            maximum_drawdown=None,
            cumulative_return=None,
        )
    wealth = (1 + series).cumprod()
    peak = np.maximum(wealth.cummax(), 1.0)  # the portfolio starts at 1 before the first return
    return PortfolioSummary(
        **common,
        annualized_volatility=float(series.std(ddof=1) * np.sqrt(annualization)),
        historical_var_95=historical_var(series, 0.95),
        historical_var_99=historical_var(series, 0.99),
        parametric_var_95=parametric_var(series, 0.95),
        parametric_var_99=parametric_var(series, 0.99),
        maximum_drawdown=float(min((wealth / peak - 1).min(), 0.0)),
        cumulative_return=float(wealth.iloc[-1] - 1),
    )


@dataclass(frozen=True)
class CorrelationResult:
    matrix: pd.DataFrame
    window_start: str
    window_end: str
    observations: int
    included: tuple[str, ...]
    excluded: tuple[tuple[str, str], ...]  # (symbol, reason)
    limiting_symbol: str | None


def correlation_matrix(
    closes: Mapping[str, pd.Series],
    calendar: pd.DatetimeIndex,
    *,
    liquidity: Mapping[str, str | None],
    start: str | pd.Timestamp | None = None,
    end: str | pd.Timestamp | None = None,
    min_observations: int = MIN_CORRELATION_OBSERVATIONS,
) -> CorrelationResult:
    """Pearson correlation of daily returns of ``LIQUID`` instruments on one common period.

    All pairs use the **same** sessions (those where every included instrument
    has a return), so the matrix is consistent and its ``observations`` is a
    single number.
    """

    excluded: list[tuple[str, str]] = []
    included: list[str] = []
    for symbol in closes:
        status = liquidity.get(symbol)
        if status in LIQUIDITY_OK:
            included.append(symbol)
        else:
            excluded.append((symbol, f"liquidity {status or 'not assessed'}"))
    if len(included) < 2:
        raise ValueError("At least two LIQUID instruments are required for a correlation matrix.")
    sessions = _sessions(calendar, start, end)
    aligned = common_calendar_returns({symbol: closes[symbol] for symbol in included}, sessions)
    limiting = _limiting_symbol(closes, included)
    if len(aligned) < min_observations:
        raise ValueError(
            f"Only {len(aligned)} common sessions (minimum {min_observations})"
            + (f"; {limiting} has the shortest history." if limiting else ".")
        )
    return CorrelationResult(
        matrix=aligned.corr(),
        window_start=aligned.index.min().strftime("%Y-%m-%d"),
        window_end=aligned.index.max().strftime("%Y-%m-%d"),
        observations=len(aligned),
        included=tuple(included),
        excluded=tuple(excluded),
        limiting_symbol=limiting,
    )


def _sessions(calendar: pd.DatetimeIndex, start, end) -> pd.DatetimeIndex:
    sessions = pd.DatetimeIndex(calendar).normalize().unique().sort_values()
    if start is not None:
        sessions = sessions[sessions >= pd.Timestamp(start)]
    if end is not None:
        sessions = sessions[sessions <= pd.Timestamp(end)]
    return sessions


def _window_sessions(sessions: pd.DatetimeIndex, closes: Mapping[str, pd.Series], symbols) -> pd.DatetimeIndex:
    """Calendar sessions inside the period where every component already/still exists."""

    first = max(pd.Timestamp(closes[s].index.min()) for s in symbols)
    last = min(pd.Timestamp(closes[s].index.max()) for s in symbols)
    return sessions[(sessions >= first) & (sessions <= last)]


def _limiting_symbol(closes: Mapping[str, pd.Series], symbols) -> str | None:
    symbols = list(symbols)
    if len(symbols) < 2:
        return None
    return max(symbols, key=lambda s: pd.Timestamp(closes[s].index.min()))
