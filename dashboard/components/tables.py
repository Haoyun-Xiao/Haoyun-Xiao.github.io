from __future__ import annotations

import pandas as pd
import streamlit as st

from dashboard.adapters.io import display_dataframe
from dashboard.schema import ViewModel


def source_note(view: ViewModel) -> None:
    if view.source:
        st.caption(f"数据来源：{view.source}")


def render_table(view: ViewModel, height: int | None = None) -> None:
    st.subheader(view.title)
    if view.empty:
        st.info("当前模块未产出该视图。")
        source_note(view)
        return
    data = display_dataframe(view.data) if isinstance(view.data, pd.DataFrame) else view.data
    st.dataframe(data, use_container_width=True, hide_index=True, height=height)
    source_note(view)


def metric_cards(view: ViewModel) -> None:
    st.subheader(view.title)
    data = view.data
    if view.empty:
        st.info("当前模块未产出该视图。")
        source_note(view)
        return
    if isinstance(data, pd.DataFrame) and {"metric", "value"}.issubset(data.columns):
        records = data.to_dict("records")
    elif isinstance(data, dict):
        records = [{"metric": key, "value": value} for key, value in data.items()]
    else:
        st.dataframe(data, use_container_width=True)
        return
    cols = st.columns(min(4, max(1, len(records))))
    for idx, row in enumerate(records[:8]):
        value = row.get("value")
        display = f"{value:.4f}" if isinstance(value, float) else str(value)
        cols[idx % len(cols)].metric(str(row.get("metric")), display)
    source_note(view)
