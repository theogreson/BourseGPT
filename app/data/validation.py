from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class ValidationReport:
    rows: int
    duplicate_dates: int
    missing_values: int
    invalid_prices: int
    inconsistent_ohlc: int
    warnings: tuple[str, ...]

    @property
    def is_valid(self) -> bool:
        return not any(
            (self.duplicate_dates, self.missing_values, self.invalid_prices, self.inconsistent_ohlc)
        )


def validate_market_data(data: pd.DataFrame) -> ValidationReport:
    """Validate normalized daily OHLC(V) data without silently repairing it."""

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
    warnings: list[str] = []
    if "volume" not in data.columns:
        warnings.append("Volume is unavailable; volume-based metrics cannot be computed.")
    elif data["volume"].isna().any():
        warnings.append("Some volume observations are missing.")
    if duplicate_dates:
        warnings.append("Duplicate dates must be resolved before computing returns.")
    return ValidationReport(
        rows=len(data),
        duplicate_dates=duplicate_dates,
        missing_values=missing_values,
        invalid_prices=invalid_prices,
        inconsistent_ohlc=inconsistent_ohlc,
        warnings=tuple(warnings),
    )
