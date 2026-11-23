from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from app.data.calendar import rule_based_calendar
from app.data.catalog import CATALOG_COLUMNS
from app.data.store import MarketStore, get_store
from app.data.validation import ValidationReport, validate_market_data
from app.risk.backtest import METHODS, BacktestResult, backtest_close
from app.risk.portfolio import correlation_matrix, summarize_portfolio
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
STALE_AFTER_DAYS = 30  # calendar days behind the freshest series in data/
VIEWS = ("Instrument", "Portefeuille", "Corrélations et secteurs")
DEFAULT_PORTFOLIO = ("ATW", "IAM", "BCP", "MNG")
DEFAULT_CORRELATION = ("MASI", "ATW", "BCP", "BOA", "CIH", "IAM", "MNG", "LHM", "CSR", "TQM", "MSA", "HPS")
SERIES_COLORS = ("#2a78d6", "#eb6834")  # categorical slots 1-2: portfolio, benchmark
DIVERGING_SCALE = [[0.0, "#b8322a"], [0.25, "#e58a7e"], [0.5, "#f0efec"], [0.75, "#86b6ef"], [1.0, "#1c5cab"]]
BACKTEST_WINDOWS = (250, 500)
METHOD_LABELS = {"historical": "Historique", "parametric": "Paramétrique"}


@st.cache_resource
def _store() -> MarketStore:
    """CSV files in data/, or PostgreSQL when DATABASE_URL is set (see app.data.store)."""

    return get_store()


@st.cache_data(show_spinner=False, ttl=10)
def _version() -> str:
    """Changes whenever the data changes; part of every cache key so re-downloads/reloads show up.

    Cached for 10 s: one rerun asks for it once per instrument (up to ~120 times), and the
    check costs a file scan or a database query.
    """

    return _store().version()


@st.cache_data(show_spinner=False)
def _catalog(version: str) -> pd.DataFrame:
    catalog = _store().catalog()
    # A long-running server can keep an older app.data.catalog in memory; never crash on a missing column.
    for column in CATALOG_COLUMNS:
        if column not in catalog.columns:
            catalog[column] = pd.NA
    return catalog


@st.cache_data(show_spinner=False)
def _calendar(version: str) -> pd.DatetimeIndex | None:
    return _store().calendar()


def calendar() -> pd.DatetimeIndex | None:
    return _calendar(_version())


@st.cache_data(show_spinner=False)
def _load_instrument(symbol: str, version: str) -> tuple[pd.DataFrame, ValidationReport]:
    data = _store().load(symbol)
    report = validate_market_data(data, calendar=_calendar(version))
    return data, report


def load_instrument(symbol: str) -> tuple[pd.DataFrame, ValidationReport]:
    return _load_instrument(symbol, _version())


def main() -> None:
    st.set_page_config(page_title="BourseGPT - Market Risk", page_icon="📈", layout="wide")
    st.title("BourseGPT & Market Risk Agent")
    st.caption(
        "Analyse historique quotidienne de la Bourse de Casablanca — outil pédagogique, "
        "pas un conseil d'investissement."
    )

    try:
        catalog = _catalog(_version())
    except Exception as error:  # database down or unreachable: say so instead of a stack trace
        st.error(f"Source de données indisponible ({_store().name}) : {type(error).__name__}.")
        return
    if catalog.empty:
        if _store().name == "postgres":
            st.error("La base de données est vide. Chargez-la avec `python -m app.data.load_db`.")
        else:
            st.error(
                "Aucune donnée dans `data/`. Lancez `python -m app.data.tradingview --type Index` "
                "puis `--type Stock --out data/stock`."
            )
        return

    view = st.sidebar.radio("Vue", VIEWS, key="view")
    if view == "Portefeuille":
        _portfolio_view(catalog)
    elif view == "Corrélations et secteurs":
        _correlation_view(catalog)
    else:
        _instrument_view(catalog)


def _instrument_view(catalog: pd.DataFrame) -> None:
    instrument = _select_instrument(catalog)
    data, report = load_instrument(instrument["symbol"])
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
        _display_comparison(catalog, filtered, symbol, instrument.get("sector"))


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
        f"Dernière séance : **{report.last_date}**  \n"
        f"Devise : **{_value(instrument, 'currency', 'MAD')}**"
    )
    behind = _value(instrument, "days_behind", 0)
    if pd.notna(behind) and behind > STALE_AFTER_DAYS:
        st.sidebar.warning(
            f"Aucune cotation depuis {int(behind)} jours par rapport aux séries les plus récentes : "
            "série arrêtée, titre suspendu/radié ou très illiquide."
        )
    st.sidebar.caption("Liquidité et couverture sur tout l'historique ; les métriques utilisent la période choisie.")


def _value(row: pd.Series, column: str, default: object) -> object:
    value = row.get(column, default)
    return default if value is None or (not isinstance(value, str) and pd.isna(value)) else value


def _display_quality(instrument: pd.Series, report: ValidationReport, window_report: ValidationReport) -> None:
    with st.expander("Qualité et provenance des données", expanded=False):
        st.write(
            {
                "source": instrument["source"],
                "stockage": Path(instrument["path"]).name if _value(instrument, "path", None) else "base PostgreSQL",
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


def _display_comparison(catalog: pd.DataFrame, data: pd.DataFrame, symbol: str, sector: object = None) -> None:
    indices = catalog[(catalog["type"] == "Index") & (catalog["symbol"] != symbol)].reset_index(drop=True)
    st.subheader("Comparaison avec un indice")
    if indices.empty:
        st.info("Aucun indice disponible pour la comparaison.")
        return
    symbols = indices["symbol"].tolist()
    sector = sector if isinstance(sector, str) and sector in symbols else None
    default = sector or ("MASI" if "MASI" in symbols else symbols[0])
    position = st.selectbox(
        "Indice de référence",
        range(len(indices)),
        index=symbols.index(default),
        format_func=lambda i: _option_label(indices.iloc[i]) + (" (indice sectoriel)" if symbols[i] == sector else ""),
        key=f"benchmark_{symbol}",
    )
    benchmark_row = indices.iloc[position]
    benchmark_symbol = benchmark_row["symbol"]
    benchmark, _ = load_instrument(benchmark_symbol)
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


# --- multi-instrument views ---------------------------------------------------------------


def _sessions() -> pd.DatetimeIndex:
    sessions = calendar()
    return sessions if sessions is not None else rule_based_calendar("2000-01-01", pd.Timestamp.today())


def _liquidity_by_symbol(catalog: pd.DataFrame) -> dict[str, str]:
    """Full-history liquidity status of every instrument (each load is cached on the data version)."""

    return {row.symbol: load_instrument(row.symbol)[1].liquidity_status for row in catalog.itertuples()}


def _closes(catalog: pd.DataFrame, symbols) -> dict[str, pd.Series]:
    return {symbol: load_instrument(symbol)[0]["close"] for symbol in symbols}


def _label(catalog: pd.DataFrame, liquidity: dict[str, str]):
    names = dict(zip(catalog["symbol"], catalog["name"]))
    return lambda symbol: f"{symbol} — {names.get(symbol, symbol)} · {liquidity.get(symbol, '?')}"


def _portfolio_view(catalog: pd.DataFrame) -> None:
    st.subheader("Portefeuille à pondérations constantes")
    liquidity = _liquidity_by_symbol(catalog)
    stocks = catalog.loc[catalog["type"] == "Stock", "symbol"].tolist()
    chosen = st.sidebar.multiselect(
        "Composants (actions)",
        stocks,
        default=[s for s in DEFAULT_PORTFOLIO if s in stocks],
        format_func=_label(catalog, liquidity),
        key="portfolio_symbols",
    )
    if not chosen:
        st.info("Choisissez au moins une action dans la barre latérale.")
        return
    st.sidebar.markdown("### Pondérations")
    weights = {
        symbol: st.sidebar.number_input(
            symbol, min_value=0.0, max_value=1.0, value=1 / len(chosen), step=0.05, format="%.4f",
            key=f"weight_{symbol}_{len(chosen)}",
        )
        for symbol in chosen
    }
    total = sum(weights.values())
    st.sidebar.caption(f"Somme des poids : **{total:.4f}**")
    if abs(total - 1) > 1e-6:
        st.error(f"Les pondérations doivent sommer à 1 (somme actuelle {total:.4f}). Elles ne sont pas renormalisées automatiquement.")
        return

    closes = _closes(catalog, chosen)
    first = max(series.index.min() for series in closes.values()).date()
    last = min(series.index.max() for series in closes.values()).date()
    if first >= last:
        st.error("Les composants n'ont aucune période commune.")
        return
    start, end = st.sidebar.slider("Période", min_value=first, max_value=last, value=(first, last), format="DD/MM/YYYY")
    confidence = st.sidebar.selectbox("Niveau de VaR", (0.95, 0.99), format_func=lambda v: f"{v:.0%}", key="portfolio_conf")
    summary = summarize_portfolio(closes, weights, _sessions(), liquidity=liquidity, start=start, end=end)

    if summary.status == "UNAVAILABLE":
        st.error("Métriques du portefeuille indisponibles : " + " ".join(summary.reasons))
    else:
        if summary.status == "CAUTION":
            st.warning("À interpréter avec prudence : " + " ".join(summary.reasons))
        hist = summary.historical_var_95 if confidence == 0.95 else summary.historical_var_99
        param = summary.parametric_var_95 if confidence == 0.95 else summary.parametric_var_99
        columns = st.columns(6)
        columns[0].metric("Séances communes", f"{summary.observations:,}")
        columns[1].metric("Volatilité annualisée", f"{summary.annualized_volatility:.2%}")
        columns[2].metric(f"VaR historique {confidence:.0%}", f"{hist:.2%}")
        columns[3].metric(f"VaR paramétrique {confidence:.0%}", f"{param:.2%}")
        columns[4].metric("Maximum drawdown", f"{summary.maximum_drawdown:.2%}")
        columns[5].metric("Rendement cumulé", f"{summary.cumulative_return:.2%}")
    st.caption(
        f"Fenêtre {summary.window_start or '—'} → {summary.window_end or '—'} · n = {summary.observations:,} rendements "
        f"sur {summary.calendar_sessions:,} séances ({summary.dropped_sessions:,} écartées : un composant n'a pas coté "
        f"ce jour-là ou la veille) · rééquilibrage quotidien à poids constants · "
        + (f"historique le plus court : {summary.limiting_symbol} · " if summary.limiting_symbol else "")
        + f"VaR historique : {summary.historical_var_method} · VaR paramétrique : {summary.parametric_var_method}"
    )

    composition = pd.DataFrame(
        {
            "poids": [f"{w:.2%}" for w in weights.values()],
            "liquidité": [liquidity.get(s) for s in chosen],
            "début de l'historique": [closes[s].index.min().strftime("%Y-%m-%d") for s in chosen],
        },
        index=chosen,
    )
    st.dataframe(composition, width="stretch")

    if summary.observations < 2:
        return
    wealth = 100 * (1 + summary.returns).cumprod()
    figure = go.Figure()
    figure.add_trace(go.Scatter(x=wealth.index, y=wealth, name="Portefeuille", mode="lines",
                                line={"width": 2, "color": SERIES_COLORS[0]}))
    masi_row = catalog[catalog["symbol"] == "MASI"]
    if not masi_row.empty:
        masi = load_instrument("MASI")[0]["close"]
        before = masi[masi.index < wealth.index.min()]  # base 100 = close of the session before the first return
        if len(before):
            masi = masi.loc[wealth.index.min() : wealth.index.max()]
            figure.add_trace(go.Scatter(x=masi.index, y=100 * masi / before.iloc[-1], name="MASI", mode="lines",
                                        line={"width": 2, "color": SERIES_COLORS[1]}))
    figure.update_layout(title="Valeur du portefeuille (base 100) vs MASI", yaxis_title="Base 100", hovermode="x unified")
    st.plotly_chart(figure, width="stretch")
    st.caption(
        "Le portefeuille ne compose que les séances communes ; les mouvements des séances écartées n'y figurent pas. "
        "Le MASI est affiché sur ses propres séances."
    )


def _correlation_view(catalog: pd.DataFrame) -> None:
    liquidity = _liquidity_by_symbol(catalog)
    liquid = [s for s in catalog["symbol"] if liquidity.get(s) == "LIQUID"]
    st.subheader("Matrice de corrélation (instruments LIQUID)")
    chosen = st.sidebar.multiselect(
        "Instruments (LIQUID uniquement)",
        liquid,
        default=[s for s in DEFAULT_CORRELATION if s in liquid],
        format_func=_label(catalog, liquidity),
        key="correlation_symbols",
    )
    sessions = _sessions()
    first, last = sessions.min().date(), sessions.max().date()
    start, end = st.sidebar.slider("Période", min_value=first, max_value=last, value=(first, last), format="DD/MM/YYYY",
                                   key="correlation_period")
    excluded = len(catalog) - len(liquid)
    st.caption(f"{excluded} instruments non LIQUID sont exclus : leurs rendements entre observations ne sont pas quotidiens.")
    if len(chosen) < 2:
        st.info("Choisissez au moins deux instruments.")
    else:
        try:
            result = correlation_matrix(_closes(catalog, chosen), sessions, liquidity=liquidity, start=start, end=end)
        except ValueError as error:
            st.info(f"Matrice non calculable : {error}")
        else:
            matrix = result.matrix
            figure = go.Figure(
                go.Heatmap(
                    z=matrix.to_numpy(), x=matrix.columns, y=matrix.index, zmin=-1, zmax=1, zmid=0,
                    colorscale=DIVERGING_SCALE, texttemplate="%{z:.2f}", xgap=2, ygap=2,
                    hovertemplate="%{y} / %{x} : %{z:.2f}<extra></extra>", colorbar={"title": "ρ"},
                )
            )
            figure.update_layout(height=max(360, 34 * len(matrix) + 120), yaxis={"autorange": "reversed"})
            st.plotly_chart(figure, width="stretch")
            st.caption(
                f"Mêmes séances pour toutes les paires : {result.window_start} → {result.window_end}, "
                f"n = {result.observations:,} rendements quotidiens (séances où tous les instruments ont coté ce jour-là "
                f"et la veille)"
                + (f" · début limité par {result.limiting_symbol}" if result.limiting_symbol else "")
                + ". Retirer un instrument récent allonge la période commune."
            )

    st.subheader("Actions vs indice sectoriel")
    table = _sector_table(catalog)
    if table.empty:
        st.info("Aucune action n'a de secteur dans `data/info.csv`.")
        return
    st.dataframe(
        table,
        width="stretch",
        hide_index=True,
        column_config={
            "ρ secteur": st.column_config.NumberColumn(format="%.2f"),
            "ρ MASI": st.column_config.NumberColumn(format="%.2f"),
            "ρ secteur − ρ MASI": st.column_config.NumberColumn(format="%+.2f"),
        },
    )
    st.caption(
        "Corrélation des rendements quotidiens sur tout l'historique commun (calendrier MASI, séances où les deux "
        f"ont coté ce jour-là et la veille, minimum {MIN_SECTOR_RETURNS} séances). Non calculée pour les actions "
        "ILLIQUID / INSUFFICIENT. Le secteur vient de la colonne `Sector` de `data/info.csv`."
    )


MIN_SECTOR_RETURNS = 60


def _sector_table(catalog: pd.DataFrame) -> pd.DataFrame:
    liquidity = _liquidity_by_symbol(catalog)
    rows = catalog.set_index("symbol")
    sessions = _sessions()
    masi = _closes(catalog, ["MASI"])["MASI"] if "MASI" in rows.index else None
    records = []
    for row in catalog[(catalog["type"] == "Stock") & catalog["sector"].notna()].itertuples():
        status = liquidity.get(row.symbol)
        record = {
            "action": row.symbol, "nom": row.name, "indice sectoriel": row.sector,
            "liquidité": status, "ρ secteur": None, "ρ MASI": None, "ρ secteur − ρ MASI": None, "n": None,
        }
        if status in {"LIQUID", "THIN"} and row.sector in rows.index:
            closes = _closes(catalog, [row.symbol, row.sector])
            if masi is not None:
                closes["MASI"] = masi
            returns = common_calendar_returns(closes, sessions)
            if len(returns) >= MIN_SECTOR_RETURNS:
                sector_corr = returns[row.symbol].corr(returns[row.sector])
                record["ρ secteur"] = sector_corr
                record["n"] = len(returns)
                if "MASI" in returns:
                    record["ρ MASI"] = returns[row.symbol].corr(returns["MASI"])
                    record["ρ secteur − ρ MASI"] = sector_corr - record["ρ MASI"]
        records.append(record)
    if not records:
        return pd.DataFrame()
    return pd.DataFrame(records).sort_values(["indice sectoriel", "action"], ignore_index=True)


if __name__ == "__main__":
    main()
