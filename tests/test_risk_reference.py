"""Risk metrics checked against values computed by hand (not against the code itself).

Reference series: ten simple daily returns chosen so that the arithmetic can be
re-done on paper.

    r = [0.02, -0.01, 0.03, -0.04, 0.01, 0.00, -0.02, 0.05, -0.03, -0.01]

* sum(r) = 0            -> sample mean = 0
* sum(r^2) = 0.0070     -> sample variance (ddof=1) = 0.0070 / 9 = 0.000777...
                        -> sigma = sqrt(0.000777...) = 0.0278887
* annualised vol        = sigma * sqrt(252) = 0.0278887 * 15.8745 = 0.442718
* sorted r              = [-0.04, -0.03, -0.02, -0.01, -0.01, 0, 0.01, 0.02, 0.03, 0.05]
* historical VaR (lower order statistic, index = floor((n-1) * (1-c))):
    - c = 0.95 -> floor(9 * 0.05) = 0 -> -0.04 -> VaR 0.04
    - c = 0.99 -> floor(9 * 0.01) = 0 -> -0.04 -> VaR 0.04
    - c = 0.80 -> floor(9 * 0.20) = 1 -> -0.03 -> VaR 0.03
  (linear interpolation would give 0.0355 at 95 %, so the method matters)
* parametric VaR (zero mean) = z_c * sigma:
    - z_0.95 = 1.644854 -> 0.045873
    - z_0.99 = 2.326348 -> 0.064879
* prices from 100: peak after r[3] = 100 * 1.02 * 0.99 * 1.03 = 104.0094 ;
  trough three steps later = peak * 0.96 * 1.01 * 1.00 * 0.98 = peak * 0.950208
  -> maximum drawdown = -0.049792
"""

import numpy as np
import pandas as pd
import pytest

from app.risk.metrics import (
    daily_returns,
    historical_var,
    maximum_drawdown,
    parametric_var,
    summarize_risk,
)

RETURNS = [0.02, -0.01, 0.03, -0.04, 0.01, 0.00, -0.02, 0.05, -0.03, -0.01]
SIGMA = np.sqrt(0.0070 / 9)


@pytest.fixture
def prices() -> pd.Series:
    index = pd.bdate_range("2024-02-05", periods=len(RETURNS) + 1)
    return pd.Series(100 * np.cumprod([1.0, *[1 + r for r in RETURNS]]), index=index)


@pytest.fixture
def returns(prices) -> pd.Series:
    return daily_returns(prices)


def test_returns_recover_the_reference_series(returns):
    assert returns.tolist() == pytest.approx(RETURNS, abs=1e-12)


def test_historical_var_uses_lower_order_statistic(returns):
    assert historical_var(returns, 0.95) == pytest.approx(0.04)
    assert historical_var(returns, 0.99) == pytest.approx(0.04)
    assert historical_var(returns, 0.80) == pytest.approx(0.03)
    assert historical_var(returns, 0.95) != pytest.approx(0.0355)  # the linear-interpolation answer


def test_parametric_var_is_z_times_sigma_with_zero_mean(returns):
    assert parametric_var(returns, 0.95) == pytest.approx(1.644854 * SIGMA, rel=1e-6)
    assert parametric_var(returns, 0.99) == pytest.approx(2.326348 * SIGMA, rel=1e-6)
    assert parametric_var(returns, 0.95) == pytest.approx(0.045873, abs=1e-6)


def test_maximum_drawdown_matches_hand_calculation(prices):
    assert maximum_drawdown(prices) == pytest.approx(0.96 * 1.01 * 0.98 - 1, rel=1e-9)
    assert maximum_drawdown(prices) == pytest.approx(-0.049792, abs=1e-6)


def test_summary_reports_conventions_and_values(prices):
    summary = summarize_risk(prices, liquidity_status="LIQUID", min_observations=5)
    assert summary.status == "OK" and summary.available
    assert summary.observations == 10
    assert summary.window_start == "2024-02-06" and summary.window_end == "2024-02-19"
    assert summary.return_convention == "simple" and summary.horizon_days == 1
    assert "lower" in summary.historical_var_method
    assert "zero mean" in summary.parametric_var_method
    assert summary.annualized_volatility == pytest.approx(0.442718, abs=1e-6)
    assert summary.historical_var_95 == pytest.approx(0.04)
    assert summary.parametric_var_99 == pytest.approx(0.064879, abs=1e-6)
    assert summary.maximum_drawdown == pytest.approx(-0.049792, abs=1e-6)


# --- data sufficiency ----------------------------------------------------------------

def test_too_few_observations_is_unavailable(prices):
    summary = summarize_risk(prices, liquidity_status="LIQUID")  # default min is 250
    assert summary.status == "UNAVAILABLE" and not summary.available
    assert summary.historical_var_95 is None and summary.maximum_drawdown is None
    assert any("at least 250" in r for r in summary.reasons)
    assert summary.observations == 10  # still reported


@pytest.mark.parametrize("liquidity", ["ILLIQUID", "INSUFFICIENT"])
def test_illiquid_series_is_unavailable_even_with_many_observations(liquidity):
    long = pd.Series(np.linspace(100, 120, 400), index=pd.bdate_range("2020-01-01", periods=400))
    summary = summarize_risk(long, liquidity_status=liquidity)
    assert summary.status == "UNAVAILABLE"
    assert any(liquidity in r for r in summary.reasons)


def test_thin_series_is_caution_but_computed(prices):
    summary = summarize_risk(prices, liquidity_status="THIN", min_observations=5)
    assert summary.status == "CAUTION" and summary.available
    assert summary.historical_var_95 == pytest.approx(0.04)


def test_unknown_liquidity_is_flagged_in_reasons(prices):
    summary = summarize_risk(prices, min_observations=5)
    assert summary.status == "OK"
    assert summary.liquidity_status is None
    assert any("not assessed" in r for r in summary.reasons)


def test_invalid_inputs_still_raise(prices):
    with pytest.raises(ValueError):
        historical_var(daily_returns(prices), 1.0)
    with pytest.raises(ValueError):
        daily_returns(pd.Series([100.0, -1.0]))
    with pytest.raises(ValueError):
        summarize_risk(prices, min_observations=1)
