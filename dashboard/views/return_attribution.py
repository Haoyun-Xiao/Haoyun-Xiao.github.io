from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard.adapters.io import FACTOR_LABELS, display_dataframe
from dashboard.schema import DashboardRunResult, ViewModel
from dashboard.views.attribution_center import render_attribution_center
from dashboard.views.fund_research import _fund_selection


SINGLE_FUND_CONTRIBUTION_KEYS = {"style_contribution", "industry_contribution"}


def render_return_attribution(result: DashboardRunResult) -> None:
    tabs = st.tabs(["组合归因", "单基金贡献"])
    with tabs[0]:
        render_attribution_center(result)
    with tabs[1]:
        _render_single_fund_contribution(result.views.get("fund_analysis", {}))


def _render_single_fund_contribution(views: dict) -> None:
    selection = _fund_selection(views.get("fund_list"), "attribution_single_fund")
    if selection is None:
        st.info("当前没有可用的基金列表。")
        return
    code, _name, _row = selection
    tabs = st.tabs(["风格收益贡献", "行业收益贡献"])
    with tabs[0]:
        _render_contribution_view(views.get("style_contribution"), code, "factor", "estimated_contribution", "单基金风格收益贡献")
    with tabs[1]:
        _render_contribution_view(views.get("industry_contribution"), code, "industry", "estimated_contribution", "单基金行业收益贡献")


def _render_contribution_view(view: ViewModel | None, code: str, key_col: str, value_col: str, title: str) -> None:
    st.subheader(title)
    if view is None or view.empty or not isinstance(view.data, pd.DataFrame):
        st.info("当前模块未产出该视图。")
        return
    df = view.data.copy()
    if "ts_code" in df.columns:
        df = df[df["ts_code"].astype(str) == code]
    if df.empty:
        st.info("当前基金没有收益贡献数据。")
        return
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"], errors="coerce")
        dates = df["date"].dropna().drop_duplicates().sort_values()
        if not dates.empty:
            selected_date = st.selectbox(
                "选择截面日期",
                options=[pd.Timestamp(date) for date in dates],
                index=len(dates) - 1,
                format_func=lambda value: value.strftime("%Y-%m-%d"),
                key=f"single_contrib_{key_col}_{code}",
            )
            df = df[df["date"].dt.normalize() == selected_date.normalize()]
    if df.empty or key_col not in df.columns or value_col not in df.columns:
        st.info("当前筛选条件下没有收益贡献数据。")
        return
    plot_df = df.copy()
    plot_df[value_col] = pd.to_numeric(plot_df[value_col], errors="coerce")
    plot_df = plot_df.dropna(subset=[value_col]).sort_values(value_col, ascending=True)
    if key_col == "factor":
        plot_df["label"] = plot_df[key_col].map(FACTOR_LABELS).fillna(plot_df[key_col])
    else:
        plot_df["label"] = plot_df[key_col]
    fig = go.Figure(go.Bar(x=plot_df[value_col], y=plot_df["label"], orientation="h", marker_color="#a8323a"))
    fig.update_layout(height=420, margin=dict(l=20, r=20, t=20, b=20), xaxis_tickformat=".1%", plot_bgcolor="white")
    st.plotly_chart(fig, use_container_width=True, key=f"single_contrib_chart_{key_col}_{code}")
    st.dataframe(display_dataframe(plot_df.drop(columns=["label"], errors="ignore").sort_values(value_col, ascending=False)), use_container_width=True, hide_index=True)
    if view.note:
        st.caption(view.note)
    if view.source:
        st.caption(f"数据来源：{view.source}")
