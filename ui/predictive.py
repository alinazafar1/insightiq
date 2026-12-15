"""Predictive Analytics page: revenue forecast and late-delivery risk.

Both models learn from the local analytics database and are compared with simple
baselines. Every number on this page comes from those tests, and the limits of
each model are shown next to its results.
"""

import streamlit as st

import config
from src.predictive.forecasting import ForecastResult, forecast_revenue
from src.predictive.late_delivery import TOP_SHARE, LateDeliveryResult, ModelDataError, load_orders, train_and_evaluate
from src.predictive.monthly_data import ForecastDataError, load_monthly_revenue
from ui.charts import forecast_chart, signals_chart


@st.cache_data(show_spinner="Backtesting forecast models...")
def cached_forecast(db_version: float) -> ForecastResult:
    """Re-run only when the database file changes (`db_version` = its modified time)."""
    return forecast_revenue(load_monthly_revenue())


@st.cache_resource(show_spinner="Training the late-delivery model...")
def cached_late_model(db_version: float) -> LateDeliveryResult:
    """cache_resource: the trained model is kept in memory as is, not copied on every rerun."""
    return train_and_evaluate(load_orders())


def money(value: float) -> str:
    return f"{value:,.0f}"


def render_limits(notes: tuple[str, ...]) -> None:
    """All limits in one box, so they are read together and do not drown the results."""
    st.warning("**Limits of this result**\n\n" + "\n".join(f"- {note}" for note in notes), icon=":material/warning:")


def render_forecast(db_version: float) -> None:
    try:
        result = cached_forecast(db_version)
    except ForecastDataError as problem:
        st.warning(f"No forecast: {problem}")
        return

    best = result.scores.set_index("model").loc[result.chosen]
    first, last = result.history.index[0], result.history.index[-1]
    c1, c2, c3 = st.columns(3)
    c1.metric("Method used", result.chosen.split(" (")[0], help=result.chosen)
    c2.metric("Typical error in backtests", f"{best['average_pct_error']:.1f}%")
    c3.metric(
        "History used",
        f"{len(result.history)} months",
        f"{first:%b %Y} to {last:%b %Y}",
        delta_color="off",
        delta_arrow="off",
    )

    if not result.beats_baseline:
        st.info(
            "**No model beat the simple baseline** (next month = last month), so the baseline is shown. "
            "A more complex model that tests worse would only look smarter, not be more accurate."
        )
    st.plotly_chart(forecast_chart(result.history, result.forecast, "Monthly revenue and forecast"), width="stretch")

    with st.container(border=True):
        st.markdown("**Forecast** (shaded band = where 8 of 10 past forecasts landed)")
        for row in result.forecast.itertuples():
            st.markdown(
                f"- **{row.month:%b %Y}:** about {money(row.forecast)} (likely {money(row.low)} to {money(row.high)})"
            )

    render_limits(result.notes)
    if result.left_out:
        st.caption("Left out as probably incomplete: " + ", ".join(result.left_out) + ".")

    with st.expander("How the methods compared (lower error is better)"):
        table = result.scores.rename(columns={"average_error": "average error", "average_pct_error": "average % error"})
        st.dataframe(table.round(2), hide_index=True, width="stretch")
        st.caption(
            f"Each method was tested {result.backtest_points} times: trained on the months up to a point, "
            "then asked to forecast the next months, which it had not seen."
        )


def render_late_delivery(db_version: float) -> None:
    try:
        r = cached_late_model(db_version)
    except ModelDataError as problem:
        st.warning(f"No model: {problem}")
        return

    top = f"{TOP_SHARE:.0%}"
    c1, c2, c3, c4 = st.columns(4)
    plain_delta = dict(delta_color="off", delta_arrow="off")
    c1.metric(
        f"Late among riskiest {top}", f"{r.top_precision:.1%}", f"random pick: {r.late_rate_test:.1%}", **plain_delta
    )
    c2.metric("Better than random", f"{r.lift:.1f}x")
    c3.metric("Late orders caught", f"{r.top_recall:.1%}", f"by checking {top} of orders", **plain_delta)
    c4.metric("Ranking quality (AUC)", f"{r.auc:.2f}", "0.50 = random", **plain_delta)

    with st.container(border=True):
        st.markdown("**What this means**")
        st.markdown(
            f"- If the team checks the riskiest {top} of new orders, about **{r.top_precision:.0%}** of them "
            f"will really be late, against {r.late_rate_test:.1%} for a random {top}.\n"
            f"- Most flagged orders (**{1 - r.top_precision:.0%}**) will still arrive on time: use the score to "
            "decide what to check first, not to promise a customer that an order will be late.\n"
            f'- "Everything is on time" is {r.always_on_time_accuracy:.1%} accurate here but catches no late '
            "orders, which is why accuracy is not the measure used."
        )

    st.plotly_chart(signals_chart(r.strongest_signals, "What the model relies on most"), width="stretch")

    render_limits(r.notes)
    st.caption(
        f"Trained on {r.train_orders:,} older orders (late rate {r.late_rate_train:.1%}); "
        f"tested on {r.test_orders:,} newer orders from {r.test_period} (late rate {r.late_rate_test:.1%})."
    )


st.title("Predictive Analytics")
st.caption(
    "Forecasts and risk scores learned from past orders. Each model is tested on data it has not seen "
    "and compared with a simple baseline; its limits are listed with the results."
)

if not config.ANALYTICS_DB_PATH.is_file():
    st.warning("The analytics database has not been built yet. Run this once in the terminal:")
    st.code("python -m src.analytics.database", language="bash")
    st.stop()

version = config.ANALYTICS_DB_PATH.stat().st_mtime
forecast_tab, late_tab = st.tabs(["Revenue forecast", "Late-delivery risk"])
with forecast_tab:
    render_forecast(version)
with late_tab:
    render_late_delivery(version)
