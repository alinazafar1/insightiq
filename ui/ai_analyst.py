"""AI Analyst page: ask a business question in plain English, get a checked answer.

Flow: question -> plan_question() -> run_query() (validates first) -> table + chart.
Everything runs locally; no AI service or API key is needed.
"""

from datetime import datetime

import pandas as pd
import streamlit as st

import config
from src.analytics.insights import Insight, generate_insights
from src.analytics.nl_to_sql import EXAMPLE_QUESTIONS, NoMatch, SqlPlan, plan_question
from src.analytics.query_runner import QueryExecutionError, QueryResult, run_query
from src.analytics.sql_validator import UnsafeQueryError
from ui.charts import build_chart

HISTORY_LIMIT = 20


@st.cache_data(show_spinner="Running query...")
def cached_run(sql: str, db_version: float) -> QueryResult:
    """Same SQL on the same database file -> reuse the answer.

    `db_version` (the file's modified time) makes the cache refresh after a rebuild.
    """
    return run_query(sql)


def use_example() -> None:
    choice = st.session_state.get("example_choice")
    if choice:
        st.session_state["question"] = choice


def format_number(value) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.2f}"
    return str(value)


def remember(question: str, plan: SqlPlan, result: QueryResult) -> None:
    history = st.session_state.setdefault("analysis_history", [])
    if history and history[0]["question"] == question:
        return  # the page re-ran (e.g. a button click); not a new question
    history.insert(0, {
        "time": datetime.now().strftime("%H:%M:%S"),
        "question": question,
        "understood_as": plan.title,
        "rows": len(result.df),
        "sql": result.sql,
    })
    del history[HISTORY_LIMIT:]


INSIGHT_ICONS = {"trend": "📈", "ranking": "🏆", "distribution": "📊"}


def render_insights(insights: list[Insight]) -> None:
    findings = [i for i in insights if i.kind != "caution"]
    cautions = [i for i in insights if i.kind == "caution"]
    if findings:
        with st.container(border=True):
            st.markdown("**Key findings** (calculated from the result below)")
            for insight in findings:
                st.markdown(f"{INSIGHT_ICONS.get(insight.kind, '•')} {insight.text}")
    for caution in cautions:
        st.warning(caution.text, icon="⚠️")


def render_answer(plan: SqlPlan, result: QueryResult) -> None:
    st.subheader(f"Understood as: {plan.title}")
    st.caption(f"How: {plan.explanation}")
    if plan.assumptions:
        st.info("**Assumptions**\n\n" + "\n".join(f"- {a}" for a in plan.assumptions))

    df = result.df
    if df.empty:
        st.warning("The query ran, but no rows matched. Nothing to show.")
        return
    if len(df) == 1 and len(df.columns) <= 4:
        for column, (name, value) in zip(st.columns(len(df.columns)), df.iloc[0].items()):
            column.metric(name.replace("_", " ").title(), format_number(value))
    else:
        figure = build_chart(plan.chart, df, plan.title)
        if figure is not None:
            st.plotly_chart(figure, width="stretch")
    render_insights(generate_insights(plan, df))
    if len(df) > 1 or len(df.columns) > 4:
        st.dataframe(df, hide_index=True, width="stretch")

    if result.truncated:
        st.warning(f"Only the first {len(df):,} rows are shown (row limit).")
    with st.expander("SQL that ran (checked by the validator)"):
        st.code(result.sql, language="sql")
        st.caption(f"Ran in {result.elapsed_seconds:.2f}s on the read-only analytics database.")


def render_custom_sql() -> None:
    with st.expander("Advanced: write your own SQL (read-only, checked before it runs)"):
        sql = st.text_area("SQL", placeholder="SELECT order_status, COUNT(*) AS orders FROM orders GROUP BY 1", height=120)
        if st.button("Run SQL") and sql.strip():
            try:
                result = run_query(sql)
            except UnsafeQueryError as reason:
                st.error(f"Blocked by the validator: {reason}")
            except QueryExecutionError as problem:
                st.error(str(problem))
            else:
                st.dataframe(result.df, hide_index=True, width="stretch")
                if result.truncated:
                    st.warning(f"Only the first {len(result.df):,} rows are shown (row limit).")


st.title("🤖 AI Analyst")
st.caption(
    "Ask a business question about the Olist e-commerce data. Answers come from checked, "
    "read-only SQL, and every assumption is shown. Runs fully offline; no API key needed."
)

if not config.ANALYTICS_DB_PATH.is_file():
    st.warning("The analytics database has not been built yet. Run this once in the terminal:")
    st.code("python -m src.analytics.database", language="bash")
    st.stop()

st.pills("Try an example", EXAMPLE_QUESTIONS, key="example_choice", on_change=use_example)
question = st.text_input("Your question", key="question", placeholder="e.g. Which states have the most customers?")

if question.strip():
    plan = plan_question(question)
    if isinstance(plan, NoMatch):
        st.warning(plan.message)
        st.markdown("\n".join(f"- {example}" for example in plan.suggestions))
    else:
        try:
            result = cached_run(plan.sql, config.ANALYTICS_DB_PATH.stat().st_mtime)
        except (UnsafeQueryError, QueryExecutionError) as problem:
            st.error(f"Could not answer: {problem}")
        else:
            render_answer(plan, result)
            remember(question, plan, result)

render_custom_sql()

history = st.session_state.get("analysis_history", [])
if history:
    with st.expander(f"Recent questions this session ({len(history)})"):
        st.dataframe(pd.DataFrame(history).drop(columns="sql"), hide_index=True, width="stretch")