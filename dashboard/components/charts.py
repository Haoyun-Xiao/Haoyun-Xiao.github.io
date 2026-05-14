from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from dashboard.adapters.io import COLUMN_LABELS, FACTOR_LABELS, rename_fund_code_columns, replace_code_only_fund_columns
from dashboard.schema import ViewModel


PRIMARY_COLOR = "#a8323a"
BENCHMARK_COLOR = "#2f70c9"
EXCESS_COLOR = "rgba(160,160,160,0.22)"
DRAWDOWN_COLOR = "rgba(168,50,58,0.18)"


def line_series(view: ViewModel, y_title: str = "数值", key: str | None = None) -> None:
    st.subheader(view.title)
    if view.empty:
        st.info("当前模块未产出该视图。")
        return
    data = rename_fund_code_columns(view.data) if isinstance(view.data, pd.DataFrame) else view.data
    st.line_chart(data, use_container_width=True)
    if view.source:
        st.caption(f"数据来源：{view.source}")


def nav_drawdown(view: ViewModel, key: str | None = None) -> None:
    st.subheader(view.title)
    if view.empty:
        st.info("当前模块未产出该视图。")
        return
    data = view.data
    frame = data.rename("组合业绩").to_frame() if isinstance(data, pd.Series) else data.copy()
    chart_key = key or f"{view.view_id}_perf"
    frame = _filter_date_range(frame, chart_key)
    _performance_drawdown_chart(frame, primary_col=frame.columns[0], benchmark_col=_find_benchmark_col(frame), key=chart_key)
    if view.source:
        st.caption(f"数据来源：{view.source}")


def fund_performance_chart(view: ViewModel, ts_code: str, key: str | None = None) -> None:
    st.subheader(view.title if view else "基金业绩与回撤")
    if view is None or view.empty or not isinstance(view.data, pd.DataFrame) or "ts_code" not in view.data.columns:
        st.info("当前模块未产出该视图。")
        return
    fund_df = view.data[view.data["ts_code"].astype(str) == str(ts_code)].copy()
    if fund_df.empty or "date" not in fund_df.columns:
        st.info("当前基金没有净值视图。")
        return
    fund_df["date"] = pd.to_datetime(fund_df["date"], errors="coerce")
    fund_df = fund_df.dropna(subset=["date"]).set_index("date").sort_index()
    cols = [col for col in ["基金业绩", "基准业绩"] if col in fund_df.columns]
    if "基金业绩" not in cols:
        st.info("当前基金没有可用净值。")
        return
    chart_key = key or f"fund_perf_{ts_code}"
    frame = _filter_date_range(fund_df[cols], chart_key)
    _performance_drawdown_chart(frame, primary_col="基金业绩", benchmark_col="基准业绩" if "基准业绩" in cols else None, key=chart_key)
    if view.source:
        st.caption(f"数据来源：{view.source}")


def _filter_date_range(frame: pd.DataFrame, key: str) -> pd.DataFrame:
    if frame.empty:
        return frame
    data = frame.copy()
    if not isinstance(data.index, pd.DatetimeIndex):
        data.index = pd.to_datetime(data.index, errors="coerce")
        data = data[data.index.notna()]
    data = data.sort_index()
    if data.empty:
        return data

    start = data.index.min().date()
    end = data.index.max().date()
    selected = st.date_input(
        "选择区间",
        value=(start, end),
        min_value=start,
        max_value=end,
        key=f"{key}_date_range",
    )
    if isinstance(selected, tuple) and len(selected) == 2:
        begin, finish = selected
        return data[(data.index.date >= begin) & (data.index.date <= finish)]
    return data


def _performance_drawdown_chart(frame: pd.DataFrame, primary_col: str, benchmark_col: str | None, key: str) -> None:
    perf = frame.copy().apply(pd.to_numeric, errors="coerce").dropna(how="all")
    if perf.empty or primary_col not in perf.columns:
        st.info("当前模块未产出该视图。")
        return
    perf = perf.dropna(subset=[primary_col])
    perf = perf / perf.iloc[0]
    primary_ret = perf[primary_col] - 1.0
    benchmark_ret = perf[benchmark_col] - 1.0 if benchmark_col and benchmark_col in perf.columns else None
    excess_ret = primary_ret - benchmark_ret if benchmark_ret is not None else None
    primary_dd = perf[primary_col] / perf[primary_col].cummax() - 1.0
    benchmark_dd = perf[benchmark_col] / perf[benchmark_col].cummax() - 1.0 if benchmark_col and benchmark_col in perf.columns else None

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        row_heights=[0.68, 0.32],
        vertical_spacing=0.025,
        subplot_titles=("累计收益", "回撤"),
    )
    if excess_ret is not None:
        fig.add_trace(
            go.Scatter(
                x=excess_ret.index,
                y=excess_ret,
                name="超额收益",
                mode="lines",
                line=dict(color="rgba(120,120,120,0.35)", width=1),
                fill="tozeroy",
                fillcolor=EXCESS_COLOR,
            ),
            row=1,
            col=1,
        )
    fig.add_trace(go.Scatter(x=primary_ret.index, y=primary_ret, name=primary_col, mode="lines", line=dict(color=PRIMARY_COLOR, width=2.8)), row=1, col=1)
    if benchmark_ret is not None:
        fig.add_trace(go.Scatter(x=benchmark_ret.index, y=benchmark_ret, name=benchmark_col, mode="lines", line=dict(color=BENCHMARK_COLOR, width=2.2)), row=1, col=1)
    fig.add_trace(
        go.Scatter(x=primary_dd.index, y=primary_dd, name=f"{primary_col}回撤", mode="lines", line=dict(color=PRIMARY_COLOR, width=1.6), fill="tozeroy", fillcolor=DRAWDOWN_COLOR),
        row=2,
        col=1,
    )
    if benchmark_dd is not None:
        fig.add_trace(go.Scatter(x=benchmark_dd.index, y=benchmark_dd, name=f"{benchmark_col}回撤", mode="lines", line=dict(color=BENCHMARK_COLOR, width=1.5)), row=2, col=1)
    fig.update_yaxes(tickformat=".0%", gridcolor="rgba(0,0,0,0.10)", zeroline=True, zerolinecolor="rgba(0,0,0,0.25)", row=1, col=1)
    fig.update_yaxes(tickformat=".0%", gridcolor="rgba(0,0,0,0.10)", zeroline=True, zerolinecolor="rgba(0,0,0,0.25)", row=2, col=1)
    fig.update_layout(
        height=520,
        margin=dict(l=20, r=20, t=38, b=16),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="center", x=0.5),
        hovermode="x unified",
        plot_bgcolor="white",
        paper_bgcolor="white",
    )
    tickvals, ticktext = _year_start_ticks(perf.index)
    if tickvals:
        fig.update_xaxes(tickmode="array", tickvals=tickvals, ticktext=ticktext, row=2, col=1)
    st.plotly_chart(fig, use_container_width=True, key=key)


def _year_start_ticks(index: pd.Index) -> tuple[list[pd.Timestamp], list[str]]:
    dates = pd.to_datetime(index, errors="coerce")
    dates = dates[~pd.isna(dates)]
    if len(dates) == 0:
        return [], []
    frame = pd.Series(pd.to_datetime(dates)).sort_values()
    ticks = [pd.Timestamp(group.iloc[0]) for _, group in frame.groupby(frame.dt.year)]
    return ticks, [f"{tick.year}-{tick.month:02d}" for tick in ticks]


def _find_benchmark_col(frame: pd.DataFrame) -> str | None:
    for col in ["基准业绩", "指数业绩", "benchmark", "Benchmark"]:
        if col in frame.columns:
            return col
    return None


def weight_bar(view: ViewModel, key: str | None = None, show_text: bool = False) -> None:
    st.subheader(view.title)
    df = view.data
    if view.empty or not isinstance(df, pd.DataFrame):
        st.info("当前模块未产出该视图。")
        return
    df = replace_code_only_fund_columns(df)
    name_col = "fund_name" if "fund_name" in df.columns else df.columns[0]
    value_col = "weight" if "weight" in df.columns else df.select_dtypes("number").columns[-1]
    plot_df = df.sort_values(value_col, ascending=True)
    trace = dict(x=plot_df[value_col], y=plot_df[name_col], orientation="h", marker_color="#0f766e")
    if show_text:
        trace["text"] = [f"{value:.1%}" for value in plot_df[value_col]]
        trace["textposition"] = "outside"
    fig = go.Figure(go.Bar(**trace))
    max_value = pd.to_numeric(plot_df[value_col], errors="coerce").max()
    if pd.notna(max_value) and max_value > 0:
        fig.update_xaxes(range=[0, max_value * (1.18 if show_text else 1.05)])
    fig.update_layout(height=max(320, 28 * len(plot_df)), margin=dict(l=20, r=40, t=20, b=20), xaxis_tickformat=".1%", plot_bgcolor="white")
    st.plotly_chart(fig, use_container_width=True, key=key or f"{view.view_id}_weight_bar")
    if view.source:
        st.caption(f"数据来源：{view.source}")


def bar_comparison(
    view: ViewModel,
    key_col: str | None = None,
    key: str | None = None,
    show_text: bool = False,
    series_cols: tuple[str, ...] | None = None,
) -> None:
    st.subheader(view.title)
    df = view.data
    if view.empty or not isinstance(df, pd.DataFrame):
        st.info("当前模块未产出该视图。")
        return
    key_col = key_col or df.columns[0]
    plot_df = df.copy()
    if key_col == "factor":
        plot_df[key_col] = plot_df[key_col].map(lambda value: FACTOR_LABELS.get(str(value), value))
    fig = go.Figure()
    colors = {"portfolio": PRIMARY_COLOR, "benchmark": BENCHMARK_COLOR, "deviation": "#9ca3af"}
    for col in series_cols or ("portfolio", "benchmark", "deviation"):
        if col in plot_df.columns:
            trace_kwargs = dict(name=COLUMN_LABELS.get(col, col), x=plot_df[key_col], y=plot_df[col], marker_color=colors.get(col, PRIMARY_COLOR))
            if show_text:
                trace_kwargs["text"] = [f"{v:.2f}" for v in plot_df[col]]
                trace_kwargs["textposition"] = "outside"
            fig.add_trace(go.Bar(**trace_kwargs))
    fig.update_layout(height=420, margin=dict(l=20, r=20, t=20, b=20), barmode="group", plot_bgcolor="white")
    st.plotly_chart(fig, use_container_width=True, key=key or f"{view.view_id}_bar_comparison")
    if view.source:
        st.caption(f"数据来源：{view.source}")
