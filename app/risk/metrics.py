from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


def daily_returns(close: pd.Series, *, log: bool = False) -> pd.Series:
    prices = pd.to_numeric(close, errors="coerce").dropna()
    if (prices <= 0).any():
        raise ValueError("Close prices must be strictly positive.")
    result = np.log(prices).diff() if log else prices.pct_change()
    return result.dropna()


def historical_var(returns: pd.Series, confidence: float = 0.95) -> float:
    _validate_confidence(confidence)
    values = _clean_returns(returns)
    return float(-np.quantile(values, 1 - confidence))


def parametric_var(returns: pd.Series, confidence: float = 0.95) -> float:
    _validate_confidence(confidence)
    values = _clean_returns(returns)
    z = float(_normal_quantile(confidence))
    return float(-(values.mean() - z * values.std(ddof=1)))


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


@dataclass(frozen=True)
class RiskSummary:
    observations: int
    annualized_volatility: float
    historical_var_95: float
    historical_var_99: float
    parametric_var_95: float
    maximum_drawdown: float


def summarize_risk(close: pd.Series, *, annualization: int = 252) -> RiskSummary:
    if annualization <= 0:
        raise ValueError("annualization must be positive.")
    returns = daily_returns(close)
    if len(returns) < 2:
        raise ValueError("At least three valid prices are required for a risk summary.")
    return RiskSummary(
        observations=len(returns),
        annualized_volatility=float(returns.std(ddof=1) * np.sqrt(annualization)),
        historical_var_95=historical_var(returns, 0.95),
        historical_var_99=historical_var(returns, 0.99),
        parametric_var_95=parametric_var(returns, 0.95),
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


def _normal_quantile(confidence: float) -> float:
    # scipy is intentionally not required for this first MVP.
    return float(np.sqrt(2) * _inverse_erf(2 * confidence - 1))


def _inverse_erf(value: float) -> float:
    # Winitzki approximation; sufficient for a lightweight parametric baseline.
    if not -1 < value < 1:
        raise ValueError("inverse erf input must be between -1 and 1.")
    a = 0.147
    sign = 1 if value >= 0 else -1
    ln = np.log(1 - value * value)
    return sign * np.sqrt(
        np.sqrt((2 / (np.pi * a) + ln / 2) ** 2 - ln / a)
        - (2 / (np.pi * a) + ln / 2)
    )
