"""AI Analyst page: ask a business question in plain English, get a checked answer.

Flow: question -> answer_question() (rules first, optional AI model second)
-> run_query() (validates first) -> chart, findings, table.
Works fully offline; an AI model is only used if one is set up in .env.
"""

from datetime import datetime

import pandas as pd
import streamlit as st

import config
from src.analytics.history import save_entry
from src.analytics.insights import Insight, generate_insights
from src.analytics.kpis import partial_year_note
from src.analytics.llm_sql import Answer, answer_question
from src.analytics.nl_to_sql import EXAMPLE_QUESTIONS, NoMatch, SqlPlan, extract_params
from src.analytics.query_runner import QueryExecutionError, QueryResult, run_query
from src.analytics.sql_validator import UnsafeQueryError
from src.llm.provider import LLMProvider, get_provider
from ui.charts import build_chart
from ui.history_store import history_db_path
from ui.safe_text import plain

HISTORY_LIMIT = 20


@st.cache_data(show_spinner="Running query...")
def cached_run(sql: str, db_version: float) -> QueryResult:
    """Same SQL on the same database file -> reuse the answer.

    `db_version` (the file's modified time) makes the cache refresh after a rebuild.
    """
    return run_query(sql)


@st.cache_data(show_spinner="Thinking...", ttl=3600, max_entries=200)
def cached_answer(question: str, ai_settings: str, _provider: LLMProvider | None, ai_off_reason: str) -> Answer:
    """Ask once per question: Streamlit re-runs the page on every click, and each
    AI call costs time and free-tier quota. `_provider` (leading underscore) is not
    part of the cache key; `ai_settings` is, so changing the model asks again."""
    return answer_question(question, _provider, ai_off_reason)


SOURCE_LABELS = {
    "rules": "Answered by: built-in rules (hand-written, tested SQL)",
    "llm": "Answered by: AI model (SQL checked by the validator)",
}


def use_example() -> None:
    choice = st.session_state.get("example_choice")
    if choice:
        st.session_state["question"] = choice


def format_number(value) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.2f}"
    return str(value)


def remember(question: str, plan: SqlPlan, result: QueryResult, source: str) -> None:
    history = st.session_state.setdefault("analysis_history", [])
    if history and history[0]["question"] == question:
        return  # the page re-ran (e.g. a button click); not a new question
    history.insert(
        0,
        {
            "time": datetime.now().strftime("%H:%M:%S"),
            "question": question,
            "understood_as": plan.title,
            "answered_by": source,
            "rows": len(result.df),
            "sql": result.sql,
        },
    )
    del history[HISTORY_LIMIT:]
    save_entry(question, plan.title, source, len(result.df), result.sql, db_path=history_db_path())


INSIGHT_ICONS = {"trend": "•", "ranking": "•", "distribution": "•"}


def render_insights(insights: list[Insight]) -> None:
    findings = [i for i in insights if i.kind != "caution"]
    cautions = [i for i in insights if i.kind == "caution"]
    if findings:
        with st.container(border=True):
            st.markdown("**Key findings** (calculated from the result below)")
            for insight in findings:
                st.markdown(f"{INSIGHT_ICONS.get(insight.kind, '•')} {plain(insight.text)}")
    for caution in cautions:
        st.warning(plain(caution.text), icon=":material/warning:")


def render_answer(plan: SqlPlan, result: QueryResult, source: str) -> None:
    st.subheader(f"Understood as: {plain(plan.title)}")
    st.caption(f"{SOURCE_LABELS[source]} · How: {plain(plan.explanation)}")
    if plan.assumptions:
        st.info("**Assumptions**\n\n" + "\n".join(f"- {plain(a)}" for a in plan.assumptions))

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
        sql = st.text_area(
            "SQL", placeholder="SELECT order_status, COUNT(*) AS orders FROM orders GROUP BY 1", height=120
        )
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


st.title("AI Analyst")
st.caption(
    "Ask a business question about the Olist e-commerce data. Answers come from checked, "
    "read-only SQL, and every assumption is shown. Works without an API key."
)
provider, ai_status = get_provider()
if ai_status.enabled:
    st.caption(f"AI model on: {ai_status.reason} Used only for questions the built-in rules can't answer.")
else:
    st.caption("AI model off: built-in rules only. To add one, see .env.example.")

if not config.ANALYTICS_DB_PATH.is_file():
    st.warning("The analytics database has not been built yet. Run this once in the terminal:")
    st.code("python -m src.analytics.database", language="bash")
    st.stop()

st.pills("Try an example", EXAMPLE_QUESTIONS, key="example_choice", on_change=use_example)
question = st.text_input("Your question", key="question", placeholder="e.g. Which states have the most customers?")

if question.strip():
    ai_settings = f"{config.LLM_BASE_URL}|{config.LLM_MODEL}" if ai_status.enabled else "off"
    answer = cached_answer(question, ai_settings, provider, ai_status.reason)
    plan = answer.plan
    if isinstance(plan, NoMatch):
        st.warning(plain(plan.message))
        if answer.note and ai_status.enabled:
            st.caption(f"Why the AI model did not answer: {plain(answer.note)}")
        st.markdown("\n".join(f"- {example}" for example in plan.suggestions))
    else:
        try:
            result = cached_run(plan.sql, config.ANALYTICS_DB_PATH.stat().st_mtime)
        except (UnsafeQueryError, QueryExecutionError) as problem:
            st.error(f"Could not answer: {problem}")
        else:
            # The year comes from the question, so this works for rule and AI answers alike.
            note = partial_year_note(extract_params(question).year)
            if note:
                st.warning(note, icon=":material/warning:")
            render_answer(plan, result, answer.source)
            remember(question, plan, result, answer.source)

render_custom_sql()

history = st.session_state.get("analysis_history", [])
if history:
    with st.expander(f"Recent questions this session ({len(history)})"):
        st.dataframe(pd.DataFrame(history).drop(columns="sql"), hide_index=True, width="stretch")
