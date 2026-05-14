from __future__ import annotations

import pandas as pd
import streamlit as st

from dashboard.adapters import AdapterRegistry
from dashboard.adapters.io import display_dataframe
from dashboard.components import render_table
from dashboard.execution.artifacts import ArtifactStore
from dashboard.schema import DashboardRunResult, ViewModel


def render_post_system(registry: AdapterRegistry, result: DashboardRunResult | None) -> None:
    tabs = st.tabs(["监控告警", "数据健康", "系统日志"])
    with tabs[0]:
        _render_stage4(result)
    with tabs[1]:
        _render_data_health(result)
    with tabs[2]:
        _render_system(registry, result)


def build_data_health_table(result: DashboardRunResult | None) -> pd.DataFrame:
    if result is None:
        return pd.DataFrame()
    fund_list = result.views.get("fund_analysis", {}).get("fund_list")
    if fund_list is None or fund_list.empty or not isinstance(fund_list.data, pd.DataFrame):
        return pd.DataFrame()
    funds = fund_list.data.copy()
    code_col = "ts_code" if "ts_code" in funds.columns else funds.columns[0]
    name_col = "fund_name" if "fund_name" in funds.columns else code_col

    rows = []
    for _, row in funds.iterrows():
        code = str(row.get(code_col))
        rows.append(
            {
                "ts_code": code,
                "fund_name": str(row.get(name_col, code)),
                "has_nav": _view_has_code(result, "fund_analysis", "nav", code),
                "has_score": _view_has_code(result, "stage1", "dimension_scores", code) or _view_has_code(result, "fund_analysis", "score_history", code),
                "has_alpha": _view_has_code(result, "fund_analysis", "alpha_exposure", code),
                "has_style": _view_has_code(result, "fund_analysis", "style_history", code) or _view_has_code(result, "fund_analysis", "style_exposure", code),
                "has_industry": _view_has_code(result, "fund_analysis", "industry_exposure", code),
            }
        )
    health = pd.DataFrame(rows)
    for col in ["has_nav", "has_score", "has_alpha", "has_style", "has_industry"]:
        if col in health.columns:
            health[col] = health[col].astype(object)
    return health


def _view_has_code(result: DashboardRunResult, module_id: str, view_id: str, code: str) -> bool:
    view = result.views.get(module_id, {}).get(view_id)
    if view is None or view.empty or not isinstance(view.data, pd.DataFrame):
        return False
    df = view.data
    for col in ["ts_code", "fund_code", "code"]:
        if col in df.columns and (df[col].astype(str) == code).any():
            return True
    return False


def _render_stage4(result: DashboardRunResult | None) -> None:
    if result is None:
        return
    stage4 = result.views.get("stage4", {})
    for key in ["alerts", "triggers", "high_frequency"]:
        if key in stage4:
            render_table(stage4[key], height=360)


def _render_data_health(result: DashboardRunResult | None) -> None:
    st.subheader("数据健康")
    st.caption("按基金检查当前 run 是否具备净值、打分、Alpha、风格画像和行业画像数据，用于排查基金无法进入优化或缺少画像的问题。")
    health = build_data_health_table(result)
    if health.empty:
        st.info("当前没有可用的基金数据健康信息。")
        return
    display = health.drop(columns=["ts_code"], errors="ignore")
    render_table(ViewModel("data_health", "数据健康简表", "table", display), height=420)


def _render_system(registry: AdapterRegistry, result: DashboardRunResult | None) -> None:
    st.subheader("模块注册表")
    st.dataframe(display_dataframe(pd.DataFrame(registry.metadata_table())), use_container_width=True, hide_index=True)
    if result is None:
        return
    st.subheader("运行信息")
    st.write(
        {
            "run_id": result.run_id,
            "status": result.status,
            "started_at": result.started_at,
            "finished_at": result.finished_at,
            "error": result.error,
            "artifacts": {key: str(path) for key, path in result.artifacts.items()},
        }
    )
    if result.project_root is not None:
        store = ArtifactStore(result.project_root)
        cols = st.columns([1, 1])
        with cols[0]:
            if st.button("清理旧运行结果", use_container_width=True, key="system_cleanup_runs"):
                store.cleanup()
                st.success("已按保留策略清理旧运行结果。")
        with cols[1]:
            if st.button("清理失败运行", use_container_width=True, key="system_cleanup_failed_runs"):
                count = store.clear_failed_runs()
                st.success(f"已清理 {count} 个失败运行。")
    with st.expander("运行日志", expanded=False):
        st.text(result.raw_logs or "暂无日志。")
