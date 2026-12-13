"""InsightIQ - Streamlit entry point and navigation.

This file only sets up the page and the navigation menu. Each page lives in
ui/, and all data logic lives in src/, so the UI can later be replaced
(e.g. by React + FastAPI) without rewriting the analytics.
"""

import logging

import streamlit as st

import config
from src.analytics.demo_data import ensure_analytics_database

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

st.set_page_config(page_title="InsightIQ", page_icon="📊", layout="wide")


@st.cache_resource(show_spinner="Preparing the demo database (first start only)...")
def database_is_demo() -> bool:
    """Runs once per server: builds the synthetic demo database if no database exists."""
    return ensure_analytics_database(config.ANALYTICS_DB_PATH)


is_demo = database_is_demo()

pages = [
    st.Page("ui/overview.py", title="Overview", icon="📊", default=True),
    st.Page("ui/workspace.py", title="Data Workspace", icon="📁"),
    st.Page("ui/data_quality.py", title="Data Quality", icon="🩺"),
    st.Page("ui/cleaning.py", title="Data Cleaning", icon="🧹"),
    st.Page("ui/ai_analyst.py", title="AI Analyst", icon="🤖"),
    st.Page("ui/history.py", title="Analysis History", icon="🕘"),
    st.Page("ui/predictive.py", title="Predictive Analytics", icon="🔮"),
]

with st.sidebar:
    st.markdown("## 📊 InsightIQ")
    st.caption("AI Data Analyst & BI Platform")
    if is_demo:
        st.warning(
            "**Demo data.** The orders here are synthetic: made up in the shape of the Olist dataset "
            "so the app can be tried online. The numbers are not real business results."
        )

st.navigation(pages).run()
