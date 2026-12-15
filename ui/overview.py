"""Overview dashboard: headline KPIs and the main charts, for all years or one year.

Every number comes from the same checked, read-only SQL as the AI Analyst, so the
two pages always agree. Partly covered years are flagged before anyone compares them.
"""

import pandas as pd
import streamlit as st

import config
from src.analytics.insights import generate_insights
from src.analytics.kpis import Coverage, Kpi, calculate_kpis, dashboard_plans, data_coverage, format_kpi
from src.analytics.nl_to_sql import SqlPlan
from src.analytics.query_runner import run_query
from src.analytics.report import build_overview_report, report_file_name
from ui.charts import build_chart
from ui.safe_text import plain

PERIODS = {"All years": None, "2016": 2016, "2017": 2017, "2018": 2018}


@st.cache_data(show_spinner="Calculating KPIs...")
def cached_kpis(year: int | None, db_version: float) -> tuple[list[Kpi], Coverage]:
    return calculate_kpis(year), data_coverage(year)


@st.cache_data(show_spinner="Loading chart...")
def cached_rows(sql: str, db_version: float) -> pd.DataFrame:
    return run_query(sql).df


def render_kpis(kpis: list[Kpi]) -> None:
    for row in (kpis[:3], kpis[3:]):
        for column, kpi in zip(st.columns(3), row):
            with column.container(border=True):
                st.metric(kpi.label, format_kpi(kpi), help=kpi.definition)


def render_chart(plan: SqlPlan, db_version: float) -> None:
    df = cached_rows(plan.sql, db_version)
    with st.container(border=True):
        figure = build_chart(plan.chart, df, plan.title)
        if figure is None:
            st.markdown(f"**{plan.title}**")
            st.caption("Not enough data in this period to draw a chart.")
            return
        st.plotly_chart(figure, width="stretch")
        cautions = [i.text for i in generate_insights(plan, df) if i.kind == "caution"]
        for caution in cautions:
            st.caption(f"Note: {plain(caution)}")


st.title("Overview")
st.caption(
    "Headline numbers and main charts for the Olist marketplace. Hover over the ? icons to see exactly what each "
    "number counts. Every figure comes from the same checked SQL as the AI Analyst."
)

if not config.ANALYTICS_DB_PATH.is_file():
    st.warning("The analytics database has not been built yet. Run this once in the terminal:")
    st.code("python -m src.analytics.database", language="bash")
    st.stop()

version = config.ANALYTICS_DB_PATH.stat().st_mtime
choice = st.segmented_control("Period", list(PERIODS), default="All years") or "All years"
year = PERIODS[choice]
kpis, coverage = cached_kpis(year, version)

if coverage.months_with_orders == 0:
    st.warning(f"There are no orders in {choice}.")
    st.stop()
st.caption(
    f"Orders from {coverage.first_month} to {coverage.last_month} ({coverage.months_with_orders} months with orders)."
)
if year is not None and coverage.months_with_orders < 12:
    st.warning(
        f"{choice} is only partly covered ({coverage.months_with_orders} months with orders), so its totals are "
        "not a full year. Compare it with other years with care.",
        icon=":material/warning:",
    )

render_kpis(kpis)

plans = dashboard_plans(year)
st.subheader("Main charts")
render_chart(plans[0], version)  # the trend gets the full width
left, right = st.columns(2)
with left:
    render_chart(plans[1], version)
    render_chart(plans[3], version)
with right:
    render_chart(plans[2], version)

st.page_link("ui/ai_analyst.py", label="Ask a follow-up question on the AI Analyst page", icon=":material/query_stats:")

st.divider()
st.download_button(
    "Download this overview as a report",
    data=lambda: build_overview_report(year),  # built only when the button is clicked
    file_name=report_file_name(year),
    mime="text/markdown",
    icon=":material/download:",
    on_click="ignore",
    help="A Markdown file with the KPIs and their definitions, the chart data and the SQL behind every number.",
)
