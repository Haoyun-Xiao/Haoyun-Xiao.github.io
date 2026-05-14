from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from dashboard.components import render_table
from dashboard.schema import DashboardRunResult


def render_attribution_center(result: DashboardRunResult) -> None:
    views = result.views.get("attribution", {})
    if not views:
        st.info("当前没有归因视图。请先运行回测。")
        return

    st.subheader("收益归因")
    st.caption("归因模块用于解释组合绝对收益来源；不包含交易成本、换手率和摘要指标，这些内容保留在回测/指标系统中。")

    daily_view = views.get("daily_fund")
    if daily_view is not None and isinstance(daily_view.data, pd.DataFrame) and not daily_view.data.empty:
        _render_daily_table(daily_view.data, result)
    else:
        st.info("当前没有日度基金贡献数据。")

    sections = [
        ("period_fund", "**调仓周期基金贡献**：把同一调仓周期内每日基金贡献相加，用于复盘每期配置的收益来源。"),
        ("category", "**基金分类贡献**：按基金标签/类别汇总贡献，用于观察收益主要来自哪类基金。"),
        ("weight_return", "**权重与收益拆分**：同时展示平均权重、基金自身区间收益和贡献，区分“买得重”和“涨得好”。"),
        ("rebalance", "**调仓复盘**：标记每期新增、保留、加仓、减仓、清仓，并统计该期后续贡献。"),
        ("style", "**风格归因**：用调仓期组合风格暴露乘以后续因子收益估算风格贡献，残差用于承接无法由风格解释的部分。"),
        ("industry", "**行业归因**：用调仓期组合行业暴露乘以后续行业收益估算行业贡献，残差用于承接无法由行业解释的部分。"),
        ("checks", "**归因一致性校验**：检查日度、周期、风格和行业归因合计是否在口径上对齐。"),
    ]
    for key, description in sections:
        view = views.get(key)
        if view is None:
            continue
        st.markdown(description)
        render_table(view, height=320)


def _render_daily_table(daily: pd.DataFrame, result: DashboardRunResult) -> None:
    dates = _daily_contribution_dates(daily)
    if not dates:
        st.info("当前没有可选择的交易日。")
        return
    st.markdown("**日度基金贡献**：选择交易日，查看当天每只基金对组合收益贡献了多少。贡献 = 当日收益发生前权重 × 当日基金收益。")
    selected_date = st.selectbox(
        "选择交易日",
        options=dates,
        index=len(dates) - 1,
        format_func=lambda value: value.strftime("%Y-%m-%d"),
        key="attribution_daily_date_module",
    )
    table = _daily_contribution_table(daily, selected_date, _fund_name_map(result))
    if table.empty:
        st.info("所选交易日没有基金贡献数据。")
        return
    display = table.rename(
        columns={
            "ts_code": "证券代码",
            "fund_name": "证券简称",
            "fund_return": "涨跌幅",
            "weight_begin": "期初权重",
            "gross_contribution": "收益贡献",
        }
    )
    st.dataframe(_signed_percent_style(display), use_container_width=True, hide_index=True, height=320)


def _daily_contribution_dates(daily: pd.DataFrame) -> list[pd.Timestamp]:
    if "date" not in daily.columns or daily.empty:
        return []
    dates = pd.to_datetime(daily["date"], errors="coerce").dropna().drop_duplicates().sort_values()
    return [pd.Timestamp(date) for date in dates]


def _daily_contribution_table(
    daily: pd.DataFrame,
    selected_date: pd.Timestamp,
    name_map: dict[str, str] | None = None,
) -> pd.DataFrame:
    required = {"date", "ts_code", "weight_begin", "fund_return", "gross_contribution"}
    if daily.empty or not required.issubset(daily.columns):
        return pd.DataFrame()

    df = daily.copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df[df["date"].dt.normalize() == pd.Timestamp(selected_date).normalize()]
    if df.empty:
        return pd.DataFrame()

    df["ts_code"] = df["ts_code"].astype(str)
    if "fund_name" not in df.columns:
        df["fund_name"] = df["ts_code"]
    if name_map:
        df["fund_name"] = df["ts_code"].map(name_map).fillna(df["fund_name"])

    for col in ["weight_begin", "fund_return", "gross_contribution"]:
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)
    return (
        df[["ts_code", "fund_name", "fund_return", "weight_begin", "gross_contribution"]]
        .sort_values("gross_contribution", ascending=False)
        .reset_index(drop=True)
    )


def _signed_percent_style(df: pd.DataFrame) -> pd.io.formats.style.Styler:
    def signed_color(value):
        if pd.isna(value) or not isinstance(value, (int, float)):
            return ""
        if value > 0:
            return "color: #d62728"
        if value < 0:
            return "color: #2ca02c"
        return ""

    return (
        df.style.format({"涨跌幅": "{:.2%}", "期初权重": "{:.2%}", "收益贡献": "{:.4%}"})
        .map(signed_color, subset=["涨跌幅", "收益贡献"])
    )


def _fund_name_map(result: DashboardRunResult) -> dict[str, str]:
    try:
        project_root = Path(result.project_root or ".")
        output_dir = Path(result.artifacts.get("stage1", project_root / "stage1" / "outputs"))
        registry_path = output_dir / "fund_registry.csv"
        if not registry_path.exists():
            return {}
        registry = pd.read_csv(registry_path, encoding="utf-8-sig")
        if {"ts_code", "fund_name"}.issubset(registry.columns):
            return dict(zip(registry["ts_code"].astype(str), registry["fund_name"].astype(str)))
    except Exception:
        return {}
    return {}
