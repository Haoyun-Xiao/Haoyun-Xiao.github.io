from __future__ import annotations

import pandas as pd
import streamlit as st

from dashboard.components import metric_cards, nav_drawdown, render_table, weight_bar
from dashboard.schema import DashboardRunResult, ViewModel
from dashboard.schema.parameters import benchmark_label


def render_portfolio_overview(result: DashboardRunResult) -> None:
    benchmark_code = result.params_snapshot.get("stage2", {}).get("benchmark", {}).get("index_code", "000300_SH")
    st.caption(f"run_id: {result.run_id} | status: {result.status} | 当前基准：{benchmark_label(benchmark_code)}")
    stage3 = result.views.get("stage3", {})
    stage2 = result.views.get("stage2", {})

    if "metrics" in stage3:
        metric_cards(stage3["metrics"])
    if "weights" in stage2:
        weight_bar(stage2["weights"], key="overview_weights")
        _latest_rebalance_caption(stage3.get("turnover"))
    if "nav" in stage3:
        nav_drawdown(stage3["nav"], key="overview_nav")
        annual_df = _annual_returns_table(stage3["nav"].data)
        if not annual_df.empty:
            render_table(ViewModel("annual_returns", "单年度收益", "table", annual_df), height=280)
    with st.expander("参数快照", expanded=False):
        st.json(result.params_snapshot, expanded=False)


def _annual_returns_table(nav_df: pd.DataFrame) -> pd.DataFrame:
    if nav_df is None or nav_df.empty:
        return pd.DataFrame()
    df = nav_df.copy()
    if not isinstance(df.index, pd.DatetimeIndex):
        df.index = pd.to_datetime(df.index, errors="coerce")
        df = df[df.index.notna()]
    if df.empty:
        return pd.DataFrame()

    portfolio_col = df.columns[0]
    benchmark_col = "基准业绩" if "基准业绩" in df.columns else None
    if benchmark_col is None:
        for col in df.columns:
            if "基准" in str(col) or "benchmark" in str(col).lower():
                benchmark_col = col
                break
    rows = []
    for year, group in df.groupby(df.index.year):
        group = group.sort_index()
        if len(group) < 2:
            continue
        start_val = group[portfolio_col].iloc[0]
        end_val = group[portfolio_col].iloc[-1]
        port_ret = end_val / start_val - 1 if pd.notna(start_val) and start_val != 0 else 0
        bench_ret = None
        if benchmark_col and benchmark_col in group.columns:
            bench_start = group[benchmark_col].iloc[0]
            bench_end = group[benchmark_col].iloc[-1]
            if pd.notna(bench_start) and bench_start != 0:
                bench_ret = bench_end / bench_start - 1
        rows.append(
            {
                "年份": str(year),
                "组合收益": f"{port_ret:.2%}",
                "基准收益": f"{bench_ret:.2%}" if bench_ret is not None else "-",
                "超额收益": f"{port_ret - bench_ret:.2%}" if bench_ret is not None else "-",
            }
        )
    return pd.DataFrame(rows)


def _latest_rebalance_caption(turnover_view: ViewModel | None) -> None:
    if turnover_view is None or turnover_view.empty or not isinstance(turnover_view.data, pd.DataFrame):
        return
    df = turnover_view.data
    if "date" in df.columns and not df.empty:
        st.caption(f"最新调仓时点：{df['date'].iloc[-1]}")
