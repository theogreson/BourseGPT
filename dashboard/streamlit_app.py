from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from app.data.calendar import DEFAULT_REFERENCE_SERIES, reference_calendar, rule_based_calendar
from app.data.catalog import DATA_DIR, load_catalog
from app.data.normalization import load_market_csv
from app.data.validation import ValidationReport, validate_market_data
from app.risk.backtest import METHODS, BacktestResult, backtest_close
from app.risk.metrics import RiskSummary, bollinger_bands, common_calendar_returns, daily_returns, summarize_risk

TYPE_LABELS = {"Stock": "Action", "Index": "Indice"}
DEFAULT_SYMBOLS = {"Stock": "ATW", "Index": "MASI"}
LIQUIDITY_BADGES = {
    "LIQUID": ("🟢", "Liquide"),
    "THIN": ("🟠", "Peu liquide"),
    "ILLIQUID": ("🔴", "Illiquide"),
    "INSUFFICIENT": ("⚪", "Données insuffisantes"),
}
MIN_COMMON_RETURNS = 20
BACKTEST_WINDOWS = (250, 500)
METHOD_LABELS = {"historical": "Historique", "parametric": "Paramétrique"}


def _mtime(path: str | Path) -> float:
    """File modification time, passed to cached loaders so re-downloads invalidate the cache."""

    try:
        return Path(path).stat().st_mtime
    except OSError:
        return 0.0


@st.cache_data(show_spinner=False)
def _catalog(mtimes: tuple[float, ...]) -> pd.DataFrame:
    return load_catalog()


@st.cache_data(show_spinner=False)
def _calendar(mtime: float) -> pd.DatetimeIndex | None:
    return reference_calendar(DEFAULT_REFERENCE_SERIES)


def calendar() -> pd.DatetimeIndex | None:
    return _calendar(_mtime(DEFAULT_REFERENCE_SERIES))


@st.cache_data(show_spinner=False)
def _load_instrument(path_string: str, symbol: str, mtime: float, calendar_mtime: float) -> tuple[pd.DataFrame, ValidationReport]:
    data = load_market_csv(path_string, symbol=symbol, source="TradingView")
    report = validate_market_data(data, calendar=calendar())
    return data, report


def load_instrument(path: str | Path, symbol: str) -> tuple[pd.DataFrame, ValidationReport]:
    return _load_instrument(str(path), symbol, _mtime(path), _mtime(DEFAULT_REFERENCE_SERIES))


def main() -> None:
    st.set_page_config(page_title="BourseGPT - Market Risk", page_icon="📈", layout="wide")
    st.title("BourseGPT & Market Risk Agent")
    st.caption(
        "Analyse historique quotidienne de la Bourse de Casablanca — outil pédagogique, "
        "pas un conseil d'investissement."
    )

    manifest_mtimes = tuple(_mtime(DATA_DIR / folder / "_manifest.csv") for folder in ("stock", "index")) + (
        _mtime(DATA_DIR / "info.csv"),
    )
    catalog = _catalog(manifest_mtimes)
    if catalog.empty:
        st.error(
            "Aucune donnée dans `data/`. Lancez `python -m app.data.tradingview --type Index` "
            "puis `--type Stock --out data/stock`."
        )
        return

    instrument = _select_instrument(catalog)
    data, report = load_instrument(instrument["path"], instrument["symbol"])
    _display_sidebar_status(instrument, report)

    st.sidebar.markdown("### Période")
    min_date, max_date = data.index.min().date(), data.index.max().date()
    start_date, end_date = st.sidebar.slider(
        "Dates", min_value=min_date, max_value=max_date, value=(min_date, max_date), format="DD/MM/YYYY"
    )
    window = st.sidebar.slider("Fenêtre Bollinger (jours)", 5, 100, 20)
    confidence = st.sidebar.selectbox("Niveau de VaR", (0.95, 0.99), format_func=lambda value: f"{value:.0%}")

    symbol = instrument["symbol"]
    st.subheader(f"{symbol} — {instrument['name']}")
    filtered = data.loc[str(start_date) : str(end_date)]
    if len(filtered) < 3:
        st.warning("La période sélectionnée contient trop peu d'observations pour calculer le risque.")
        return
    window_report = validate_market_data(filtered, calendar=calendar())
    risk = summarize_risk(filtered["close"], liquidity_status=window_report.liquidity_status)
    # Bands on the full history, then sliced: the first `window` days of the period keep their bands.
    bands = bollinger_bands(data["close"], window=window).loc[filtered.index]

    _display_quality(instrument, report, window_report)
    _display_metrics(risk, confidence)
    risk_tab, backtest_tab, comparison_tab = st.tabs(["Cours et rendements", "Backtest VaR", "Comparaison"])
    with risk_tab:
        _display_price_chart(filtered, bands, symbol, window)
        _display_returns_chart(daily_returns(filtered["close"]), symbol)
    with backtest_tab:
        _display_backtest(data, filtered, window_report, symbol, confidence)
    with comparison_tab:
        _display_comparison(catalog, filtered, symbol)


def _option_label(row: pd.Series) -> str:
    return f"{row['symbol']} — {row['name']}"


def _select_instrument(catalog: pd.DataFrame) -> pd.Series:
    types = [kind for kind in TYPE_LABELS if (catalog["type"] == kind).any()]
    kind = st.sidebar.radio("Type d'instrument", types, format_func=TYPE_LABELS.get, horizontal=True)
    subset = catalog[catalog["type"] == kind].reset_index(drop=True)
    symbols = subset["symbol"].tolist()
    default = DEFAULT_SYMBOLS.get(kind)
    index = symbols.index(default) if default in symbols else 0
    position = st.sidebar.selectbox(
        "Instrument",
        range(len(subset)),
        index=index,
        format_func=lambda i: _option_label(subset.iloc[i]),
        key=f"instrument_{kind}",
    )
    return subset.iloc[position]


def _display_sidebar_status(instrument: pd.Series, report: ValidationReport) -> None:
    icon, label = LIQUIDITY_BADGES.get(report.liquidity_status, ("⚪", report.liquidity_status))
    st.sidebar.markdown(f"**{instrument['name']}**")
    st.sidebar.markdown(
        f"{icon} **{label}** (`{report.liquidity_status}`)  \n"
        f"Couverture : **{report.coverage:.0%}** des séances "
        f"({report.missing_days:,} manquantes, calendrier {report.calendar_source})  \n"
        f"Dernière séance : **{report.last_date}**"
    )
    st.sidebar.caption("Liquidité et couverture sur tout l'historique ; les métriques utilisent la période choisie.")


def _display_quality(instrument: pd.Series, report: ValidationReport, window_report: ValidationReport) -> None:
    with st.expander("Qualité et provenance des données", expanded=False):
        st.write(
            {
                "source": instrument["source"],
                "fichier": Path(instrument["path"]).name,
                "récupéré_le": instrument["retrieved_at"],
                "historique": f"{report.first_date} → {report.last_date} ({report.rows:,} séances)",
                "couverture_historique": f"{report.coverage:.0%} ({report.missing_days} séances manquantes, {report.calendar_source})",
                "liquidité_historique": report.liquidity_status,
                "couverture_période": f"{window_report.coverage:.0%}",
                "liquidité_période": window_report.liquidity_status,
                "rendements_nuls_période": f"{window_report.zero_return_share:.0%}",
                "écart_max_jours": report.max_gap_days,
                "validation": "valide" if report.is_valid else "échec",
            }
        )
        for warning in report.warnings:
            st.warning(warning)
        if not report.is_valid:
            st.error("Les métriques doivent être interprétées avec prudence : une validation a échoué.")


def _display_metrics(risk: RiskSummary, confidence: float) -> None:
    window_line = (
        f"Fenêtre {risk.window_start} → {risk.window_end} · n = {risk.observations:,} rendements · "
        f"liquidité de la période : {risk.liquidity_status}"
    )
    if risk.status == "UNAVAILABLE":
        st.error("Métriques de risque indisponibles : " + " ".join(risk.reasons))
        st.caption(window_line)
        return
    if risk.status == "CAUTION":
        st.warning("À interpréter avec prudence : " + " ".join(risk.reasons))
    hist = risk.historical_var_95 if confidence == 0.95 else risk.historical_var_99
    param = risk.parametric_var_95 if confidence == 0.95 else risk.parametric_var_99
    columns = st.columns(5)
    columns[0].metric("Observations", f"{risk.observations:,}")
    columns[1].metric("Volatilité annualisée", f"{risk.annualized_volatility:.2%}")
    columns[2].metric(f"VaR historique {confidence:.0%}", f"{hist:.2%}")
    columns[3].metric(f"VaR paramétrique {confidence:.0%}", f"{param:.2%}")
    columns[4].metric("Maximum drawdown", f"{risk.maximum_drawdown:.2%}")
    st.caption(window_line)
    st.caption(
        f"Rendements {risk.return_convention}s · horizon {risk.horizon_days} jour · "
        f"VaR historique : {risk.historical_var_method} · VaR paramétrique : {risk.parametric_var_method} · "
        f"annualisation √{risk.annualization}"
    )


def _display_price_chart(data: pd.DataFrame, bands: pd.DataFrame, symbol: str, window: int) -> None:
    figure = go.Figure()
    figure.add_trace(go.Scatter(x=data.index, y=data["close"], name="Clôture", mode="lines"))
    figure.add_trace(go.Scatter(x=bands.index, y=bands["upper"], name=f"Bande haute ({window})", mode="lines"))
    figure.add_trace(go.Scatter(x=bands.index, y=bands["middle"], name="Moyenne", mode="lines"))
    figure.add_trace(go.Scatter(x=bands.index, y=bands["lower"], name=f"Bande basse ({window})", mode="lines"))
    figure.update_layout(title=f"{symbol} — cours et bandes de Bollinger", yaxis_title="Prix", hovermode="x unified")
    st.plotly_chart(figure, width="stretch")


def _display_returns_chart(returns: pd.Series, symbol: str) -> None:
    figure = go.Figure(go.Bar(x=returns.index, y=returns, name="Rendement quotidien"))
    figure.update_layout(title=f"{symbol} — rendements quotidiens", yaxis_title="Rendement", hovermode="x unified")
    st.plotly_chart(figure, width="stretch")


@st.cache_data(show_spinner=False)
def _backtest(close: pd.Series, window: int, confidence: float, method: str, start: str, end: str) -> BacktestResult:
    return backtest_close(
        close, window=window, confidence=confidence, method=method, evaluation_start=start, evaluation_end=end
    )


def _display_backtest(
    data: pd.DataFrame, filtered: pd.DataFrame, window_report: ValidationReport, symbol: str, confidence: float
) -> None:
    st.markdown(
        "Chaque jour de la période, la VaR à 1 jour est prévue à partir des seuls rendements **précédents** "
        "(fenêtre glissante), puis comparée au rendement réalisé ce jour-là. Le test de Kupiec vérifie que le nombre de dépassements "
        "est compatible avec le niveau de confiance."
    )
    if window_report.liquidity_status in {"ILLIQUID", "INSUFFICIENT"}:
        st.error(
            f"Backtest indisponible : série {window_report.liquidity_status} sur la période — les rendements entre "
            "observations ne sont pas des rendements quotidiens."
        )
        return
    if window_report.liquidity_status == "THIN":
        st.warning("Série peu liquide : résultat du backtest à interpréter avec prudence.")
    left, right = st.columns(2)
    method = left.radio("Méthode", METHODS, format_func=METHOD_LABELS.get, horizontal=True, key="backtest_method")
    window = right.selectbox("Fenêtre d'estimation (rendements)", BACKTEST_WINDOWS, key="backtest_window")
    start, end = filtered.index.min().strftime("%Y-%m-%d"), filtered.index.max().strftime("%Y-%m-%d")
    try:
        result = _backtest(data["close"], window, confidence, method, start, end)
    except ValueError as error:
        st.info(f"Backtest non calculable sur cette période : {error}")
        return

    columns = st.columns(4)
    columns[0].metric("Jours évalués", f"{result.observations:,}")
    columns[1].metric("Dépassements attendus", f"{result.expected_exceedances:.1f}")
    columns[2].metric("Dépassements observés", f"{result.exceedances}", f"{result.exceedance_rate:.2%}", delta_color="off")
    columns[3].metric("Kupiec p-value", f"{result.kupiec_p_value:.3f}")
    if result.rejected:
        direction = "trop de" if result.exceedances > result.expected_exceedances else "trop peu de"
        st.error(f"Modèle rejeté au seuil de 5 % : {direction} dépassements (LR = {result.kupiec_lr:.2f}).")
    else:
        st.success(f"Non rejeté au seuil de 5 % (LR = {result.kupiec_lr:.2f}). Cela ne prouve pas que le modèle est juste.")

    series = result.series
    hits = series[series["exceedance"]]
    figure = go.Figure()
    figure.add_trace(go.Scatter(x=series.index, y=series["return"], name="Rendement réalisé", mode="lines",
                                line={"width": 1, "color": "rgba(120,120,120,0.6)"}))
    figure.add_trace(go.Scatter(x=series.index, y=-series["var"], name=f"−VaR {confidence:.0%} prévue", mode="lines"))
    figure.add_trace(go.Scatter(x=hits.index, y=hits["return"], name="Dépassement", mode="markers",
                                marker={"color": "#d62728", "size": 6}))
    figure.update_layout(title=f"{symbol} — dépassements de la VaR {METHOD_LABELS[method].lower()} {confidence:.0%}",
                         yaxis_title="Rendement", yaxis_tickformat=".1%", hovermode="x unified")
    st.plotly_chart(figure, width="stretch")

    yearly = series.groupby(series.index.year)["exceedance"].agg(["size", "sum"])
    yearly.columns = ["jours", "dépassements"]
    yearly["attendus"] = (yearly["jours"] * (1 - confidence)).round(1)
    st.dataframe(yearly.T, width="stretch")
    st.caption(
        f"Période évaluée {result.evaluation_start} → {result.evaluation_end} · fenêtre glissante {result.window} "
        f"rendements · dépassement = rendement < −VaR · Kupiec POF, χ²(1), bilatéral. "
        "Kupiec ne teste pas le regroupement des dépassements dans le temps."
    )


def _display_comparison(catalog: pd.DataFrame, data: pd.DataFrame, symbol: str) -> None:
    indices = catalog[(catalog["type"] == "Index") & (catalog["symbol"] != symbol)].reset_index(drop=True)
    st.subheader("Comparaison avec un indice")
    if indices.empty:
        st.info("Aucun indice disponible pour la comparaison.")
        return
    symbols = indices["symbol"].tolist()
    position = st.selectbox(
        "Indice de référence",
        range(len(indices)),
        index=symbols.index("MASI") if "MASI" in symbols else 0,
        format_func=lambda i: _option_label(indices.iloc[i]),
    )
    benchmark_row = indices.iloc[position]
    benchmark_symbol = benchmark_row["symbol"]
    benchmark, _ = load_instrument(benchmark_row["path"], benchmark_symbol)
    benchmark = benchmark.loc[data.index.min() : data.index.max()]

    aligned = pd.concat(
        [data["close"].rename(symbol), benchmark["close"].rename(benchmark_symbol)], axis=1, join="inner"
    ).dropna()
    if len(aligned) < 2:
        st.info(f"Pas assez de dates communes pour comparer {symbol} à {benchmark_symbol}.")
        return

    indexed = aligned / aligned.iloc[0] * 100
    figure = go.Figure()
    for column in indexed.columns:
        figure.add_trace(go.Scatter(x=indexed.index, y=indexed[column], name=column, mode="lines"))
    figure.update_layout(title="Performance cumulée (base 100, dates communes)", yaxis_title="Base 100", hovermode="x unified")
    st.plotly_chart(figure, width="stretch")

    sessions = calendar()
    calendar_source = "référence MASI"
    if sessions is None:
        sessions = rule_based_calendar(data.index.min(), data.index.max())
        calendar_source = "règles (jours ouvrés hors fériés fixes)"
    sessions = sessions[(sessions >= data.index.min()) & (sessions <= data.index.max())]
    returns = common_calendar_returns({symbol: data["close"], benchmark_symbol: benchmark["close"]}, sessions)
    if len(returns) < MIN_COMMON_RETURNS:
        st.info(
            f"Corrélation non calculée : seulement {len(returns)} séances consécutives communes "
            f"(minimum {MIN_COMMON_RETURNS})."
        )
        return
    correlation = returns[symbol].corr(returns[benchmark_symbol])
    st.metric(f"Corrélation des rendements avec {benchmark_symbol}", f"{correlation:.2f}")
    st.caption(
        f"Rendements calculés sur le calendrier de séances ({calendar_source}) : seules les séances où les deux "
        f"instruments ont coté ce jour-là et la séance précédente sont gardées · n = {len(returns):,} "
        f"sur {max(len(sessions) - 1, 0):,} séances · {returns.index.min():%Y-%m-%d} → {returns.index.max():%Y-%m-%d}."
    )


if __name__ == "__main__":
    main()
