from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard.adapters.io import dated_files, display_dataframe, file_date, fund_display_name, read_csv, rename_fund_code_columns
from dashboard.components import render_table
from dashboard.components.charts import fund_performance_chart
from dashboard.schema import DashboardRunResult, ViewModel
from dashboard.views.fund_center import _filter_fund, _render_filtered_table, _render_score_history


def render_fund_research(result: DashboardRunResult) -> None:
    stage1 = result.views.get("stage1", {})
    fund_views = result.views.get("fund_analysis", {})
    tabs = st.tabs(["基金池与排名", "单基金研究"])

    with tabs[0]:
        _render_fund_pool_and_ranking(result)
        _render_score_history_overview(stage1.get("score_history"), result)

    with tabs[1]:
        _render_single_fund_research(fund_views)


def _render_fund_pool_and_ranking(result: DashboardRunResult) -> None:
    st.subheader("基金池与排名")
    st.caption("选择一个历史截面，查看该截面下所有基金的维度打分、综合排名和基金池基础信息。默认显示最新截面。")
    snapshot = _selected_score_snapshot(result)
    if snapshot.empty:
        st.info("当前没有可用的截面打分数据。")
        return

    ranking = snapshot.sort_values("composite_score", ascending=False) if "composite_score" in snapshot.columns else snapshot
    ranking = ranking.copy()
    if "rank" not in ranking.columns and "composite_score" in ranking.columns:
        ranking["rank"] = ranking["composite_score"].rank(ascending=False, method="min")
    st.markdown("**基金综合排名**：按所选截面的综合得分排序，展示各维度得分和原始值。")
    st.dataframe(display_dataframe(ranking), use_container_width=True, hide_index=True, height=420)

    fund_list = _fund_list_for_snapshot(result, ranking)
    if not fund_list.empty:
        st.markdown("**基金列表**：展示所选截面的基金基础信息和当期综合得分，和上方排名使用同一个截面。")
        st.dataframe(display_dataframe(fund_list), use_container_width=True, hide_index=True, height=320)


def _selected_score_snapshot(result: DashboardRunResult) -> pd.DataFrame:
    choices = _score_snapshot_choices(result)
    if not choices:
        view = result.views.get("stage1", {}).get("dimension_scores")
        return _merge_fund_metadata(result, _dimension_score_display(view))
    labels = [item["label"] for item in choices]
    selected = st.selectbox("选择截面", options=labels, index=0, key="fund_research_score_snapshot")
    path = choices[labels.index(selected)]["path"]
    return _score_snapshot_table(result, path)


def _score_snapshot_choices(result: DashboardRunResult) -> list[dict]:
    choices = []
    seen = set()
    for output_dir in _stage1_score_dirs(result):
        for path in dated_files(output_dir, "dimension_scores"):
            date = file_date(path)
            if date is None:
                continue
            label = f"{date:%Y-%m-%d}"
            if label in seen:
                continue
            seen.add(label)
            choices.append({"date": date, "label": label, "path": path})
    return sorted(choices, key=lambda item: item["date"], reverse=True)


def _score_snapshot_table(result: DashboardRunResult, path) -> pd.DataFrame:
    scores = read_csv(path)
    if scores.empty:
        return pd.DataFrame()
    return _merge_fund_metadata(result, scores)


def _stage1_output_dir(result: DashboardRunResult):
    if result.artifacts and "stage1" in result.artifacts:
        return result.artifacts["stage1"]
    if result.project_root is not None:
        return result.project_root / "stage1" / "outputs"
    return None


def _stage1_score_dirs(result: DashboardRunResult) -> list:
    dirs = []
    artifact_dir = result.artifacts.get("stage1") if result.artifacts else None
    if artifact_dir is not None:
        dirs.append(artifact_dir)
    if result.project_root is not None:
        base_dir = result.project_root / "stage1" / "outputs"
        if base_dir not in dirs:
            dirs.append(base_dir)
    return dirs


def _merge_fund_metadata(result: DashboardRunResult, scores: pd.DataFrame) -> pd.DataFrame:
    if scores.empty or "ts_code" not in scores.columns:
        return scores
    fund_list = result.views.get("fund_analysis", {}).get("fund_list")
    if fund_list is None or fund_list.empty or not isinstance(fund_list.data, pd.DataFrame):
        return scores
    meta_cols = [col for col in ["ts_code", "fund_name", "category", "manager", "status"] if col in fund_list.data.columns and (col == "ts_code" or col not in scores.columns)]
    if not meta_cols:
        return scores
    meta = fund_list.data[meta_cols].drop_duplicates("ts_code")
    return scores.merge(meta, on="ts_code", how="left")


def _fund_list_for_snapshot(result: DashboardRunResult, ranking: pd.DataFrame) -> pd.DataFrame:
    if ranking.empty:
        return pd.DataFrame()
    cols = [col for col in ["ts_code", "fund_name", "category", "manager", "composite_score", "rank"] if col in ranking.columns]
    return ranking[cols].copy()


def _dimension_score_display(view: ViewModel | None) -> pd.DataFrame:
    if view is None or view.empty or not isinstance(view.data, pd.DataFrame):
        return pd.DataFrame()
    df = view.data.copy()
    preferred = [
        "ts_code",
        "fund_name",
        "category",
        "excess_return_score",
        "absolute_return_score",
        "win_rate_score",
        "absolute_win_rate_score",
        "ulcer_index_score",
        "downside_capture_score",
        "composite_score",
    ]
    columns = [col for col in preferred if col in df.columns]
    if not columns:
        columns = list(df.columns)
    return df[columns].copy()


def _render_dimension_scores(view: ViewModel | None) -> None:
    st.subheader("维度打分卡")
    st.caption("展示当前截面下每只基金在各个打分维度上的得分，以及综合得分。这里用于主观看基金质量和决定基金池。")
    display = _dimension_score_display(view)
    if display.empty:
        st.info("当前没有可用的维度打分卡数据。")
        return
    score_cols = [col for col in display.columns if col.endswith("_score") or col == "composite_score"]
    if score_cols and {"ts_code", "fund_name"}.intersection(display.columns):
        label_col = "fund_name" if "fund_name" in display.columns else "ts_code"
        heat = display.set_index(label_col)[score_cols].apply(pd.to_numeric, errors="coerce")
        fig = go.Figure(go.Heatmap(z=heat.values, x=score_cols, y=heat.index, colorscale="RdYlGn", zmin=0, zmax=100))
        fig.update_layout(height=max(320, 26 * len(heat)), margin=dict(l=20, r=20, t=20, b=20))
        st.plotly_chart(fig, use_container_width=True, key="fund_research_dimension_heatmap")
    st.dataframe(display_dataframe(display), use_container_width=True, hide_index=True, height=420)
    if view and view.source:
        st.caption(f"数据来源：{view.source}")


def _render_score_history_overview(view: ViewModel | None, result: DashboardRunResult) -> None:
    st.subheader("历史截面综合得分")
    if view is None or view.empty or not isinstance(view.data, pd.DataFrame):
        st.info("当前没有历史截面综合得分数据。")
        return
    history = view.data.copy()
    if not {"date", "ts_code", "composite_score"}.issubset(history.columns):
        st.info("当前历史得分数据缺少必要字段。")
        return
    name_map = _fund_name_map(result)
    funds = history["ts_code"].dropna().astype(str).drop_duplicates().tolist()
    selected = st.multiselect(
        "选择基金",
        options=funds,
        default=funds[:5] if len(funds) > 5 else funds,
        format_func=lambda code: fund_display_name(code, name_map),
        key="fund_research_score_history_select",
    )
    if not selected:
        st.info("请至少选择一只基金。")
        return
    pivot = history[history["ts_code"].astype(str).isin(selected)].pivot_table(index="date", columns="ts_code", values="composite_score", aggfunc="mean")
    st.line_chart(rename_fund_code_columns(pivot, name_map), use_container_width=True)
    st.dataframe(display_dataframe(history[history["ts_code"].astype(str).isin(selected)]), use_container_width=True, hide_index=True, height=300)
    st.caption(f"数据来源：{view.source}")


def _render_single_fund_research(views: dict) -> None:
    fund_list = views.get("fund_list")
    selection = _fund_selection(fund_list, "fund_research_single")
    if selection is None:
        st.info("当前没有可用的基金列表。")
        return
    code, name, selected_row = selection
    st.subheader("单基金概览")
    st.dataframe(display_dataframe(selected_row), use_container_width=True, hide_index=True)
    fund_performance_chart(views.get("nav"), code, key=f"fund_research_nav_{code}")
    _render_alpha_signal(views.get("alpha_exposure"), code, name)
    _render_score_history(views.get("score_history"), code)


ALPHA_LABELS = {
    "accruals": "应计质量",
    "op_profitability": "经营盈利能力",
    "asset_growth": "资产增长",
    "sue": "盈利惊喜",
    "coverage": "分析覆盖度",
}


def _render_alpha_signal(view: ViewModel | None, code: str, name: str) -> None:
    st.subheader("Alpha 信号")
    if view is None or view.empty or not isinstance(view.data, pd.DataFrame):
        st.info("当前模块未产出该视图。")
        return
    df = _filter_fund(view.data, code, name).copy()
    if df.empty:
        st.info("当前基金没有 Alpha 信号数据。")
        return
    signal_cols = [col for col in ALPHA_LABELS if col in df.columns]
    if signal_cols:
        latest = df.tail(1).iloc[0]
        plot_df = pd.DataFrame(
            {
                "指标": [ALPHA_LABELS[col] for col in signal_cols],
                "数值": [pd.to_numeric(latest[col], errors="coerce") for col in signal_cols],
            }
        ).dropna()
        if not plot_df.empty:
            fig = go.Figure(go.Bar(x=plot_df["指标"], y=plot_df["数值"], marker_color="#0f766e"))
            fig.update_layout(height=300, margin=dict(l=20, r=20, t=20, b=20), plot_bgcolor="white")
            st.plotly_chart(fig, use_container_width=True, key=f"alpha_signal_{code}")
    st.dataframe(display_dataframe(df), use_container_width=True, hide_index=True)
    st.caption(f"数据来源：{view.source}")


def _fund_selection(fund_list: ViewModel | None, key: str) -> tuple[str, str, pd.DataFrame] | None:
    if fund_list is None or fund_list.empty or not isinstance(fund_list.data, pd.DataFrame):
        return None
    funds = fund_list.data.copy()
    label_col = "fund_name" if "fund_name" in funds.columns else "ts_code"
    code_col = "ts_code" if "ts_code" in funds.columns else label_col
    options = funds[label_col].dropna().astype(str).tolist()
    if not options:
        return None
    selected = st.selectbox("选择基金", options=options, key=key)
    selected_row = funds[funds[label_col].astype(str) == selected].head(1)
    code = str(selected_row.iloc[0][code_col]) if not selected_row.empty else selected
    return code, selected, selected_row


def _fund_name_map(result: DashboardRunResult) -> dict[str, str]:
    fund_list = result.views.get("fund_analysis", {}).get("fund_list")
    if fund_list is None or fund_list.empty or not isinstance(fund_list.data, pd.DataFrame):
        return {}
    df = fund_list.data
    if {"ts_code", "fund_name"}.issubset(df.columns):
        return dict(zip(df["ts_code"].astype(str), df["fund_name"].astype(str)))
    return {}
