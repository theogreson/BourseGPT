"""Single-instrument risk metrics on daily close prices.

Conventions (every :class:`RiskSummary` repeats them so results are self-describing):

* **Returns**: simple daily returns ``p_t / p_{t-1} - 1`` between *consecutive
  observations*. On an illiquid series consecutive observations are not
  consecutive trading days, which is why :func:`summarize_risk` refuses to
  produce metrics unless the series is liquid enough (see *Data sufficiency*).
* **Horizon**: 1 observation (one trading day for a liquid series).
* **Historical VaR**: the loss at the *lower* order statistic of the empirical
  return distribution (``numpy.quantile(..., method="lower")``), i.e. no
  interpolation between the two nearest observed returns — the conservative
  textbook choice. Reported as a positive number.
* **Parametric VaR**: normal distribution, **zero mean**, sample standard
  deviation (``ddof=1``): ``VaR = z_c * sigma``. Ignoring the sample mean is
  standard for a 1-day horizon; using it would let a positive drift lower the
  reported risk.
* **Annualised volatility**: ``sigma * sqrt(252)``.
* **Maximum drawdown**: largest peak-to-trough decline of the close price over
  the window, as a negative fraction.

Data sufficiency
----------------
:func:`summarize_risk` returns a summary whose ``status`` is

* ``OK`` — at least ``min_observations`` returns and (if a liquidity status was
  supplied) a ``LIQUID`` series;
* ``CAUTION`` — enough observations but the series is ``THIN``;
* ``UNAVAILABLE`` — too few observations, or the series is ``ILLIQUID`` /
  ``INSUFFICIENT``. All metric fields are ``None`` and ``reasons`` says why.

Invalid *inputs* (non-positive prices, bad confidence level) still raise.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.stats import norm

ANNUALIZATION = 252
MIN_OBSERVATIONS = 250  # about one trading year of daily returns
HISTORICAL_VAR_METHOD = "lower"
RETURN_CONVENTION = "simple"
HORIZON_DAYS = 1
LIQUIDITY_OK = frozenset({"LIQUID"})
LIQUIDITY_CAUTION = frozenset({"THIN"})


def daily_returns(close: pd.Series, *, log: bool = False) -> pd.Series:
    """Simple (default) or log returns between consecutive observations."""

    prices = pd.to_numeric(close, errors="coerce").dropna()
    if (prices <= 0).any():
        raise ValueError("Close prices must be strictly positive.")
    result = np.log(prices).diff() if log else prices.pct_change()
    return result.dropna()


def historical_var(returns: pd.Series, confidence: float = 0.95) -> float:
    """Loss at the lower order statistic of the empirical distribution (positive number)."""

    _validate_confidence(confidence)
    values = _clean_returns(returns)
    return float(-np.quantile(values, 1 - confidence, method=HISTORICAL_VAR_METHOD))


def parametric_var(returns: pd.Series, confidence: float = 0.95) -> float:
    """Normal VaR with zero mean and sample standard deviation (positive number)."""

    _validate_confidence(confidence)
    values = _clean_returns(returns)
    return float(norm.ppf(confidence) * values.std(ddof=1))


def bollinger_bands(close: pd.Series, window: int = 20, num_std: float = 2.0) -> pd.DataFrame:
    if window < 2 or num_std <= 0:
        raise ValueError("window must be >= 2 and num_std must be positive.")
    prices = pd.to_numeric(close, errors="coerce")
    if prices.dropna().le(0).any():
        raise ValueError("Close prices must be strictly positive.")
    middle = prices.rolling(window).mean()
    deviation = prices.rolling(window).std(ddof=1)
    return pd.DataFrame(
        {"middle": middle, "upper": middle + num_std * deviation, "lower": middle - num_std * deviation},
        index=prices.index,
    )


def maximum_drawdown(close: pd.Series) -> float:
    prices = pd.to_numeric(close, errors="coerce").dropna()
    if prices.empty or (prices <= 0).any():
        raise ValueError("Close prices must be non-empty and strictly positive.")
    wealth = prices / prices.iloc[0]
    return float((wealth / wealth.cummax() - 1).min())


def common_calendar_returns(closes: dict[str, pd.Series], calendar: pd.DatetimeIndex) -> pd.DataFrame:
    """Daily simple returns of several series on one trading calendar.

    Each close series is reindexed to ``calendar`` (dates off the calendar are
    dropped, missing sessions become NaN) and the return on session *t* is
    ``close[t] / close[t-1] - 1`` with *t-1* the previous **session**, not the
    previous observation. A return after a gap is therefore NaN instead of a
    multi-day move counted as one day. Only sessions on which every series has
    a return are kept, so correlations compare like with like.
    """

    if not closes:
        raise ValueError("At least one close series is required.")
    sessions = pd.DatetimeIndex(calendar).normalize().unique().sort_values()
    returns = {}
    for name, close in closes.items():
        prices = pd.to_numeric(close, errors="coerce")
        prices = prices[~prices.index.duplicated(keep="last")]
        prices.index = pd.DatetimeIndex(prices.index).normalize()
        on_calendar = prices.reindex(sessions)
        returns[name] = on_calendar / on_calendar.shift(1) - 1
    return pd.DataFrame(returns, index=sessions).dropna()


@dataclass(frozen=True)
class RiskSummary:
    # --- status ---------------------------------------------------------------
    status: str                      # OK | CAUTION | UNAVAILABLE
    reasons: tuple[str, ...]
    liquidity_status: str | None
    # --- window & conventions -------------------------------------------------
    observations: int
    window_start: str
    window_end: str
    return_convention: str
    horizon_days: int
    annualization: int
    historical_var_method: str
    parametric_var_method: str
    # --- metrics (None when UNAVAILABLE) --------------------------------------
    annualized_volatility: float | None
    historical_var_95: float | None
    historical_var_99: float | None
    parametric_var_95: float | None
    parametric_var_99: float | None
    maximum_drawdown: float | None

    @property
    def available(self) -> bool:
        return self.status != "UNAVAILABLE"


def summarize_risk(
    close: pd.Series,
    *,
    liquidity_status: str | None = None,
    min_observations: int = MIN_OBSERVATIONS,
    annualization: int = ANNUALIZATION,
) -> RiskSummary:
    """Risk summary for one close-price series; see the module docstring for conventions.

    ``liquidity_status`` is the value from
    :class:`app.data.validation.ValidationReport` for the *same window*. When it
    is ``None`` liquidity is not checked and the summary says so.
    """

    if annualization <= 0:
        raise ValueError("annualization must be positive.")
    if min_observations < 2:
        raise ValueError("min_observations must be at least 2.")

    returns = daily_returns(close)
    observations = len(returns)
    window_start = returns.index.min().strftime("%Y-%m-%d") if observations else ""
    window_end = returns.index.max().strftime("%Y-%m-%d") if observations else ""

    reasons: list[str] = []
    status = "OK"
    if observations < min_observations:
        status = "UNAVAILABLE"
        reasons.append(f"{observations} return observations; at least {min_observations} required.")
    if liquidity_status is None:
        reasons.append("Liquidity not assessed.")
    elif liquidity_status in LIQUIDITY_OK:
        pass
    elif liquidity_status in LIQUIDITY_CAUTION:
        if status == "OK":
            status = "CAUTION"
        reasons.append("Thinly traded series: consecutive observations are not always consecutive sessions.")
    else:
        status = "UNAVAILABLE"
        reasons.append(f"Series is {liquidity_status}: daily risk metrics are not meaningful.")

    common = dict(
        status=status,
        reasons=tuple(reasons),
        liquidity_status=liquidity_status,
        observations=observations,
        window_start=window_start,
        window_end=window_end,
        return_convention=RETURN_CONVENTION,
        horizon_days=HORIZON_DAYS,
        annualization=annualization,
        historical_var_method=f"empirical quantile, numpy method='{HISTORICAL_VAR_METHOD}'",
        parametric_var_method="normal, zero mean, sample std (ddof=1)",
    )
    if status == "UNAVAILABLE":
        return RiskSummary(
            **common,
            annualized_volatility=None,
            historical_var_95=None,
            historical_var_99=None,
            parametric_var_95=None,
            parametric_var_99=None,
            maximum_drawdown=None,
        )
    return RiskSummary(
        **common,
        annualized_volatility=float(returns.std(ddof=1) * np.sqrt(annualization)),
        historical_var_95=historical_var(returns, 0.95),
        historical_var_99=historical_var(returns, 0.99),
        parametric_var_95=parametric_var(returns, 0.95),
        parametric_var_99=parametric_var(returns, 0.99),
        maximum_drawdown=maximum_drawdown(close),
    )


def _clean_returns(returns: pd.Series) -> np.ndarray:
    values = pd.to_numeric(returns, errors="coerce").dropna().to_numpy(dtype=float)
    if len(values) < 2:
        raise ValueError("At least two valid return observations are required.")
    return values


def _validate_confidence(confidence: float) -> None:
    if not 0 < confidence < 1:
        raise ValueError("confidence must be strictly between 0 and 1.")
