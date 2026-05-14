from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard.adapters.io import FACTOR_LABELS, display_dataframe, fund_display_name
from dashboard.components.charts import fund_performance_chart
from dashboard.schema import DashboardRunResult


UNKNOWN_REPORT_TYPE = "未标注"


def render_fund_center(result: DashboardRunResult) -> None:
    views = result.views.get("fund_analysis", {})
    fund_list = views.get("fund_list")
    if fund_list is None or fund_list.empty:
        st.info("当前没有可用的基金列表。")
        return

    funds = fund_list.data.copy()
    label_col = "fund_name" if "fund_name" in funds.columns else "ts_code"
    code_col = "ts_code" if "ts_code" in funds.columns else label_col
    options = funds[label_col].dropna().astype(str).tolist()
    selected = st.selectbox(
        "选择基金",
        options=options,
        format_func=(lambda value: value if label_col == "fund_name" else fund_display_name(value)),
    )
    selected_row = funds[funds[label_col].astype(str) == selected].head(1)
    selected_code = str(selected_row.iloc[0][code_col]) if not selected_row.empty else selected

    tabs = st.tabs(["概览", "业绩回撤", "风格暴露", "行业暴露", "Alpha 信号", "历史得分"])
    with tabs[0]:
        st.subheader("单基金概览")
        st.dataframe(display_dataframe(selected_row), use_container_width=True, hide_index=True)
    with tabs[1]:
        fund_performance_chart(views.get("nav"), selected_code, key=f"fund_nav_{selected_code}")
    with tabs[2]:
        _render_style_section(views, selected_code, selected)
    with tabs[3]:
        _render_industry_section(views, selected_code)
    with tabs[4]:
        _render_filtered_table(views.get("alpha_exposure"), selected_code, selected)
    with tabs[5]:
        _render_score_history(views.get("score_history"), selected_code)


def _filter_fund(df: pd.DataFrame, code: str, name: str = "") -> pd.DataFrame:
    if df.empty:
        return df
    masks = []
    for col in ["ts_code", "fund_code", "code", "基金代码"]:
        if col in df.columns:
            masks.append(df[col].astype(str) == code)
    for col in ["fund_name", "name", "基金名称"]:
        if name and col in df.columns:
            masks.append(df[col].astype(str) == name)
    if not masks:
        return df
    mask = masks[0]
    for item in masks[1:]:
        mask = mask | item
    return df[mask]


def _render_note(text: str) -> None:
    st.caption(text)


def _render_filtered_table(view, code: str, name: str, title: str | None = None, note: str | None = None) -> None:
    if title:
        st.subheader(title)
    if note:
        _render_note(note)
    if view is None or view.empty:
        st.info("当前模块未产出该视图。")
        return
    df = _filter_fund(view.data, code, name)
    if df.empty:
        st.info("当前基金没有该视图数据。")
    else:
        st.dataframe(display_dataframe(df), use_container_width=True, hide_index=True)
    st.caption(f"数据来源：{view.source}")


def _render_style_section(views: dict, code: str, name: str) -> None:
    style_history = views.get("style_history")
    _render_style_history(style_history, code)
    _render_style_cross_section(style_history, views.get("style_contribution"), code)


def _render_style_history(view, code: str) -> None:
    st.subheader("风格暴露历史")
    if view is None or view.empty:
        st.info("当前模块未产出该视图。")
        return
    df = _normalize_cross_section_frame(view.data)
    df = df[df["ts_code"].astype(str) == code].copy()
    if df.empty:
        st.info("当前基金没有风格暴露历史。")
        return

    factors = [factor for factor in FACTOR_LABELS if factor in df["factor"].unique()]
    selected = st.multiselect(
        "选择展示因子",
        options=factors,
        default=factors[:5],
        format_func=lambda value: FACTOR_LABELS.get(value, value),
    )
    if not selected:
        st.info("请选择至少一个因子。")
        return

    plot_df = df[df["factor"].isin(selected)].pivot_table(index="date", columns="factor", values="value", aggfunc="mean").sort_index()
    plot_df = plot_df.rename(columns=FACTOR_LABELS)
    fig = go.Figure()
    for col in plot_df.columns:
        fig.add_trace(go.Scatter(x=plot_df.index, y=plot_df[col], mode="lines+markers", name=col))
    fig.update_layout(height=460, margin=dict(l=20, r=20, t=20, b=20), hovermode="x unified", plot_bgcolor="white")
    _render_note("风格暴露历史图：展示所选因子在不同报告期的暴露值变化。暴露值越高，说明基金越偏向该风格；暴露值为负，说明基金相对反向暴露。")
    st.plotly_chart(fig, use_container_width=True, key=f"style_history_{code}")
    st.caption(f"数据来源：{view.source}")


def _render_style_cross_section(style_view, contribution_view, code: str) -> None:
    st.subheader("风格暴露截面与收益贡献")
    if style_view is None or style_view.empty:
        st.info("当前模块未产出该视图。")
        return
    df = _normalize_cross_section_frame(style_view.data)
    df = df[df["ts_code"].astype(str) == code].copy()
    if df.empty:
        st.info("当前基金没有风格暴露截面。")
        return

    selected_date, selected_report = _cross_section_picker(df, "风格截面", "style")
    cross = _filter_cross_section(df, selected_date, selected_report).copy()
    cross["factor_name"] = cross["factor"].map(FACTOR_LABELS).fillna(cross["factor"])
    fig = go.Figure(go.Bar(x=cross["value"], y=cross["factor_name"], orientation="h", marker_color="#0f766e"))
    fig.update_layout(height=420, margin=dict(l=20, r=20, t=20, b=20), plot_bgcolor="white")
    _render_note("风格暴露截面图：展示所选报告期基金对各风格因子的暴露值。横轴是暴露强度，右侧为正向暴露，左侧为负向暴露。")
    st.plotly_chart(fig, use_container_width=True, key=f"style_cross_{code}")
    _render_note("风格暴露截面表：对应上方图的原始明细，包含报告日期、报告类型、因子名称和暴露值，便于核对具体数值。")
    st.dataframe(display_dataframe(_safe_columns(cross, ["date", "report_type", "factor", "value"])), use_container_width=True, hide_index=True)

    contrib = _matching_contribution(contribution_view, code, selected_date, selected_report)
    if not contrib.empty:
        contrib["factor_name"] = contrib["factor"].map(FACTOR_LABELS).fillna(contrib["factor"])
        contrib = contrib.sort_values("estimated_contribution", ascending=True)
        fig = go.Figure(go.Bar(x=contrib["estimated_contribution"], y=contrib["factor_name"], orientation="h", marker_color="#a8323a"))
        fig.update_layout(height=420, margin=dict(l=20, r=20, t=20, b=20), xaxis_tickformat=".1%", plot_bgcolor="white")
        _render_note("风格收益贡献图：展示各因子对基金后续区间收益的估算贡献。计算方式为“暴露值 × 因子区间收益”，所以因子本身上涨时，负暴露也可能带来负贡献。")
        st.plotly_chart(fig, use_container_width=True, key=f"style_contrib_{code}")
        _render_note("风格收益贡献表：列出贡献计算的明细，包括暴露值、收益起止日、因子区间收益和估算收益贡献。红色图使用的是“估算收益贡献”，不是“因子区间收益”。")
        st.dataframe(display_dataframe(contrib), use_container_width=True, hide_index=True)
        st.caption(contribution_view.note)
    else:
        st.info("当前截面暂无可匹配的风格收益贡献。若选择最新报告期，可能因为未来收益窗口尚未完整。")


def _render_industry_section(views: dict, code: str) -> None:
    exposure_view = views.get("industry_exposure")
    contribution_view = views.get("industry_contribution")
    st.subheader("行业暴露截面与收益贡献")
    if exposure_view is None or exposure_view.empty:
        st.info("当前模块未产出该视图。")
        return
    df = _normalize_cross_section_frame(exposure_view.data)
    df = df[df["ts_code"].astype(str) == code].copy()
    if df.empty:
        st.info("当前基金没有行业暴露数据。")
        return

    selected_date, selected_report = _cross_section_picker(df, "行业截面", "industry")
    cross = _filter_cross_section(df, selected_date, selected_report).copy()
    cross["weight"] = pd.to_numeric(cross["weight"], errors="coerce")
    plot_df = cross.dropna(subset=["weight"]).sort_values("weight", ascending=True).tail(15)
    fig = go.Figure(go.Bar(x=plot_df["weight"], y=plot_df["industry"], orientation="h", marker_color="#0f766e"))
    fig.update_layout(height=460, margin=dict(l=20, r=20, t=20, b=20), xaxis_tickformat=".1%", plot_bgcolor="white")
    _render_note("行业暴露截面图：展示所选报告期基金持仓中权重最高的行业。横轴为行业权重，反映基金资产主要配置在哪些行业。")
    st.plotly_chart(fig, use_container_width=True, key=f"industry_{code}")
    _render_note("行业暴露明细表：对应上方行业截面，列出所选报告期全部行业权重，权重越高代表基金在该行业配置越集中。")
    st.dataframe(display_dataframe(cross.sort_values("weight", ascending=False)), use_container_width=True, hide_index=True)
    st.caption(f"数据来源：{exposure_view.source}")

    contrib = _matching_contribution(contribution_view, code, selected_date, selected_report)
    if not contrib.empty:
        contrib = contrib.sort_values("estimated_contribution", ascending=True).tail(15)
        fig = go.Figure(go.Bar(x=contrib["estimated_contribution"], y=contrib["industry"], orientation="h", marker_color="#a8323a"))
        fig.update_layout(height=460, margin=dict(l=20, r=20, t=20, b=20), xaxis_tickformat=".1%", plot_bgcolor="white")
        _render_note("行业收益贡献图：展示行业配置对后续区间收益的估算贡献。计算方式为“行业权重 × 行业区间收益”，用于观察收益主要来自哪些行业暴露。")
        st.plotly_chart(fig, use_container_width=True, key=f"industry_contrib_{code}")
        _render_note("行业收益贡献表：列出行业权重、收益起止日、行业区间收益和估算收益贡献。图中使用的是估算收益贡献，和行业区间收益不是同一个口径。")
        st.dataframe(display_dataframe(contrib.sort_values("estimated_contribution", ascending=False)), use_container_width=True, hide_index=True)
        st.caption(contribution_view.note)
    else:
        st.info("当前截面暂无可匹配的行业收益贡献。若选择最新报告期，可能因为未来收益窗口尚未完整。")


def _normalize_cross_section_frame(df: pd.DataFrame) -> pd.DataFrame:
    frame = df.copy()
    if "date" not in frame.columns:
        frame["date"] = pd.NaT
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    if "report_type" not in frame.columns:
        frame["report_type"] = UNKNOWN_REPORT_TYPE
    frame["report_type"] = frame["report_type"].fillna(UNKNOWN_REPORT_TYPE).astype(str)
    return frame


def _cross_section_choices(df: pd.DataFrame) -> pd.DataFrame:
    frame = _normalize_cross_section_frame(df)
    choices = (
        frame[["date", "report_type"]]
        .dropna(subset=["date"])
        .drop_duplicates()
        .sort_values(["date", "report_type"], ascending=[False, True])
        .reset_index(drop=True)
    )
    return choices


def _cross_section_picker(df: pd.DataFrame, label: str, key_prefix: str) -> tuple[pd.Timestamp, str]:
    choices = _cross_section_choices(df)
    if choices.empty:
        st.info("当前没有可选择的截面。")
        return pd.NaT, UNKNOWN_REPORT_TYPE
    labels = [f"{row.date:%Y-%m-%d} / {row.report_type}" for row in choices.itertuples(index=False)]
    selected_label = st.selectbox(label, options=labels, key=f"{key_prefix}_cross_section")
    selected = choices.iloc[labels.index(selected_label)]
    return pd.Timestamp(selected["date"]), str(selected["report_type"])


def _filter_cross_section(df: pd.DataFrame, selected_date: pd.Timestamp, selected_report: str) -> pd.DataFrame:
    frame = _normalize_cross_section_frame(df)
    if pd.isna(selected_date):
        return frame.iloc[0:0]
    return frame[(frame["date"] == selected_date) & (frame["report_type"] == selected_report)].copy()


def _matching_contribution(view, code: str, selected_date: pd.Timestamp, selected_report: str) -> pd.DataFrame:
    if view is None or view.empty or pd.isna(selected_date):
        return pd.DataFrame()
    contrib = _normalize_cross_section_frame(view.data)
    contrib = contrib[(contrib["ts_code"].astype(str) == code) & (contrib["date"] == selected_date)].copy()
    exact = contrib[contrib["report_type"] == selected_report].copy()
    return exact if not exact.empty else contrib


def _safe_columns(df: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    out = df.copy()
    for col in columns:
        if col not in out.columns:
            out[col] = None
    return out[columns]


def _render_score_history(view, code: str) -> None:
    if view is None or view.empty:
        st.info("当前模块未产出该视图。")
        return
    df = view.data
    df = df[df["ts_code"].astype(str) == code] if "ts_code" in df.columns else df
    if df.empty:
        st.info("当前基金没有历史得分数据。")
        return
    metric_map = {
        "excess_return_score": "超额收益得分",
        "win_rate_score": "胜率得分",
        "ulcer_index_score": "回撤痛苦指数得分",
        "downside_capture_score": "下行捕获得分",
        "composite_score": "综合得分",
    }
    pivot = df.pivot_table(index="date", columns="metric", values="value", aggfunc="mean").rename(columns=metric_map)
    st.line_chart(pivot, use_container_width=True)
    st.dataframe(display_dataframe(df), use_container_width=True, hide_index=True)
    st.caption(f"数据来源：{view.source}")
