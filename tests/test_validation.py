import pandas as pd
import pytest

from app.data.calendar import expected_trading_days, reference_calendar, rule_based_calendar
from app.data.validation import classify_liquidity, validate_market_data


def _frame(dates, closes, volumes=None):
    index = pd.to_datetime(dates)
    data = pd.DataFrame(
        {"open": closes, "high": [c * 1.01 for c in closes], "low": [c * 0.99 for c in closes], "close": closes},
        index=index,
    )
    if volumes is not None:
        data["volume"] = volumes
    return data


# --- calendar -------------------------------------------------------------------------

def test_rule_based_calendar_skips_weekends_and_fixed_holidays():
    days = rule_based_calendar("2025-11-03", "2025-11-21")  # 15 weekdays; 6 and 18 Nov are holidays
    assert len(days) == 13
    assert pd.Timestamp("2025-11-06") not in days
    assert pd.Timestamp("2025-11-18") not in days
    assert pd.Timestamp("2025-11-08") not in days  # Saturday


def test_amazigh_new_year_is_a_holiday_only_from_2024():
    assert pd.Timestamp("2025-01-14") not in rule_based_calendar("2025-01-13", "2025-01-15")
    assert pd.Timestamp("2020-01-14") in rule_based_calendar("2020-01-13", "2020-01-15")


def test_reference_calendar_reads_dates_and_handles_missing_file(tmp_path):
    assert reference_calendar(tmp_path / "nope.csv") is None
    path = tmp_path / "MASI.csv"
    path.write_text("datetime,open,high,low,close\n2024-01-03,1,1,1,1\n2024-01-02,1,1,1,1\n2024-01-03,1,1,1,1\n")
    cal = reference_calendar(path)
    assert list(cal) == [pd.Timestamp("2024-01-02"), pd.Timestamp("2024-01-03")]


def test_expected_trading_days_prefers_reference_calendar():
    cal = pd.DatetimeIndex(pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-05", "2024-01-10"]))
    assert len(expected_trading_days("2024-01-03", "2024-01-05", cal)) == 2
    assert len(expected_trading_days("2024-01-03", "2024-01-05", None)) == 3  # Wed, Thu, Fri


# --- liquidity classification ---------------------------------------------------------

@pytest.mark.parametrize(
    "coverage, zero_share, n, expected",
    [
        (0.95, 0.10, 100, "LIQUID"),
        (0.85, 0.25, 100, "LIQUID"),      # inclusive bounds
        (0.84, 0.10, 100, "THIN"),
        (0.95, 0.26, 100, "THIN"),
        (0.49, 0.10, 100, "ILLIQUID"),
        (0.95, 0.41, 100, "ILLIQUID"),
        (1.00, 0.00, 1, "INSUFFICIENT"),
    ],
)
def test_classify_liquidity_thresholds(coverage, zero_share, n, expected):
    assert classify_liquidity(coverage, zero_share, n) == expected


# --- validator ------------------------------------------------------------------------

def test_full_coverage_series_is_liquid():
    # 2024-02-05 .. 2024-02-16: 10 weekdays, no fixed holidays
    dates = pd.bdate_range("2024-02-05", "2024-02-16")
    report = validate_market_data(_frame(dates, [100 + i for i in range(10)], [10] * 10))
    assert report.is_valid
    assert report.expected_days == 10 and report.missing_days == 0 and report.coverage == 1.0
    assert report.gaps_over_7d == 0 and report.max_gap_days == 3  # Fri -> Mon
    assert report.zero_return_share == 0.0
    assert report.liquidity_status == "LIQUID"
    assert report.calendar_source == "rule-based"
    assert report.warnings == ()


def test_gaps_and_zero_returns_make_a_series_illiquid():
    # 4 observed days spread over 9 expected trading days; two identical closes in a row
    dates = ["2024-01-02", "2024-01-03", "2024-01-12", "2024-01-30"]
    report = validate_market_data(_frame(dates, [100, 100, 105, 110]))
    assert report.is_valid  # data itself is fine
    assert report.expected_days == 20 and report.missing_days == 16
    assert report.coverage == pytest.approx(4 / 20)
    assert report.gaps_over_7d == 2 and report.max_gap_days == 18
    assert report.zero_return_share == pytest.approx(1 / 3)
    assert report.liquidity_status == "ILLIQUID"
    assert any("Illiquid" in w for w in report.warnings)


def test_reference_calendar_drives_coverage_and_flags_off_calendar_days():
    dates = ["2024-01-02", "2024-01-03", "2024-01-04"]
    frame = _frame(dates, [1, 2, 3])
    # According to this calendar the exchange was closed on the 4th: that observation is
    # "off calendar" and does not count towards coverage.
    cal = pd.DatetimeIndex(pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-08"]))
    report = validate_market_data(frame, calendar=cal)
    assert report.calendar_source == "reference"
    assert report.expected_days == 2 and report.missing_days == 0
    assert report.off_calendar_days == 1
    assert report.coverage == 1.0
    assert any("outside the trading calendar" in w for w in report.warnings)


def test_zero_volume_price_moves_are_counted():
    dates = pd.bdate_range("2024-01-02", "2024-01-05")
    report = validate_market_data(_frame(dates, [100, 101, 101, 103], [50, 0, 0, 0]))
    # day 2: move with 0 volume ; day 3: no move ; day 4: move with 0 volume
    assert report.zero_volume_price_moves == 2
    assert any("zero-volume" in w for w in report.warnings)


def test_single_observation_is_insufficient():
    report = validate_market_data(_frame(["2024-01-02"], [100]))
    assert report.liquidity_status == "INSUFFICIENT"
    assert report.coverage == 1.0 and report.max_gap_days == 0


def test_data_errors_still_fail_validation():
    dates = ["2024-01-02", "2024-01-02", "2024-01-03"]
    data = _frame(dates, [100, 100, -5])
    report = validate_market_data(data)
    assert report.duplicate_dates == 1
    assert report.invalid_prices >= 1
    assert not report.is_valid
    assert report.to_dict()["is_valid"] is False
