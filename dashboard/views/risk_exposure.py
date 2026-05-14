from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard.adapters.io import FACTOR_LABELS, display_dataframe
from dashboard.components import bar_comparison
from dashboard.schema import DashboardRunResult, ViewModel
from dashboard.views.fund_center import _cross_section_picker, _filter_cross_section, _normalize_cross_section_frame, _render_note, _safe_columns
from dashboard.views.fund_research import _fund_selection


SINGLE_FUND_EXPOSURE_KEYS = ("style_history", "style_exposure", "industry_exposure")


def render_risk_exposure(result: DashboardRunResult) -> None:
    stage2 = result.views.get("stage2", {})
    fund_views = result.views.get("fund_analysis", {})
    tabs = st.tabs(["组合暴露", "单基金暴露"])

    with tabs[0]:
        _render_portfolio_exposure(stage2)
    with tabs[1]:
        _render_single_fund_exposure(fund_views)


def _render_portfolio_exposure(stage2: dict) -> None:
    show_text = st.checkbox("显示数据标签", value=False, key="risk_stage2_show_labels")
    if "factor_exposure" in stage2:
        cols = st.columns([1.15, 1])
        with cols[0]:
            st.markdown("**组合风格暴露**：展示当前组合在各风格因子上的绝对暴露。正值表示组合偏向该风格，负值表示反向暴露。")
            bar_comparison(stage2["factor_exposure"], key_col="factor", key="risk_factor", show_text=show_text, series_cols=("portfolio",))
        with cols[1]:
            _render_stage2_exposure_table(stage2["factor_exposure"], "factor", "组合风格暴露明细表")
    if "industry_exposure" in stage2:
        cols = st.columns([1.15, 1])
        with cols[0]:
            st.markdown("**组合行业暴露**：展示当前组合在各行业上的绝对权重分布，用于观察资产主要配置在哪些行业。")
            bar_comparison(stage2["industry_exposure"], key_col="industry", key="risk_industry", show_text=show_text, series_cols=("portfolio",))
        with cols[1]:
            _render_stage2_exposure_table(stage2["industry_exposure"], "industry", "组合行业暴露明细表")


def _render_stage2_exposure_table(view: ViewModel, key_col: str, title: str) -> None:
    df = view.data
    table = _stage2_exposure_table(df, key_col) if isinstance(df, pd.DataFrame) else pd.DataFrame()
    if table.empty:
        return
    st.markdown(f"**{title}**：列出上方柱状图对应的组合绝对暴露值，便于核对每个维度的具体数值。")
    st.dataframe(display_dataframe(table), use_container_width=True, hide_index=True, height=320)


def _stage2_exposure_table(df: pd.DataFrame, key_col: str) -> pd.DataFrame:
    if df.empty or key_col not in df.columns or "portfolio" not in df.columns:
        return pd.DataFrame()
    out = df[[key_col, "portfolio"]].copy()
    out["portfolio"] = pd.to_numeric(out["portfolio"], errors="coerce")
    return out.dropna(subset=["portfolio"]).reset_index(drop=True)


def _render_single_fund_exposure(views: dict) -> None:
    selection = _fund_selection(views.get("fund_list"), "risk_single_fund")
    if selection is None:
        st.info("当前没有可用的基金列表。")
        return
    code, _name, _row = selection
    _render_style_history(views.get("style_history"), code)
    _render_style_cross_section(views.get("style_history"), code)
    _render_industry_cross_section(views.get("industry_exposure"), code)


def _render_style_history(view: ViewModel | None, code: str) -> None:
    st.subheader("单基金风格暴露历史")
    if view is None or view.empty or not isinstance(view.data, pd.DataFrame):
        st.info("当前模块未产出该视图。")
        return
    df = _normalize_cross_section_frame(view.data)
    df = df[df["ts_code"].astype(str) == code].copy()
    if df.empty:
        st.info("当前基金没有风格暴露历史。")
        return
    factors = [factor for factor in FACTOR_LABELS if factor in df["factor"].unique()]
    selected = st.multiselect("选择展示因子", options=factors, default=factors[:5], format_func=lambda value: FACTOR_LABELS.get(value, value), key=f"risk_style_history_{code}")
    if not selected:
        st.info("请选择至少一个因子。")
        return
    plot_df = df[df["factor"].isin(selected)].pivot_table(index="date", columns="factor", values="value", aggfunc="mean").sort_index()
    st.line_chart(plot_df.rename(columns=FACTOR_LABELS), use_container_width=True)
    st.caption(f"数据来源：{view.source}")


def _render_style_cross_section(view: ViewModel | None, code: str) -> None:
    st.subheader("单基金风格暴露截面")
    if view is None or view.empty or not isinstance(view.data, pd.DataFrame):
        st.info("当前模块未产出该视图。")
        return
    df = _normalize_cross_section_frame(view.data)
    df = df[df["ts_code"].astype(str) == code].copy()
    if df.empty:
        st.info("当前基金没有风格暴露截面。")
        return
    selected_date, selected_report = _cross_section_picker(df, "风格截面", f"risk_style_{code}")
    cross = _filter_cross_section(df, selected_date, selected_report).copy()
    cross["factor_name"] = cross["factor"].map(FACTOR_LABELS).fillna(cross["factor"])
    cols = st.columns([1.15, 1])
    with cols[0]:
        fig = go.Figure(go.Bar(x=cross["value"], y=cross["factor_name"], orientation="h", marker_color="#0f766e"))
        fig.update_layout(height=420, margin=dict(l=20, r=20, t=20, b=20), plot_bgcolor="white")
        _render_note("风格暴露截面图：展示所选报告期基金对各风格因子的暴露值。")
        st.plotly_chart(fig, use_container_width=True, key=f"risk_style_cross_{code}")
    with cols[1]:
        _render_note("风格暴露截面表：列出所选报告期各因子的具体暴露值。")
        st.dataframe(display_dataframe(_safe_columns(cross, ["date", "report_type", "factor", "value"])), use_container_width=True, hide_index=True, height=420)
    st.caption(f"数据来源：{view.source}")


def _render_industry_cross_section(view: ViewModel | None, code: str) -> None:
    st.subheader("单基金行业暴露截面")
    if view is None or view.empty or not isinstance(view.data, pd.DataFrame):
        st.info("当前模块未产出该视图。")
        return
    df = _normalize_cross_section_frame(view.data)
    df = df[df["ts_code"].astype(str) == code].copy()
    if df.empty:
        st.info("当前基金没有行业暴露数据。")
        return
    selected_date, selected_report = _cross_section_picker(df, "行业截面", f"risk_industry_{code}")
    cross = _filter_cross_section(df, selected_date, selected_report).copy()
    cross["weight"] = pd.to_numeric(cross["weight"], errors="coerce")
    plot_df = cross.dropna(subset=["weight"]).sort_values("weight", ascending=True).tail(15)
    cols = st.columns([1.15, 1])
    with cols[0]:
        fig = go.Figure(go.Bar(x=plot_df["weight"], y=plot_df["industry"], orientation="h", marker_color="#0f766e"))
        fig.update_layout(height=460, margin=dict(l=20, r=20, t=20, b=20), xaxis_tickformat=".1%", plot_bgcolor="white")
        _render_note("行业暴露截面图：展示所选报告期基金持仓中权重最高的行业。")
        st.plotly_chart(fig, use_container_width=True, key=f"risk_industry_cross_{code}")
    with cols[1]:
        _render_note("行业暴露明细表：列出所选报告期全部行业权重。")
        st.dataframe(display_dataframe(cross.sort_values("weight", ascending=False)), use_container_width=True, hide_index=True, height=460)
    st.caption(f"数据来源：{view.source}")
