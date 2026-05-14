from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from dashboard.adapters.io import fund_display_name, rename_fund_code_columns
from dashboard.components import render_table, weight_bar
from dashboard.schema import DashboardRunResult, ViewModel


def render_portfolio_construction(result: DashboardRunResult) -> None:
    stage2 = result.views.get("stage2", {})
    stage3 = result.views.get("stage3", {})

    if "optimization_failures" in stage3 and not stage3["optimization_failures"].empty:
        st.error("本次回测存在硬约束不可行的调仓日，请放宽约束或增加当期可优化基金数量。")
        render_table(stage3["optimization_failures"], height=220)

    cols = st.columns([1, 1])
    with cols[0]:
        if "weights" in stage2:
            weight_bar(stage2["weights"], key="construction_target_weights", show_text=True)
    with cols[1]:
        if "report" in stage2:
            render_table(stage2["report"], height=360)

    if "weights_history" in stage3:
        _render_weights_history(stage3["weights_history"], result)
    if "turnover" in stage3:
        render_table(stage3["turnover"], height=320)
    if "transactions" in stage3:
        render_table(stage3["transactions"], height=360)


def _construction_view_keys() -> list[str]:
    return ["weights", "report", "weights_history", "turnover", "transactions", "optimization_failures"]


def _render_weights_history(view: ViewModel, result: DashboardRunResult) -> None:
    df = view.data
    if view.empty or not isinstance(df, pd.DataFrame):
        render_table(view, height=360)
        return
    if "date" in df.columns:
        st.subheader("权重轨迹曲线")
        plot_df = df.set_index("date").drop(columns=["portfolio_value"], errors="ignore")
        st.line_chart(rename_fund_code_columns(plot_df, _fund_name_map(result)), use_container_width=True)
        st.caption("展示组合内各基金权重随时间变化的轨迹。")
    render_table(view, height=360)
    _render_selected_funds_per_period(df, result)


def _fund_name_map(result: DashboardRunResult) -> dict[str, str]:
    fund_list = result.views.get("fund_analysis", {}).get("fund_list")
    if fund_list is not None and not fund_list.empty and isinstance(fund_list.data, pd.DataFrame):
        df = fund_list.data
        if {"ts_code", "fund_name"}.issubset(df.columns):
            return dict(zip(df["ts_code"].astype(str), df["fund_name"].astype(str)))
    try:
        project_root = Path(result.project_root or ".")
        output_dir = Path(result.artifacts.get("stage1", project_root / "stage1" / "outputs"))
        registry_path = output_dir / "fund_registry.csv"
        if registry_path.exists():
            registry = pd.read_csv(registry_path, encoding="utf-8-sig")
            if {"ts_code", "fund_name"}.issubset(registry.columns):
                return dict(zip(registry["ts_code"].astype(str), registry["fund_name"].astype(str)))
    except Exception:
        return {}
    return {}


def _render_selected_funds_per_period(weights_df: pd.DataFrame | None, result: DashboardRunResult) -> None:
    if weights_df is None or weights_df.empty or "date" not in weights_df.columns:
        return
    name_map = _fund_name_map(result)
    value_cols = [col for col in weights_df.columns if col not in {"date", "portfolio_value"}]
    rows = []
    for _, row in weights_df.iterrows():
        for col in value_cols:
            weight = float(row.get(col, 0.0) or 0.0)
            if weight > 1e-6:
                rows.append({"date": row["date"], "ts_code": col, "fund_name": fund_display_name(col, name_map), "weight": weight})
    if not rows:
        return
    df = pd.DataFrame(rows).sort_values(["date", "weight"], ascending=[True, False])
    st.subheader("每期入选基金")
    st.caption("展示每个调仓日实际获得非零权重的基金清单，便于追踪自动选基结果。")
    render_table(ViewModel("selected_funds", "每期入选基金", "table", df), height=360)
