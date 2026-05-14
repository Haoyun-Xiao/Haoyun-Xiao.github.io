from __future__ import annotations

import pandas as pd
import streamlit as st

from dashboard.adapters import AdapterRegistry
from dashboard.adapters.io import display_dataframe
from dashboard.execution.artifacts import ArtifactStore
from dashboard.schema import DashboardRunResult


def render_system_page(registry: AdapterRegistry, result: DashboardRunResult | None) -> None:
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
            if st.button("清理旧运行结果", use_container_width=True):
                store.cleanup()
                st.success("已按保留策略清理旧运行结果。")
        with cols[1]:
            if st.button("清理失败运行", use_container_width=True):
                count = store.clear_failed_runs()
                st.success(f"已清理 {count} 个失败运行。")
    with st.expander("运行日志", expanded=False):
        st.text(result.raw_logs or "暂无日志。")
