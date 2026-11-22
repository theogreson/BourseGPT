"""Out-of-sample backtest of 1-day Value-at-Risk with the Kupiec POF test.

Procedure
---------
For every return ``r_t`` from position ``window`` onwards, a VaR forecast is
made **only from the previous ``window`` returns** ``r_{t-window} .. r_{t-1}``
(no look-ahead), with the same estimators as :mod:`app.risk.metrics`:

* ``historical`` — lower order statistic (``numpy.quantile(..., method="lower")``);
* ``parametric`` — normal, zero mean, sample standard deviation (``ddof=1``).

An **exceedance** is a day whose loss is strictly larger than the forecast:
``r_t < -VaR_t``. Returns are simple returns between consecutive observations,
as in :func:`app.risk.metrics.daily_returns`, so only liquid series give
meaningful results.

Kupiec proportion-of-failures test
----------------------------------
With ``n`` evaluated days, ``x`` exceedances and expected rate ``p = 1 - confidence``::

    LR_pof = -2 ln[(1-p)^(n-x) p^x]  +  2 ln[(1-x/n)^(n-x) (x/n)^x]   ~ chi2(1)

``p_value = chi2.sf(LR_pof, 1)``. The test is two-sided: too *few* exceedances
(an over-conservative model) is rejected as well as too many. It only checks
the *number* of exceedances, not whether they cluster in time.

Usage::

    python -m app.risk.backtest                    # MASI ATW IAM BCP -> docs/backtest_results.md
    python -m app.risk.backtest ATW --window 500   # other symbols / window
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view
from scipy.special import xlogy
from scipy.stats import chi2, norm

from app.risk.metrics import HISTORICAL_VAR_METHOD, daily_returns

DEFAULT_WINDOW = 250
DEFAULT_CONFIDENCES = (0.95, 0.99)
METHODS = ("historical", "parametric")
SIGNIFICANCE = 0.05
DEFAULT_SYMBOLS = ("MASI", "ATW", "IAM", "BCP")


@dataclass(frozen=True)
class BacktestResult:
    method: str
    confidence: float
    window: int
    evaluation_start: str
    evaluation_end: str
    observations: int
    expected_exceedances: float
    exceedances: int
    exceedance_rate: float
    kupiec_lr: float
    kupiec_p_value: float
    rejected: bool  # Kupiec rejects correct coverage at SIGNIFICANCE
    series: pd.DataFrame = field(repr=False, compare=False)  # return, var, exceedance per evaluated day


def rolling_var(returns: pd.Series, *, window: int = DEFAULT_WINDOW, confidence: float = 0.95, method: str = "historical") -> pd.Series:
    """1-day-ahead VaR forecasts (positive numbers) indexed by the day they apply to.

    The forecast for position ``t`` uses returns ``t-window .. t-1`` only.
    """

    if method not in METHODS:
        raise ValueError(f"method must be one of {METHODS}.")
    if not 0 < confidence < 1:
        raise ValueError("confidence must be between 0 and 1.")
    if window < 2:
        raise ValueError("window must be >= 2.")
    values = pd.to_numeric(returns, errors="coerce").dropna()
    if len(values) <= window:
        raise ValueError(f"Need more than {window} returns, got {len(values)}.")
    windows = sliding_window_view(values.to_numpy(dtype=float), window)[:-1]  # windows[i] -> forecast for i+window
    if method == "historical":
        forecast = -np.quantile(windows, 1 - confidence, axis=1, method=HISTORICAL_VAR_METHOD)
    else:
        forecast = norm.ppf(confidence) * windows.std(axis=1, ddof=1)
    return pd.Series(forecast, index=values.index[window:], name="var")


def kupiec_pof(exceedances: int, observations: int, confidence: float) -> tuple[float, float]:
    """Kupiec likelihood-ratio statistic and its chi2(1) p-value."""

    if observations <= 0 or not 0 <= exceedances <= observations:
        raise ValueError("Need 0 <= exceedances <= observations and observations > 0.")
    p = 1 - confidence
    x, n = exceedances, observations
    observed = x / n
    log_null = xlogy(n - x, 1 - p) + xlogy(x, p)
    log_alt = xlogy(n - x, 1 - observed) + xlogy(x, observed)
    statistic = max(float(-2 * (log_null - log_alt)), 0.0)
    return statistic, float(chi2.sf(statistic, df=1))


def backtest_var(
    returns: pd.Series,
    *,
    window: int = DEFAULT_WINDOW,
    confidence: float = 0.95,
    method: str = "historical",
    evaluation_start: str | pd.Timestamp | None = None,
    evaluation_end: str | pd.Timestamp | None = None,
) -> BacktestResult:
    """Rolling backtest; optionally count exceedances only in ``[evaluation_start, evaluation_end]``.

    Forecasts inside the evaluation period may still use returns from before
    it, so a short period can be evaluated as long as enough history precedes it.
    """

    values = pd.to_numeric(returns, errors="coerce").dropna()
    forecast = rolling_var(values, window=window, confidence=confidence, method=method)
    forecast = forecast.loc[evaluation_start:evaluation_end]
    if forecast.empty:
        raise ValueError(f"No day in the evaluation period has {window} returns of history before it.")
    realised = values.loc[forecast.index]
    hits = realised < -forecast
    n, x = len(forecast), int(hits.sum())
    statistic, p_value = kupiec_pof(x, n, confidence)
    return BacktestResult(
        method=method,
        confidence=confidence,
        window=window,
        evaluation_start=forecast.index[0].strftime("%Y-%m-%d"),
        evaluation_end=forecast.index[-1].strftime("%Y-%m-%d"),
        observations=n,
        expected_exceedances=n * (1 - confidence),
        exceedances=x,
        exceedance_rate=x / n,
        kupiec_lr=statistic,
        kupiec_p_value=p_value,
        rejected=p_value < SIGNIFICANCE,
        series=pd.DataFrame({"return": realised, "var": forecast, "exceedance": hits}),
    )


def backtest_close(close: pd.Series, **kwargs) -> BacktestResult:
    """Backtest on simple returns between consecutive observations of a close series."""

    return backtest_var(daily_returns(close), **kwargs)


# --- report ----------------------------------------------------------------------------


def _markdown_report(rows: list[dict], window: int, skipped: dict[str, str]) -> str:
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    lines = [
        "# VaR backtest results",
        "",
        f"Generated {generated} by `python -m app.risk.backtest` (do not edit by hand; re-run the command).",
        "",
        "## Parameters",
        "",
        "| Parameter | Value |",
        "|---|---|",
        "| Data | TradingView CSEMA daily closes in `data/` (see the manifests for retrieval dates) |",
        "| Returns | simple, between consecutive observations |",
        "| Horizon | 1 day, forecast made from the previous window only (no look-ahead) |",
        f"| Estimation window | {window} returns, rolling |",
        f"| Historical VaR | lower order statistic (`numpy.quantile(..., method=\"{HISTORICAL_VAR_METHOD}\")`) |",
        "| Parametric VaR | normal, zero mean, sample std (`ddof=1`) |",
        "| Exceedance | return < −VaR (strict) |",
        f"| Test | Kupiec POF, chi²(1), two-sided, rejected when p < {SIGNIFICANCE} |",
        "",
        "## Results",
        "",
        "| Symbol | Method | Conf. | Evaluation period | n | Expected | Observed | Rate | Kupiec LR | p-value | Verdict |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        r: BacktestResult = row["result"]
        verdict = "**rejected**" if r.rejected else "not rejected"
        lines.append(
            f"| {row['symbol']} | {r.method} | {r.confidence:.0%} | {r.evaluation_start} → {r.evaluation_end} | "
            f"{r.observations:,} | {r.expected_exceedances:.1f} | {r.exceedances} | {r.exceedance_rate:.2%} | "
            f"{r.kupiec_lr:.2f} | {r.kupiec_p_value:.3f} | {verdict} |"
        )
    if skipped:
        lines += ["", "## Skipped", ""]
        lines += [f"- {symbol}: {reason}" for symbol, reason in skipped.items()]
    lines += [
        "",
        "## Reading the table",
        "",
        "- *Expected* = n × (1 − confidence). *Not rejected* means the number of exceedances is consistent",
        "  with the confidence level; it does **not** prove the model is right.",
        "- Kupiec only counts exceedances. It does not test whether they cluster in time (Christoffersen",
        "  independence test — not implemented yet).",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    from app.data.catalog import load_catalog
    from app.data.normalization import load_market_csv

    parser = argparse.ArgumentParser(description="Rolling 1-day VaR backtest with the Kupiec POF test.")
    parser.add_argument("symbols", nargs="*", default=list(DEFAULT_SYMBOLS))
    parser.add_argument("--window", type=int, default=DEFAULT_WINDOW)
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[2] / "docs" / "backtest_results.md")
    args = parser.parse_args(argv)

    catalog = load_catalog().drop_duplicates("symbol").set_index("symbol")
    rows: list[dict] = []
    skipped: dict[str, str] = {}
    for symbol in args.symbols:
        if symbol not in catalog.index:
            skipped[symbol] = "not in data/ catalog"
            continue
        close = load_market_csv(catalog.loc[symbol, "path"], symbol=symbol, source="TradingView")["close"]
        for method in METHODS:
            for confidence in DEFAULT_CONFIDENCES:
                try:
                    result = backtest_close(close, window=args.window, confidence=confidence, method=method)
                except ValueError as error:
                    skipped[symbol] = str(error)
                    break
                rows.append({"symbol": symbol, "result": result})
                print(
                    f"{symbol:6} {method:10} {confidence:.0%}  {result.evaluation_start}..{result.evaluation_end}  "
                    f"n={result.observations}  expected={result.expected_exceedances:.1f}  observed={result.exceedances}  "
                    f"Kupiec p={result.kupiec_p_value:.3f}{'  REJECTED' if result.rejected else ''}"
                )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(_markdown_report(rows, args.window, skipped), encoding="utf-8")
    print(f"-> {args.out}")
    return 0 if rows else 1


if __name__ == "__main__":
    sys.exit(main())
