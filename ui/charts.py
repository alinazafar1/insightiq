"""Chart building shared by the UI pages (AI Analyst now, Dashboards later).

One place decides colours, labels and number formats, so every chart in
InsightIQ looks the same and matches the dark navy theme.
"""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from src.analytics.nl_to_sql import ChartHint

PRIMARY = "#4F8BF9"
TEXT = "#E6EDF7"
GRID = "rgba(230, 237, 247, 0.08)"
HORIZONTAL_LABEL_LENGTH = 12  # longer category names read better on a horizontal bar chart
HORIZONTAL_MIN_ROWS = 8


def axis_title(column: str) -> str:
    return column.replace("_", " ").capitalize()


def _style(fig: go.Figure, title: str, height: int) -> go.Figure:
    fig.update_layout(
        title=title,
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color=TEXT),
        height=height,
        margin=dict(l=10, r=10, t=50, b=10),
        separators=".,",  # 1,234.56
    )
    fig.update_xaxes(gridcolor=GRID)
    fig.update_yaxes(gridcolor=GRID)
    return fig


def build_chart(hint: ChartHint, df: pd.DataFrame, title: str) -> go.Figure | None:
    """Return a styled figure, or None when a chart would not help (table answers, one row)."""
    if hint.kind == "table" or hint.x not in df.columns or hint.y not in df.columns or len(df) < 2:
        return None
    x_title, y_title = axis_title(hint.x), axis_title(hint.y)

    if hint.kind == "line":
        fig = px.line(df, x=hint.x, y=hint.y, markers=True, labels={hint.x: x_title, hint.y: y_title})
        fig.update_traces(line_color=PRIMARY, hovertemplate=f"%{{x}}<br>{y_title}: %{{y:,.2f}}<extra></extra>")
        fig.update_yaxes(rangemode="tozero")
        return _style(fig, title, 380)

    labels = df[hint.x].astype(str)
    horizontal = labels.str.len().max() > HORIZONTAL_LABEL_LENGTH or len(df) >= HORIZONTAL_MIN_ROWS
    data = df.assign(**{hint.x: labels})
    if horizontal:
        # Biggest bar on top: plotly draws the first row at the bottom, so sort ascending.
        data = data.sort_values(hint.y)
        fig = px.bar(data, x=hint.y, y=hint.x, orientation="h", labels={hint.x: x_title, hint.y: y_title})
        fig.update_traces(hovertemplate=f"%{{y}}<br>{y_title}: %{{x:,.2f}}<extra></extra>")
        height = max(320, 34 * len(data) + 90)
    else:
        fig = px.bar(data, x=hint.x, y=hint.y, labels={hint.x: x_title, hint.y: y_title})
        fig.update_traces(hovertemplate=f"%{{x}}<br>{y_title}: %{{y:,.2f}}<extra></extra>")
        fig.update_xaxes(type="category")
        height = 380
    fig.update_traces(marker_color=PRIMARY)
    return _style(fig, title, height)