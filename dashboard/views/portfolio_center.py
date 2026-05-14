from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from dashboard.components import bar_comparison, metric_cards, nav_drawdown, render_table, weight_bar
from dashboard.adapters.io import display_dataframe, fund_display_name, rename_fund_code_columns
from dashboard.schema import DashboardRunResult, ViewModel
from dashboard.schema.parameters import benchmark_label
from dashboard.views.attribution_center import render_attribution_center


def render_portfolio_center(result: DashboardRunResult) -> None:
    views = result.views
    tabs = st.tabs(["组合概览", "Stage 1 研究", "Stage 2 构建", "Stage 3 回测", "归因分析", "Stage 4 监控"])
    with tabs[0]:
        _render_overview(result)
    with tabs[1]:
        _render_stage1(views.get("stage1", {}), result)
    with tabs[2]:
        _render_stage2(views.get("stage2", {}))
    with tabs[3]:
        _render_stage3(views.get("stage3", {}), result)
    with tabs[4]:
        render_attribution_center(result)
    with tabs[5]:
        _render_stage4(views.get("stage4", {}))


def _annual_returns_table(nav_df: pd.DataFrame) -> pd.DataFrame:
    """从净值序列计算每年度收益。"""
    if nav_df is None or nav_df.empty:
        return pd.DataFrame()

    df = nav_df.copy()
    if not isinstance(df.index, pd.DatetimeIndex):
        df.index = pd.to_datetime(df.index, errors="coerce")
        df = df[df.index.notna()]

    portfolio_col = "组合业绩"
    benchmark_col = "基准业绩"
    rows: list[dict[str, str]] = []

    for year, group in df.groupby(df.index.year):
        group = group.sort_index()
        if len(group) < 2:
            continue
        start_val = group[portfolio_col].iloc[0]
        end_val = group[portfolio_col].iloc[-1]
        port_ret = end_val / start_val - 1 if pd.notna(start_val) and start_val != 0 else 0

        bench_ret = None
        if benchmark_col in group.columns:
            bench_start = group[benchmark_col].iloc[0]
            bench_end = group[benchmark_col].iloc[-1]
            if pd.notna(bench_start) and bench_start != 0:
                bench_ret = bench_end / bench_start - 1

        excess = port_ret - bench_ret if bench_ret is not None else None
        rows.append({
            "年份": str(year),
            "组合收益": f"{port_ret:.2%}",
            "基准收益": f"{bench_ret:.2%}" if bench_ret is not None else "-",
            "超额收益": f"{excess:.2%}" if excess is not None else "-",
        })

    return pd.DataFrame(rows)


def _render_overview(result: DashboardRunResult) -> None:
    benchmark_code = result.params_snapshot.get("stage2", {}).get("benchmark", {}).get("index_code", "000300_SH")
    st.caption(f"run_id: {result.run_id} | status: {result.status} | 当前基准：{benchmark_label(benchmark_code)} | backend: FilePatchExecutionBackend")
    stage3 = result.views.get("stage3", {})
    stage2 = result.views.get("stage2", {})
    if "metrics" in stage3:
        metric_cards(stage3["metrics"])
    if "weights" in stage2:
        weight_bar(stage2["weights"], key="overview_weights")
        if "turnover" in stage3 and not stage3["turnover"].empty:
            turnover_df = stage3["turnover"].data
            if isinstance(turnover_df, pd.DataFrame) and "date" in turnover_df.columns and not turnover_df.empty:
                last_date = turnover_df["date"].iloc[-1]
                st.caption(f"最新调仓时点：{last_date}")
    if "nav" in stage3:
        nav_drawdown(stage3["nav"], key="overview_nav")
        nav_data = stage3["nav"].data
        if isinstance(nav_data, pd.DataFrame) and not nav_data.empty:
            annual_df = _annual_returns_table(nav_data)
            if not annual_df.empty:
                render_table(
                    ViewModel("annual_returns", "单年度收益", "table", annual_df),
                    height=280,
                )
    with st.expander("参数快照", expanded=False):
        st.json(result.params_snapshot, expanded=False)


def _render_stage1(stage1: dict, result: DashboardRunResult) -> None:
    if "rankings" in stage1:
        render_table(stage1["rankings"], height=420)
    if "score_history" in stage1:
        history = stage1["score_history"].data
        st.subheader(stage1["score_history"].title)
        if isinstance(history, pd.DataFrame) and not history.empty:
            name_map = _fund_name_map(result)
            funds = history["ts_code"].dropna().unique().tolist()
            selected = st.multiselect(
                "选择基金",
                options=funds,
                default=funds[:5] if len(funds) > 5 else funds,
                format_func=lambda code: fund_display_name(code, name_map),
                key="score_history_fund_select",
            )
            if selected:
                pivot = history[history["ts_code"].isin(selected)].pivot_table(index="date", columns="ts_code", values="composite_score", aggfunc="mean")
                st.line_chart(rename_fund_code_columns(pivot, name_map), use_container_width=True)
            else:
                st.info("请至少选择一只基金。")
            st.caption(f"数据来源：{stage1['score_history'].source}")
        else:
            st.info("当前模块未产出该视图。")


def _render_stage2(stage2: dict) -> None:
    cols = st.columns([1, 1])
    with cols[0]:
        if "weights" in stage2:
            weight_bar(stage2["weights"], key="stage2_weights")
    with cols[1]:
        if "report" in stage2:
            render_table(stage2["report"], height=360)
    show_text = st.checkbox("显示数据标签", value=False, key="stage2_show_data_labels")
    if "factor_exposure" in stage2:
        st.markdown("**风格暴露**：展示当前组合在各风格因子上的绝对暴露。正值表示组合偏向该风格，负值表示反向暴露。")
        bar_comparison(stage2["factor_exposure"], key_col="factor", key="stage2_factor", show_text=show_text, series_cols=("portfolio",))
        _render_stage2_exposure_table(stage2["factor_exposure"], "factor", "风格暴露明细表")
    if "industry_exposure" in stage2:
        st.markdown("**行业暴露**：展示当前组合在各行业上的绝对权重分布，用于观察组合资产主要配置在哪些行业。")
        bar_comparison(stage2["industry_exposure"], key_col="industry", key="stage2_industry", show_text=show_text, series_cols=("portfolio",))
        _render_stage2_exposure_table(stage2["industry_exposure"], "industry", "行业暴露明细表")


def _stage2_exposure_table(df: pd.DataFrame, key_col: str) -> pd.DataFrame:
    if df.empty or key_col not in df.columns or "portfolio" not in df.columns:
        return pd.DataFrame()
    out = df[[key_col, "portfolio"]].copy()
    out["portfolio"] = pd.to_numeric(out["portfolio"], errors="coerce")
    return out.dropna(subset=["portfolio"]).reset_index(drop=True)


def _render_stage2_exposure_table(view: ViewModel, key_col: str, title: str) -> None:
    df = view.data
    if view.empty or not isinstance(df, pd.DataFrame):
        return
    table = _stage2_exposure_table(df, key_col)
    if table.empty:
        return
    st.markdown(f"**{title}**：列出上方柱状图对应的组合绝对暴露值，便于核对每个维度的具体数值。")
    st.dataframe(display_dataframe(table), use_container_width=True, hide_index=True, height=320)


def _render_stage3(stage3: dict, result: DashboardRunResult) -> None:
    benchmark_code = result.params_snapshot.get("stage2", {}).get("benchmark", {}).get("index_code", "000300_SH")
    st.info(f"组合业绩图使用侧边栏选择的基准：{benchmark_label(benchmark_code)}。如需切换基准，请在左侧选择后点击运行/刷新。")
    if "optimization_failures" in stage3 and not stage3["optimization_failures"].empty:
        st.error("本次回测存在硬约束不可行的调仓日，已停止生成组合结果。请放宽约束或增加当期可优化基金数量。")
        render_table(stage3["optimization_failures"], height=180)
        return
    if "nav" in stage3:
        nav_drawdown(stage3["nav"], key="stage3_nav")
    if "metrics" in stage3:
        metric_cards(stage3["metrics"])
    if "turnover" in stage3:
        render_table(stage3["turnover"], height=320)
    if "weights_history" in stage3:
        wh = stage3["weights_history"].data
        if isinstance(wh, pd.DataFrame) and not wh.empty and "date" in wh.columns:
            st.subheader("权重轨迹曲线")
            plot_df = wh.set_index("date").drop(columns=["portfolio_value"], errors="ignore")
            st.line_chart(rename_fund_code_columns(plot_df, _fund_name_map(result)), use_container_width=True)
            st.caption("展示组合内各基金权重随时间的变化轨迹。")
        render_table(stage3["weights_history"], height=360)
        _render_selected_funds_per_period(wh, result)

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


def _render_selected_funds_per_period(weights_df: pd.DataFrame | None, result: DashboardRunResult) -> None:
    """展示每期调仓入选的基金清单（用于自动选基回测追溯）。"""
    if weights_df is None or weights_df.empty or "date" not in weights_df.columns:
        return

    name_map = _fund_name_map(result)

    value_cols = [c for c in weights_df.columns if c not in {"date", "portfolio_value"}]
    rows = []
    for _, row in weights_df.iterrows():
        date = row["date"]
        for col in value_cols:
            weight = float(row.get(col, 0.0) or 0.0)
            if weight > 1e-6:
                rows.append({
                    "date": date,
                    "ts_code": col,
                    "fund_name": fund_display_name(col, name_map),
                    "weight": weight,
                })

    if not rows:
        return

    df = pd.DataFrame(rows).sort_values(["date", "weight"], ascending=[True, False])
    st.subheader("每期入选基金")
    st.caption("展示每个调仓日实际获得非零权重的基金清单，便于追溯自动选基结果。")
    from dashboard.schema import ViewModel
    render_table(
        ViewModel("selected_funds", "每期入选基金", "table", df),
        height=360,
    )


def _render_stage4(stage4: dict) -> None:
    for key in ["alerts", "triggers", "high_frequency"]:
        if key in stage4:
            render_table(stage4[key], height=360)
