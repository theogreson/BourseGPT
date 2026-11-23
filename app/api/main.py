"""Read-only REST API over the market data and the risk engine.

Run locally::

    uvicorn app.api.main:app --reload            # CSV files in data/
    DATABASE_URL=postgresql://... uvicorn ...    # PostgreSQL (see app.data.store)

Behind Nginx the API is served under ``/api`` (``uvicorn --root-path /api``).
Every response that carries numbers also carries their **data status**: source,
retrieval time, window, liquidity of that window, and, for risk metrics, the
``status`` / ``reasons`` of :func:`app.risk.metrics.summarize_risk`. An
illiquid series gets ``UNAVAILABLE`` with null metrics, never numbers.

Authentication is done in front of the API by Nginx; the API itself is
read-only and connects to PostgreSQL with a read-only role.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated

import pandas as pd
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.data.store import MarketStore, UnknownSymbolError, get_store
from app.data.validation import validate_market_data
from app.risk.metrics import summarize_risk

DISCLAIMER = "Historical, educational analysis of the Casablanca Stock Exchange - not investment advice."


# --- response models ---------------------------------------------------------------------


class Health(BaseModel):
    status: str
    store: str
    instruments: int


class Instrument(BaseModel):
    symbol: str
    type: str
    name: str | None
    sector: str | None
    currency: str | None
    first_date: str | None
    last_date: str | None
    days_behind: int | None = Field(description="Calendar days behind the freshest series in the store.")
    source: str | None
    retrieved_at: str | None


class DataStatus(BaseModel):
    source: str | None
    retrieved_at: str | None
    window_start: str
    window_end: str
    observations: int
    liquidity_status: str = Field(description="LIQUID | THIN | ILLIQUID | INSUFFICIENT, for this window.")
    coverage: float = Field(description="Observed sessions / expected sessions in the window.")
    is_valid: bool = Field(description="False when the data has errors (duplicates, missing or invalid prices).")
    warnings: list[str]


class PriceBar(BaseModel):
    date: str
    open: float | None
    high: float | None
    low: float | None
    close: float | None
    volume: float | None


class Prices(BaseModel):
    symbol: str
    currency: str | None
    data_status: DataStatus
    prices: list[PriceBar]


class RiskMetrics(BaseModel):
    status: str = Field(description="OK | CAUTION | UNAVAILABLE")
    reasons: list[str]
    observations: int
    window_start: str
    window_end: str
    return_convention: str
    horizon_days: int
    annualization: int
    historical_var_method: str
    parametric_var_method: str
    annualized_volatility: float | None
    historical_var_95: float | None
    historical_var_99: float | None
    parametric_var_95: float | None
    parametric_var_99: float | None
    maximum_drawdown: float | None


class RiskReport(BaseModel):
    symbol: str
    currency: str | None
    data_status: DataStatus
    risk: RiskMetrics
    disclaimer: str = DISCLAIMER


# --- helpers -----------------------------------------------------------------------------


def _none(value: object) -> object:
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        return None
    return value


def _float(value: object) -> float | None:
    return None if pd.isna(value) else float(value)


def _instrument_row(store: MarketStore, symbol: str) -> pd.Series:
    catalog = store.catalog()
    match = catalog[catalog["symbol"] == symbol.upper()]
    if match.empty:
        raise HTTPException(status_code=404, detail=f"Unknown symbol {symbol!r}. See /instruments.")
    return match.iloc[0]


def _window(store: MarketStore, symbol: str, start: date | None, end: date | None) -> pd.DataFrame:
    if start and end and start > end:
        raise HTTPException(status_code=422, detail="start must be on or before end.")
    try:
        data = store.load(symbol)
    except UnknownSymbolError:
        raise HTTPException(status_code=404, detail=f"Unknown symbol {symbol!r}.") from None
    return data.loc[str(start) if start else None : str(end) if end else None]


def _data_status(store: MarketStore, row: pd.Series, window: pd.DataFrame) -> DataStatus:
    report = validate_market_data(window, calendar=store.calendar())
    return DataStatus(
        source=_none(row["source"]),
        retrieved_at=_none(row["retrieved_at"]),
        window_start=report.first_date,
        window_end=report.last_date,
        observations=report.rows,
        liquidity_status=report.liquidity_status,
        coverage=report.coverage,
        is_valid=report.is_valid,
        warnings=list(report.warnings),
    )


def _store(request: Request) -> MarketStore:
    return request.app.state.store


StoreDep = Annotated[MarketStore, Depends(_store)]
StartQuery = Annotated[date | None, Query(description="First date included (YYYY-MM-DD).")]
EndQuery = Annotated[date | None, Query(description="Last date included (YYYY-MM-DD).")]


# --- application -------------------------------------------------------------------------


def create_app(store: MarketStore | None = None) -> FastAPI:
    """Build the API; tests pass their own store, the server uses :func:`get_store`."""

    api = FastAPI(title="BourseGPT API", version="0.1.0", description=DISCLAIMER)
    api.state.store = store or get_store()

    @api.get("/health", response_model=Health)
    def health(store: StoreDep) -> Health:
        try:
            count = len(store.catalog())
        except Exception as error:  # the store is down: say so instead of a 500 stack trace
            raise HTTPException(status_code=503, detail=f"Data store unavailable ({type(error).__name__}).") from None
        return Health(status="ok" if count else "empty", store=store.name, instruments=count)

    @api.get("/instruments", response_model=list[Instrument])
    def instruments(store: StoreDep) -> list[Instrument]:
        return [
            Instrument(
                symbol=row.symbol, type=row.type, name=_none(row.name), sector=_none(row.sector),
                currency=_none(row.currency), first_date=_none(row.first_date), last_date=_none(row.last_date),
                days_behind=None if pd.isna(row.days_behind) else int(row.days_behind),
                source=_none(row.source), retrieved_at=_none(row.retrieved_at),
            )
            for row in store.catalog().itertuples()
        ]

    @api.get("/market/prices/{symbol}", response_model=Prices)
    def prices(symbol: str, store: StoreDep, start: StartQuery = None, end: EndQuery = None) -> Prices:
        row = _instrument_row(store, symbol)
        window = _window(store, row["symbol"], start, end)
        volume = window["volume"] if "volume" in window.columns else pd.Series(float("nan"), index=window.index)
        bars = [
            PriceBar(date=day.strftime("%Y-%m-%d"), open=_float(o), high=_float(h), low=_float(l), close=_float(c),
                     volume=_float(v))
            for day, o, h, l, c, v in zip(window.index, window["open"], window["high"], window["low"],
                                          window["close"], volume)
        ]
        return Prices(symbol=row["symbol"], currency=_none(row["currency"]),
                      data_status=_data_status(store, row, window), prices=bars)

    @api.get("/risk/summary/{symbol}", response_model=RiskReport)
    def risk_summary(symbol: str, store: StoreDep, start: StartQuery = None, end: EndQuery = None) -> RiskReport:
        row = _instrument_row(store, symbol)
        window = _window(store, row["symbol"], start, end)
        status = _data_status(store, row, window)
        try:
            summary = summarize_risk(window["close"], liquidity_status=status.liquidity_status)
        except ValueError as error:  # invalid prices: refuse rather than guess
            raise HTTPException(status_code=422, detail=str(error)) from None
        metrics = RiskMetrics(**{name: getattr(summary, name) for name in RiskMetrics.model_fields})
        return RiskReport(symbol=row["symbol"], currency=_none(row["currency"]), data_status=status, risk=metrics)

    return api


app = create_app()
