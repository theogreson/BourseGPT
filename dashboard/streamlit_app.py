from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from app.data.calendar import reference_calendar
from app.data.normalization import load_market_csv
from app.data.validation import validate_market_data
from app.risk.metrics import bollinger_bands, daily_returns, summarize_risk


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"
MASI_FILE = DATA_DIR / "index" / "MASI.csv"
# Interim: list every downloaded stock; TODO block 4 replaces this with the manifest-driven picker.
TRADINGVIEW_FILES = sorted(
    path for path in (DATA_DIR / "stock").glob("*.csv") if not path.name.startswith("_")
)


@st.cache_data(show_spinner=False)
def _calendar() -> pd.DatetimeIndex | None:
    return reference_calendar(MASI_FILE)


@st.cache_data(show_spinner=False)
def load_instrument(path_string: str, symbol: str) -> tuple[pd.DataFrame, object]:
    data = load_market_csv(path_string, symbol=symbol, source="TradingView")
    report = validate_market_data(data, calendar=_calendar())
    return data, report


def main() -> None:
    st.set_page_config(
        page_title="BourseGPT - Market Risk",
        page_icon="📈",
        layout="wide",
    )
    st.title("BourseGPT & Market Risk Agent")
    st.caption(
        "Analyse historique quotidienne de la Bourse de Casablanca — outil pédagogique, "
        "pas un conseil d'investissement."
    )

    if not MASI_FILE.is_file() or not TRADINGVIEW_FILES:
        st.error(
            "Aucune donnée dans `data/`. Lancez `python -m app.data.tradingview --type Index` "
            "puis `--type Stock --out data/stock`."
        )
        return

    symbols = [path.stem.upper() for path in TRADINGVIEW_FILES]
    symbol = st.sidebar.selectbox("Instrument", symbols, index=symbols.index("ATW") if "ATW" in symbols else 0)
    selected_path = TRADINGVIEW_FILES[symbols.index(symbol)]
    data, report = load_instrument(str(selected_path), symbol)
    masi, masi_report = load_instrument(str(MASI_FILE), "MASI")

    st.sidebar.markdown("### Période")
    min_date = data.index.min().date()
    max_date = data.index.max().date()
    start_date, end_date = st.sidebar.slider(
        "Dates",
        min_value=min_date,
        max_value=max_date,
        value=(min_date, max_date),
        format="DD/MM/YYYY",
    )
    window = st.sidebar.slider("Fenêtre Bollinger (jours)", 5, 100, 20)
    confidence = st.sidebar.selectbox("Niveau de VaR", (0.95, 0.99), format_func=lambda value: f"{value:.0%}")

    filtered = data.loc[str(start_date) : str(end_date)]
    if len(filtered) < 3:
        st.warning("La période sélectionnée contient trop peu d'observations pour calculer le risque.")
        return
    window_report = validate_market_data(filtered, calendar=_calendar())
    risk = summarize_risk(filtered["close"], liquidity_status=window_report.liquidity_status)
    returns = daily_returns(filtered["close"])
    bands = bollinger_bands(filtered["close"], window=window)

    _display_quality(report, masi_report, filtered, selected_path)
    _display_metrics(risk, confidence)
    _display_price_chart(filtered, bands, symbol, window)
    _display_returns_chart(returns, symbol)
    _display_comparison(filtered, masi, symbol)


def _display_quality(report: object, masi_report: object, data: pd.DataFrame, path: Path) -> None:
    with st.expander("Qualité et provenance des données", expanded=False):
        st.write(
            {
                "source_action": "TradingView CSV",
                "fichier_action": path.name,
                "dernière_observation_action": data.index.max().strftime("%Y-%m-%d"),
                "observations_action": len(data),
                "couverture_calendrier": f"{report.coverage:.0%} ({report.missing_days} séances manquantes, {report.calendar_source})",
                "liquidité": report.liquidity_status,
                "rendements_nuls": f"{report.zero_return_share:.0%}",
                "validation_action": "valide" if report.is_valid else "échec",
                "validation_MASI": "valide" if masi_report.is_valid else "échec",
            }
        )
        for warning in (*report.warnings, *masi_report.warnings):
            st.warning(warning)
        if not report.is_valid or not masi_report.is_valid:
            st.error("Les métriques doivent être interprétées avec prudence : une validation a échoué.")


def _display_metrics(risk: object, confidence: float) -> None:
    if risk.status == "UNAVAILABLE":
        st.error("Métriques de risque indisponibles : " + " ".join(risk.reasons))
        st.caption(f"{risk.observations:,} rendements observés du {risk.window_start} au {risk.window_end}.")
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
    st.caption(
        f"Fenêtre {risk.window_start} → {risk.window_end} · rendements {risk.return_convention}s · "
        f"horizon {risk.horizon_days} jour · VaR historique : {risk.historical_var_method} · "
        f"VaR paramétrique : {risk.parametric_var_method} · annualisation √{risk.annualization} · "
        f"liquidité {risk.liquidity_status}"
    )


def _display_price_chart(data: pd.DataFrame, bands: pd.DataFrame, symbol: str, window: int) -> None:
    figure = go.Figure()
    figure.add_trace(go.Scatter(x=data.index, y=data["close"], name="Clôture", mode="lines"))
    figure.add_trace(go.Scatter(x=bands.index, y=bands["upper"], name=f"Bande haute ({window})", mode="lines"))
    figure.add_trace(go.Scatter(x=bands.index, y=bands["middle"], name="Moyenne", mode="lines"))
    figure.add_trace(go.Scatter(x=bands.index, y=bands["lower"], name=f"Bande basse ({window})", mode="lines"))
    figure.update_layout(title=f"{symbol} — cours et bandes de Bollinger", yaxis_title="Prix", hovermode="x unified")
    st.plotly_chart(figure, use_container_width=True)


def _display_returns_chart(returns: pd.Series, symbol: str) -> None:
    figure = go.Figure(go.Bar(x=returns.index, y=returns, name="Rendement quotidien"))
    figure.update_layout(title=f"{symbol} — rendements quotidiens", yaxis_title="Rendement", hovermode="x unified")
    st.plotly_chart(figure, use_container_width=True)


def _display_comparison(data: pd.DataFrame, masi: pd.DataFrame, symbol: str) -> None:
    aligned = pd.concat(
        [data["close"].rename(symbol), masi["close"].rename("MASI")],
        axis=1,
        join="inner",
    ).dropna()
    with st.container():
        st.subheader(f"{symbol} vs MASI")
        if len(aligned) < 2:
            st.info("Pas assez de dates communes pour comparer cet instrument au MASI.")
            return
        indexed = aligned / aligned.iloc[0] * 100
        figure = go.Figure()
        for column in indexed.columns:
            figure.add_trace(go.Scatter(x=indexed.index, y=indexed[column], name=column, mode="lines"))
        figure.update_layout(
            title="Performance cumulée (base 100)",
            yaxis_title="Base 100",
            hovermode="x unified",
        )
        st.plotly_chart(figure, use_container_width=True)
        correlation = aligned.pct_change().dropna().corr().loc[symbol, "MASI"]
        st.metric("Corrélation des rendements avec le MASI", f"{correlation:.2f}")


if __name__ == "__main__":
    main()
