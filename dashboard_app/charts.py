"""Thin Plotly/Streamlit chart helpers — keep page code declarative."""

import pandas as pd
import plotly.express as px
import streamlit as st

# Brand-ish sequential palette reused across charts.
SEQ = px.colors.sequential.Blues


def kpi_row(metrics: list[tuple[str, str, str | None]]):
    """Render a row of st.metric cards. metrics = [(label, value, delta), ...]."""
    cols = st.columns(len(metrics))
    for col, (label, value, delta) in zip(cols, metrics):
        col.metric(label, value, delta)


def funnel_chart(df: pd.DataFrame, stage_col: str, value_col: str, title: str):
    d = df.sort_values(value_col, ascending=True)
    fig = px.funnel(d, x=value_col, y=stage_col, title=title)
    fig.update_layout(margin=dict(l=10, r=10, t=40, b=10), height=420)
    st.plotly_chart(fig, use_container_width=True)


def bar(df, x, y, title, color=None, orientation="v", hline=None, hline_label=None, **kw):
    fig = px.bar(df, x=x, y=y, color=color, orientation=orientation, title=title, **kw)
    if hline is not None:
        fig.add_hline(y=hline, line_dash="dash", line_color="#888",
                      annotation_text=hline_label, annotation_position="top left")
    fig.update_layout(margin=dict(l=10, r=10, t=40, b=10), height=420)
    st.plotly_chart(fig, use_container_width=True)


def line(df, x, y, title, color=None, **kw):
    fig = px.line(df, x=x, y=y, color=color, title=title, markers=True, **kw)
    fig.update_layout(margin=dict(l=10, r=10, t=40, b=10), height=400)
    st.plotly_chart(fig, use_container_width=True)


def heatmap(df, x, y, z, title):
    pivot = df.pivot_table(index=y, columns=x, values=z, aggfunc="mean")
    fig = px.imshow(pivot, color_continuous_scale="Blues", aspect="auto", title=title)
    fig.update_layout(margin=dict(l=10, r=10, t=40, b=10), height=480)
    st.plotly_chart(fig, use_container_width=True)


def traffic_light(status: str) -> str:
    return {"pass": "🟢", "fail": "🔴", "broken": "🟠"}.get(str(status).lower(), "⚪")


def money(v) -> str:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "—"
    if abs(v) >= 1e6:
        return f"${v / 1e6:.1f}M"
    if abs(v) >= 1e3:
        return f"${v / 1e3:.0f}K"
    return f"${v:.0f}"
