from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dashboard.views.backtest_control import render_backtest_control
from dashboard.views.fund_research import render_fund_research
from dashboard.views.portfolio_construction import render_portfolio_construction
from dashboard.views.portfolio_overview import render_portfolio_overview
from dashboard.views.post_system import render_post_system
from dashboard.views.return_attribution import render_return_attribution
from dashboard.views.risk_exposure import render_risk_exposure


st.set_page_config(page_title="FOF 组合配置工作台", page_icon="📊", layout="wide", initial_sidebar_state="expanded")


@st.cache_data(show_spinner=False)
def load_fund_options() -> list[str]:
    path = PROJECT_ROOT / "stage1" / "outputs" / "final_rankings.csv"
    if not path.exists():
        return []
    df = pd.read_csv(path, encoding="utf-8-sig")
    if "fund_name" not in df.columns:
        return []
    return df["fund_name"].dropna().astype(str).drop_duplicates().tolist()


def build_services():
    adapters_module = importlib.import_module("dashboard.adapters")
    registry_module = importlib.import_module("dashboard.adapters.registry")
    backend_module = importlib.import_module("dashboard.execution.backend")
    orchestrator_module = importlib.import_module("dashboard.execution.orchestrator")
    importlib.reload(registry_module)
    importlib.reload(backend_module)
    importlib.reload(orchestrator_module)
    importlib.reload(adapters_module)
    registry = adapters_module.build_default_registry(PROJECT_ROOT)
    orchestrator = orchestrator_module.DashboardOrchestrator(PROJECT_ROOT, registry)
    return registry, orchestrator


def render_global_sidebar(orchestrator, result):
    st.sidebar.title("运行结果")
    st.sidebar.caption(f"当前 run：{result.run_id}")
    st.sidebar.caption(f"状态：{result.status}")
    runs = orchestrator.list_runs()
    if not runs:
        if st.sidebar.button("刷新现有结果", use_container_width=True):
            return orchestrator.load_existing(result.params_snapshot)
        return None

    labels = [_run_label(run) for run in runs]
    run_ids = [run["run_id"] for run in runs]
    index = run_ids.index(result.run_id) if result.run_id in run_ids else 0
    selected_label = st.sidebar.selectbox("切换历史 run", labels, index=index)
    selected_run_id = run_ids[labels.index(selected_label)]
    if st.sidebar.button("加载选择的 run", use_container_width=True):
        loaded = orchestrator.load_run(selected_run_id)
        if loaded is None:
            st.sidebar.error("无法加载该 run。")
        return loaded
    if st.sidebar.button("刷新当前 run", use_container_width=True):
        loaded = orchestrator.load_run(result.run_id)
        return loaded or orchestrator.load_existing(result.params_snapshot)
    return None


def _run_label(run: dict) -> str:
    finished = str(run.get("finished_at") or "")[:19].replace("T", " ")
    return f"{run.get('run_id')} | {run.get('status')} | {finished}"


def main() -> None:
    registry, orchestrator = build_services()
    if "dashboard_result" not in st.session_state:
        st.session_state.dashboard_result = orchestrator.load_existing({})

    sidebar_result = render_global_sidebar(orchestrator, st.session_state.dashboard_result)
    if sidebar_result is not None:
        st.session_state.dashboard_result = sidebar_result

    result = st.session_state.dashboard_result
    st.title("FOF 组合配置工作台")
    st.caption("本地研究与展示工作台：配置、基金研究、组合分析、风险暴露、收益归因和投后监控分模块展示。")
    if result.status == "failed":
        st.error(result.error or "运行失败")

    tabs = st.tabs(["组合回测", "基金研究", "组合总览", "组合构建", "风险暴露", "收益归因", "投后与系统"])
    with tabs[0]:
        params, action = render_backtest_control(result, load_fund_options())
        if action == "run":
            with st.spinner("正在运行 Stage 1-4 全流程..."):
                st.session_state.dashboard_result = orchestrator.run_pipeline(params)
            result = st.session_state.dashboard_result
            st.rerun()
        elif action == "refresh":
            st.session_state.dashboard_result = orchestrator.load_existing(params)
            result = st.session_state.dashboard_result
            st.rerun()

    result = st.session_state.dashboard_result
    with tabs[1]:
        render_fund_research(result)
    with tabs[2]:
        render_portfolio_overview(result)
    with tabs[3]:
        render_portfolio_construction(result)
    with tabs[4]:
        render_risk_exposure(result)
    with tabs[5]:
        render_return_attribution(result)
    with tabs[6]:
        render_post_system(registry, result)


if __name__ == "__main__":
    main()
