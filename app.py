"""InsightIQ - Streamlit entry point and navigation.

This file only sets up the page and the navigation menu. Each page lives in
ui/, and all data logic lives in src/, so the UI can later be replaced
(e.g. by React + FastAPI) without rewriting the analytics.
"""

import logging

import streamlit as st

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

st.set_page_config(page_title="InsightIQ", page_icon="📊", layout="wide")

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

st.navigation(pages).run()
