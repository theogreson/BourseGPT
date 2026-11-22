"""Backtest tests with independently computed numbers.

Rolling VaR fixture (window 4, confidence 95 %): with 4 values the lower 5 %
quantile is the smallest one (index floor(0.05 * 3) = 0), so the forecast is
minus the minimum of the previous 4 returns.

    returns : +1 %, -2 %, +3 %, -1 %, | -3 %, +2 %, -2.5 %, +1 %
    forecast for day 5 : -min(+1, -2, +3, -1)       = 2 %   -> r = -3 %   exceedance
    forecast for day 6 : -min(-2, +3, -1, -3)       = 3 %   -> r = +2 %   no
    forecast for day 7 : -min(+3, -1, -3, +2)       = 3 %   -> r = -2.5 % no
    forecast for day 8 : -min(-1, -3, +2, -2.5)     = 3 %   -> r = +1 %   no

Kupiec, n = 250, x = 0, p = 1 %:
    LR = -2 * 250 * ln(0.99) = -500 * (-0.01005034) = 5.02517 ; chi2(1) p-value = 0.02497
"""

import math

import numpy as np
import pandas as pd
import pytest

from app.risk.backtest import backtest_close, backtest_var, kupiec_pof, rolling_var

RETURNS = pd.Series(
    [0.01, -0.02, 0.03, -0.01, -0.03, 0.02, -0.025, 0.01],
    index=pd.bdate_range("2024-01-01", periods=8),
)


def test_rolling_historical_var_matches_hand_computation():
    forecast = rolling_var(RETURNS, window=4, confidence=0.95, method="historical")
    assert list(forecast.index) == list(RETURNS.index[4:])
    assert forecast.tolist() == pytest.approx([0.02, 0.03, 0.03, 0.03])


def test_forecast_does_not_look_ahead():
    shocked = RETURNS.copy()
    shocked.iloc[5] = -0.50  # changing day 6 must not change the forecast *for* day 6
    base = rolling_var(RETURNS, window=4, method="historical")
    after = rolling_var(shocked, window=4, method="historical")
    assert after.iloc[1] == pytest.approx(base.iloc[1])
    assert after.iloc[2] != pytest.approx(base.iloc[2])  # ...only later forecasts


def test_rolling_parametric_var_uses_zero_mean_and_sample_std():
    forecast = rolling_var(RETURNS, window=4, confidence=0.99, method="parametric")
    first_window = np.array([0.01, -0.02, 0.03, -0.01])
    assert forecast.iloc[0] == pytest.approx(2.326348 * first_window.std(ddof=1), rel=1e-6)


def test_backtest_counts_exceedances():
    result = backtest_var(RETURNS, window=4, confidence=0.95, method="historical")
    assert result.observations == 4
    assert result.exceedances == 1
    assert result.series["exceedance"].tolist() == [True, False, False, False]
    assert result.expected_exceedances == pytest.approx(0.2)
    assert result.evaluation_start == "2024-01-05"
    assert result.evaluation_end == "2024-01-10"


def test_evaluation_period_uses_earlier_history_for_forecasts():
    result = backtest_var(RETURNS, window=4, evaluation_start="2024-01-08", evaluation_end="2024-01-10")
    assert result.observations == 3
    assert result.exceedances == 0  # the day-5 exceedance is outside the period
    assert result.series["var"].tolist() == pytest.approx([0.03, 0.03, 0.03])
    with pytest.raises(ValueError):
        backtest_var(RETURNS, window=4, evaluation_end="2024-01-04")


def test_kupiec_reference_values():
    statistic, p_value = kupiec_pof(0, 250, 0.99)
    assert statistic == pytest.approx(-500 * math.log(0.99), rel=1e-9)
    assert statistic == pytest.approx(5.02517, abs=1e-4)
    assert p_value == pytest.approx(0.02497, abs=1e-4)
    # Exactly the expected number of exceedances -> no evidence against the model.
    assert kupiec_pof(5, 100, 0.95) == pytest.approx((0.0, 1.0))
    # Too many: 25 of 250 at 95 % (expected 12.5) is rejected.
    assert kupiec_pof(25, 250, 0.95)[1] < 0.05


def test_inputs_are_checked():
    with pytest.raises(ValueError):
        rolling_var(RETURNS, window=8)
    with pytest.raises(ValueError):
        rolling_var(RETURNS, window=4, method="garch")
    with pytest.raises(ValueError):
        kupiec_pof(3, 2, 0.95)


def test_backtest_close_uses_simple_returns():
    close = pd.Series(100 * np.cumprod(1 + RETURNS.to_numpy()), index=RETURNS.index)
    close = pd.concat([pd.Series([100.0], index=[pd.Timestamp("2023-12-29")]), close])
    result = backtest_close(close, window=4, confidence=0.95)
    assert result.exceedances == 1
