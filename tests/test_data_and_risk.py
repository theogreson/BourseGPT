import pandas as pd
import pytest

from app.data.normalization import load_market_csv
from app.data.validation import validate_market_data
from app.risk.metrics import (
    bollinger_bands,
    daily_returns,
    historical_var,
    maximum_drawdown,
    summarize_risk,
)


def test_loads_archive_format_and_validates(tmp_path):
    path = tmp_path / "ATW.csv"
    path.write_text(
        "Time,Open,High,Low,Close,Volume\n"
        "2024-01-02,10,11,9,10.5,100\n"
        "2024-01-03,10.5,12,10,11,120\n",
        encoding="utf-8",
    )
    data = load_market_csv(path, source="test")
    report = validate_market_data(data)
    assert list(data.columns) == ["symbol", "open", "high", "low", "close", "volume", "source"]
    assert report.is_valid
    assert report.rows == 2
    assert data["source"].eq("test").all()


def test_missing_volume_is_reported_as_warning(tmp_path):
    path = tmp_path / "MASI.csv"
    path.write_text(
        "datetime,open,high,low,close\n2024-01-02,100,101,99,100\n",
        encoding="utf-8",
    )
    report = validate_market_data(load_market_csv(path))
    assert report.is_valid
    assert "Volume is unavailable" in report.warnings[0]


def test_risk_metrics_are_deterministic():
    close = pd.Series([100.0, 110.0, 99.0, 108.9], index=pd.date_range("2024-01-01", periods=4))
    returns = daily_returns(close)
    assert returns.iloc[0] == pytest.approx(0.10)
    # returns are [0.10, -0.10, 0.10]; lower order statistic at 5 % is -0.10
    assert historical_var(returns, 0.95) == pytest.approx(0.10)
    assert maximum_drawdown(close) == pytest.approx(-0.10)
    assert bollinger_bands(close, window=2).loc[close.index[-1], "middle"] == pytest.approx(103.95)
    summary = summarize_risk(close)
    assert summary.observations == 3
    assert summary.status == "UNAVAILABLE"  # far below the 250-observation minimum
