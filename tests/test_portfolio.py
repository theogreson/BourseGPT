"""Portfolio and correlation tests with independently computed numbers.

Fixture: 5 sessions d0..d4, weights A = 0.6, B = 0.4.

    A close : 100, 110,  99,  99, 108.9   -> returns d1 +10 %, d2 -10 %, d3 0 %, d4 +10 %
    B close :  50,  51, 52.02,  -, 53.06  -> returns d1 +2 %,  d2 +2 %,  d3 NaN (no trade), d4 NaN (previous missing)

    common sessions : d1, d2 (d3 and d4 dropped: 4 calendar returns, 2 kept)
    portfolio d1    : 0.6 * 0.10 + 0.4 * 0.02 =  0.068
    portfolio d2    : 0.6 * -0.10 + 0.4 * 0.02 = -0.052
    cumulative      : 1.068 * 0.948 - 1 = 0.012464
    max drawdown    : 1.012464 / 1.068 - 1 = -0.052
    volatility      : std([0.068, -0.052], ddof=1) * sqrt(252) = 0.12 / sqrt(2) * sqrt(252)
    historical VaR  : with 2 observations the lower quantile is the minimum -> 0.052
"""

import math

import numpy as np
import pandas as pd
import pytest

from app.risk.portfolio import correlation_matrix, portfolio_returns, summarize_portfolio, validate_weights

SESSIONS = pd.bdate_range("2024-01-01", periods=5)
CLOSES = {
    "A": pd.Series([100, 110, 99, 99, 108.9], index=SESSIONS, dtype=float),
    "B": pd.Series([50, 51, 52.02, 53.06], index=SESSIONS[[0, 1, 2, 4]], dtype=float),
}
WEIGHTS = {"A": 0.6, "B": 0.4}
LIQUID = {"A": "LIQUID", "B": "LIQUID"}


def test_portfolio_matches_hand_computation():
    summary = summarize_portfolio(CLOSES, WEIGHTS, SESSIONS, liquidity=LIQUID, min_observations=2)
    assert summary.status == "OK"
    assert summary.returns.tolist() == pytest.approx([0.068, -0.052])
    assert summary.observations == 2
    assert summary.calendar_sessions == 4
    assert summary.dropped_sessions == 2
    assert summary.cumulative_return == pytest.approx(0.012464)
    assert summary.maximum_drawdown == pytest.approx(-0.052)
    assert summary.annualized_volatility == pytest.approx(0.12 / math.sqrt(2) * math.sqrt(252))
    assert summary.historical_var_95 == pytest.approx(0.052)
    assert summary.window_start == "2024-01-02" and summary.window_end == "2024-01-03"


def test_weights_are_validated_not_renormalised():
    with pytest.raises(ValueError, match="sum to 1"):
        validate_weights({"A": 0.6, "B": 0.6})
    with pytest.raises(ValueError, match="Negative"):
        validate_weights({"A": 1.5, "B": -0.5})
    assert validate_weights({"A": 1.5, "B": -0.5}, allow_short=True) == {"A": 1.5, "B": -0.5}
    with pytest.raises(ValueError, match="finite"):
        validate_weights({"A": float("nan"), "B": 1.0})
    with pytest.raises(ValueError, match="No close series"):
        summarize_portfolio(CLOSES, {"A": 0.5, "C": 0.5}, SESSIONS)


def test_portfolio_returns_is_weighted_sum():
    returns = pd.DataFrame({"A": [0.01, -0.02], "B": [0.03, 0.01]})
    assert portfolio_returns(returns, {"A": 0.25, "B": 0.75}).tolist() == pytest.approx([0.025, 0.0025])


def test_liquidity_rules_follow_the_single_instrument_engine():
    thin = summarize_portfolio(CLOSES, WEIGHTS, SESSIONS, liquidity={"A": "LIQUID", "B": "THIN"}, min_observations=2)
    assert thin.status == "CAUTION" and thin.historical_var_95 is not None
    illiquid = summarize_portfolio(CLOSES, WEIGHTS, SESSIONS, liquidity={"A": "LIQUID", "B": "ILLIQUID"}, min_observations=2)
    assert illiquid.status == "UNAVAILABLE"
    assert illiquid.historical_var_95 is None and illiquid.maximum_drawdown is None
    assert any("B" in reason for reason in illiquid.reasons)
    short = summarize_portfolio(CLOSES, WEIGHTS, SESSIONS, liquidity=LIQUID)  # default 250 observations
    assert short.status == "UNAVAILABLE"


def _random_closes(seed: int, sessions: pd.DatetimeIndex, factor: np.ndarray, loading: float) -> pd.Series:
    rng = np.random.default_rng(seed)
    returns = loading * factor + 0.01 * rng.standard_normal(len(sessions))
    return pd.Series(100 * np.cumprod(1 + returns), index=sessions)


def test_correlation_matrix_keeps_liquid_instruments_on_one_common_period():
    sessions = pd.bdate_range("2024-01-01", periods=120)
    factor = 0.01 * np.random.default_rng(0).standard_normal(len(sessions))
    closes = {
        "X": _random_closes(1, sessions, factor, 1.0),
        "Y": _random_closes(2, sessions, factor, 1.0),
        "Z": _random_closes(3, sessions, factor, 0.0)[20:],  # starts later -> limits the period
        "T": _random_closes(4, sessions, factor, 1.0),
    }
    result = correlation_matrix(closes, sessions, liquidity={"X": "LIQUID", "Y": "LIQUID", "Z": "LIQUID", "T": "THIN"})
    assert result.included == ("X", "Y", "Z")
    assert result.excluded == (("T", "liquidity THIN"),)
    assert result.limiting_symbol == "Z"
    assert result.observations == 99  # sessions 21..119 have a return for X, Y and Z
    assert result.window_start == sessions[21].strftime("%Y-%m-%d")
    matrix = result.matrix
    assert np.allclose(np.diag(matrix), 1) and np.allclose(matrix, matrix.T)
    assert matrix.loc["X", "Y"] > 0.3 > abs(matrix.loc["X", "Z"])  # common factor vs independent noise

    with pytest.raises(ValueError, match="two LIQUID"):
        correlation_matrix(closes, sessions, liquidity={"X": "LIQUID", "Y": "THIN"})
    with pytest.raises(ValueError, match="Z has the shortest history"):
        correlation_matrix(closes, sessions[:60], liquidity={"X": "LIQUID", "Z": "LIQUID"})
