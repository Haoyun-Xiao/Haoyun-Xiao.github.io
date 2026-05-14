from __future__ import annotations

from copy import deepcopy
from typing import Any

import pandas as pd
import streamlit as st

from dashboard.schema import DashboardParameter, DashboardRunResult
from dashboard.schema.parameters import (
    CONSTRAINT_OPTIONS,
    SCORECARD_OPTIONS,
    SOFT_PENALTY_OPTIONS,
    benchmark_label,
    build_stage_params,
    constraint_label,
    default_parameter_schema,
    scorecard_label,
    soft_penalty_label,
)


def render_backtest_control(result: DashboardRunResult, fund_options: list[str]) -> tuple[dict, str | None]:
    schema = default_parameter_schema(fund_options)
    defaults = _defaults_from_snapshot(schema, result.params_snapshot)
    values: dict[str, Any] = {}
    key_prefix = f"backtest_{result.run_id}"

    st.subheader("组合回测")
    st.caption("这里集中配置基金池、打分卡、优化约束和回测参数。页面默认值优先读取当前 run 的参数快照。")

    with st.expander("基金池与基准", expanded=True):
        for item in schema[:7]:
            values[item.key] = _render_widget(item, defaults[item.key], key_prefix)

    with st.expander("打分卡配置", expanded=True):
        item = schema[7]
        values[item.key] = _render_widget(item, defaults[item.key], key_prefix)

    with st.expander("优化与约束", expanded=True):
        for item in schema[8:12]:
            values[item.key] = _render_widget(item, defaults[item.key], key_prefix)

    with st.expander("回测与监控", expanded=True):
        for item in schema[12:]:
            values[item.key] = _render_widget(item, defaults[item.key], key_prefix)

    params = build_stage_params(values, schema)
    cols = st.columns([1, 1])
    action = None
    with cols[0]:
        if st.button("重新运行全流程", type="primary", use_container_width=True, key=f"{key_prefix}_run"):
            action = "run"
    with cols[1]:
        if st.button("读取/刷新现有结果", use_container_width=True, key=f"{key_prefix}_refresh"):
            action = "refresh"

    with st.expander("当前页面参数预览", expanded=False):
        st.json(params, expanded=False)
    return params, action


def _defaults_from_snapshot(schema: list[DashboardParameter], snapshot: dict | None) -> dict[str, Any]:
    snapshot = snapshot or {}
    defaults: dict[str, Any] = {}
    for item in schema:
        value = _nested_get(snapshot, item.target)
        if value is None and item.key == "transaction_cost":
            value = _nested_get(snapshot, "stage2.optimization.transaction_cost")
        defaults[item.key] = deepcopy(item.default if value is None else value)
    return defaults


def _nested_get(data: dict, dotted_key: str) -> Any:
    node: Any = data
    for part in dotted_key.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def _render_widget(item: DashboardParameter, default: Any, key_prefix: str):
    key = f"{key_prefix}_{item.key}"
    if item.widget == "multiselect":
        options = item.options or []
        default_values = [value for value in (default or []) if value in options]
        return st.multiselect(item.label, options=options, default=default_values, key=key)
    if item.widget == "selectbox":
        options = item.options or []
        index = options.index(default) if default in options else 0
        format_func = benchmark_label if item.key == "benchmark.index_code" else str
        return st.selectbox(item.label, options=options, index=index, format_func=format_func, key=key)
    if item.widget == "slider":
        return st.slider(item.label, item.min_value, item.max_value, default, item.step, key=key)
    if item.widget == "scorecard_weights":
        return _scorecard_weights_widget(item, default, key)
    if item.widget == "constraints_config":
        return _constraints_widget(item, default, key)
    if item.widget == "penalties_config":
        return _penalties_widget(item, default, key)
    if item.widget == "checkbox":
        return st.checkbox(item.label, value=bool(default), key=key)
    if item.widget == "date":
        return str(st.date_input(item.label, value=pd.Timestamp(default), key=key))
    return st.text_input(item.label, value=str(default), key=key)


def _scorecard_weights_widget(item: DashboardParameter, default: Any, key: str) -> dict[str, float]:
    defaults = dict(default or {})
    default_enabled = [name for name, value in defaults.items() if float(value or 0) > 0]
    selected = st.multiselect(
        item.label,
        options=item.options or list(SCORECARD_OPTIONS),
        default=default_enabled,
        format_func=scorecard_label,
        key=f"{key}_selected",
    )
    if not selected:
        st.warning("请至少选择一个打分卡。")
    weights = {}
    for name in item.options or list(SCORECARD_OPTIONS):
        if name in selected:
            default_weight = float(defaults.get(name, 0.25) or 0)
            weights[name] = st.number_input(
                scorecard_label(name),
                min_value=0.0,
                max_value=1.0,
                value=default_weight if default_weight > 0 else 0.25,
                step=0.05,
                format="%.2f",
                key=f"{key}_{name}",
            )
        else:
            weights[name] = 0.0
    total = sum(weights.values())
    if selected and total <= 0:
        st.warning("已选择的打分卡权重合计必须大于 0。")
    elif total > 0:
        st.caption(f"当前权重合计：{total:.2f}，综合分会按该合计归一化。")
    return weights


def _constraints_widget(item: DashboardParameter, default: Any, key: str) -> dict[str, Any]:
    defaults = dict(default or {})
    selected = st.multiselect(
        item.label,
        options=item.options or list(CONSTRAINT_OPTIONS),
        default=[name for name in item.options or list(CONSTRAINT_OPTIONS) if bool((defaults.get(name, {}) or {}).get("enabled", False))],
        format_func=constraint_label,
        key=f"{key}_selected",
    )
    cfg: dict[str, Any] = {
        "fully_invested": True,
        "no_short": True,
        "factor_deviation": {"enabled": False, "threshold_sigma": 0.30},
        "industry_deviation": {"enabled": False, "threshold_pct": 0.03},
        "threshold_relaxation": defaults.get("threshold_relaxation", {"enabled": True, "relax_factor": 1.5, "max_steps": 3}),
    }

    d = defaults.get("max_weight", {})
    cfg["max_weight"] = {
        "enabled": "max_weight" in selected,
        "max_weight": st.slider("单基金权重上限", 0.01, 1.00, float(d.get("max_weight", 0.20)), 0.01, key=f"{key}_max_weight"),
    }
    d = defaults.get("min_weight", {})
    cfg["min_weight"] = {
        "enabled": "min_weight" in selected,
        "min_weight": st.slider("单基金权重下限", 0.00, 0.20, float(d.get("min_weight", 0.02)), 0.005, key=f"{key}_min_weight"),
    }
    d = defaults.get("max_volatility", {})
    cfg["max_volatility"] = {
        "enabled": "max_volatility" in selected,
        "max_volatility": st.slider("年化波动率上限", 0.01, 0.80, float(d.get("max_volatility", 0.18)), 0.01, key=f"{key}_max_volatility"),
    }
    d = defaults.get("absolute_factor_exposure", {})
    cfg["absolute_factor_exposure"] = {
        "enabled": "absolute_factor_exposure" in selected,
        "max_abs_exposure": st.slider("单一风格绝对暴露上限", 0.10, 5.00, float(d.get("max_abs_exposure", 1.50)), 0.10, key=f"{key}_abs_factor"),
        "factors": d.get("factors", ["BETA", "RSTR", "LNCAP", "EARNYILD", "GROWTH", "LEVERAGE", "LIQUIDITY", "RESVOL", "BTOP", "NLSIZE"]),
    }
    d = defaults.get("industry_concentration", {})
    cfg["industry_concentration"] = {
        "enabled": "industry_concentration" in selected,
        "max_industry_weight": st.slider("单行业权重上限", 0.05, 1.00, float(d.get("max_industry_weight", 0.35)), 0.01, key=f"{key}_max_industry_weight"),
        "max_top3_weight": st.slider("前三大行业合计上限", 0.10, 1.00, float(d.get("max_top3_weight", 0.70)), 0.01, key=f"{key}_max_top3_weight"),
        "max_hhi": st.slider("行业集中度 HHI 上限", 0.02, 1.00, float(d.get("max_hhi", 0.25)), 0.01, key=f"{key}_max_hhi"),
    }
    d = defaults.get("turnover", {})
    cfg["turnover"] = {
        "enabled": "turnover" in selected,
        "max_turnover": st.slider("单次换手率上限", 0.00, 1.00, float(d.get("max_turnover", 0.30)), 0.01, key=f"{key}_turnover"),
    }
    st.caption("满仓和禁止做空作为基础约束始终启用。风格和行业约束使用定期报告穿透后的最新可用画像。")
    return cfg


def _penalties_widget(item: DashboardParameter, default: Any, key: str) -> dict[str, Any]:
    defaults = dict(default or {})
    selected = st.multiselect(
        item.label,
        options=item.options or list(SOFT_PENALTY_OPTIONS),
        default=[name for name in item.options or list(SOFT_PENALTY_OPTIONS) if bool((defaults.get(name, {}) or {}).get("enabled", False))],
        format_func=soft_penalty_label,
        key=f"{key}_selected",
    )
    cfg: dict[str, Any] = {}
    d = defaults.get("factor_exposure", {})
    cfg["factor_exposure"] = {
        "enabled": "factor_exposure" in selected,
        "lambda": st.slider("风格暴露惩罚强度", 0.0, 1.0, float(d.get("lambda", 0.01)), 0.005, key=f"{key}_factor_lambda"),
        "target": st.slider("风格暴露目标值", -2.0, 2.0, float(d.get("target", 0.0)), 0.1, key=f"{key}_factor_target"),
        "factors": d.get("factors", ["BETA", "RSTR", "LNCAP", "EARNYILD", "GROWTH", "LEVERAGE", "LIQUIDITY", "RESVOL", "BTOP", "NLSIZE"]),
    }
    d = defaults.get("industry_hhi", {})
    cfg["industry_hhi"] = {
        "enabled": "industry_hhi" in selected,
        "lambda": st.slider("行业集中度惩罚强度", 0.0, 1.0, float(d.get("lambda", 0.02)), 0.005, key=f"{key}_hhi_lambda"),
    }
    d = defaults.get("max_industry", {})
    cfg["max_industry"] = {
        "enabled": "max_industry" in selected,
        "lambda": st.slider("单行业过高惩罚强度", 0.0, 1.0, float(d.get("lambda", 0.02)), 0.005, key=f"{key}_max_industry_lambda"),
        "target": st.slider("单行业惩罚起点", 0.05, 1.0, float(d.get("target", 0.25)), 0.01, key=f"{key}_max_industry_target"),
    }
    st.caption("软惩罚进入目标函数，用于偏好更稳健的组合；它不会像硬约束一样直接判定不可行。")
    return cfg
