from __future__ import annotations

from dashboard.schema import DashboardParameter


BENCHMARK_OPTIONS = {
    "000300_SH": "沪深300",
    "000905_SH": "中证500",
    "000906_SH": "中证800",
    "000852_SH": "中证1000",
}

SCORECARD_OPTIONS = {
    "excess_return": "超额收益",
    "absolute_return": "绝对收益",
    "win_rate": "超额胜率",
    "absolute_win_rate": "绝对胜率",
    "ulcer_index": "回撤痛苦指数",
    "downside_capture": "下行捕获",
}

DEFAULT_SCORECARD_WEIGHTS = {
    "excess_return": 0.25,
    "absolute_return": 0.0,
    "win_rate": 0.25,
    "absolute_win_rate": 0.0,
    "ulcer_index": 0.25,
    "downside_capture": 0.25,
}

DEFAULT_CONSTRAINTS_CONFIG = {
    "fully_invested": True,
    "no_short": True,
    "max_weight": {"enabled": True, "max_weight": 0.20},
    "min_weight": {"enabled": True, "min_weight": 0.02},
    "max_volatility": {"enabled": True, "max_volatility": 0.18},
    "absolute_factor_exposure": {
        "enabled": True,
        "max_abs_exposure": 1.50,
        "factors": ["BETA", "RSTR", "LNCAP", "EARNYILD", "GROWTH", "LEVERAGE", "LIQUIDITY", "RESVOL", "BTOP", "NLSIZE"],
    },
    "industry_concentration": {
        "enabled": True,
        "max_industry_weight": 0.35,
        "max_top3_weight": 0.70,
        "max_hhi": 0.25,
    },
    "turnover": {"enabled": False, "max_turnover": 0.30},
    "factor_deviation": {"enabled": False, "threshold_sigma": 0.30},
    "industry_deviation": {"enabled": False, "threshold_pct": 0.03},
    "threshold_relaxation": {"enabled": True, "relax_factor": 1.5, "max_steps": 3},
}

CONSTRAINT_OPTIONS = {
    "max_weight": "单基金权重上限",
    "min_weight": "单基金权重下限",
    "max_volatility": "年化波动率上限",
    "absolute_factor_exposure": "绝对风格暴露上限",
    "industry_concentration": "行业集中度上限",
    "turnover": "单次换手率上限",
}

DEFAULT_SOFT_PENALTIES_CONFIG = {
    "factor_exposure": {
        "enabled": True,
        "lambda": 0.01,
        "target": 0.0,
        "factors": ["BETA", "RSTR", "LNCAP", "EARNYILD", "GROWTH", "LEVERAGE", "LIQUIDITY", "RESVOL", "BTOP", "NLSIZE"],
    },
    "industry_hhi": {"enabled": True, "lambda": 0.02},
    "max_industry": {"enabled": False, "lambda": 0.02, "target": 0.25},
}

SOFT_PENALTY_OPTIONS = {
    "factor_exposure": "风格暴露偏离惩罚",
    "industry_hhi": "行业集中度惩罚",
    "max_industry": "单行业过高惩罚",
}


def default_parameter_schema(fund_options: list[str]) -> list[DashboardParameter]:
    default_funds = fund_options[:7]
    return [
        DashboardParameter("fund_pool", "基金池", "multiselect", default_funds, "stage2.fund_pool", options=fund_options),
        DashboardParameter("auto_fund_pool.enabled", "启用自动选基", "checkbox", False, "stage2.auto_fund_pool.enabled"),
        DashboardParameter("auto_fund_pool.mode", "自动选基模式", "selectbox", "by_tag", "stage2.auto_fund_pool.mode", options=["by_tag", "global_top"]),
        DashboardParameter("auto_fund_pool.top_n_per_tag", "每标签选取数量", "slider", 2, "stage2.auto_fund_pool.top_n_per_tag", 1, 5, 1),
        DashboardParameter("auto_fund_pool.min_composite_score", "最低综合得分", "slider", 30.0, "stage2.auto_fund_pool.min_composite_score", 0.0, 60.0, 5.0),
        DashboardParameter("auto_fund_pool.max_total_funds", "总基金数上限", "slider", 12, "stage2.auto_fund_pool.max_total_funds", 5, 20, 1),
        DashboardParameter("benchmark.index_code", "基准", "selectbox", "000300_SH", "stage2.benchmark.index_code", options=list(BENCHMARK_OPTIONS)),
        DashboardParameter("performance_dimensions.weights", "打分卡与权重", "scorecard_weights", DEFAULT_SCORECARD_WEIGHTS, "stage1.performance_dimensions.weights", options=list(SCORECARD_OPTIONS)),
        DashboardParameter("optimization.risk_aversion", "风险厌恶系数", "slider", 3.0, "stage2.optimization.risk_aversion", 0.0, 10.0, 0.25),
        DashboardParameter("optimization.turnover_penalty_lambda", "换手惩罚强度", "slider", 0.003, "stage2.optimization.turnover_penalty_lambda", 0.0, 0.05, 0.001),
        DashboardParameter("transaction_cost", "交易成本", "slider", 0.003, "stage3.transaction_cost", 0.0, 0.05, 0.001),
        DashboardParameter("constraints", "约束条件", "constraints_config", DEFAULT_CONSTRAINTS_CONFIG, "stage2.constraints", options=list(CONSTRAINT_OPTIONS)),
        DashboardParameter("optimization.soft_penalties", "软惩罚", "penalties_config", DEFAULT_SOFT_PENALTIES_CONFIG, "stage2.optimization.soft_penalties", options=list(SOFT_PENALTY_OPTIONS)),
        DashboardParameter("start_date", "回测开始", "date", "2021-01-01", "stage3.start_date"),
        DashboardParameter("end_date", "回测结束", "date", "2025-12-31", "stage3.end_date"),
        DashboardParameter("enable_stage4_rules", "启用投后监控", "checkbox", True, "stage3.enable_stage4_rules"),
        DashboardParameter("monitoring.max_consecutive_nav_gap_days", "净值断更容忍天数", "slider", 5, "stage4.monitoring.max_consecutive_nav_gap_days", 3, 15, 1),
        DashboardParameter("monitoring.daily_weight_drift_threshold", "日频权重漂移阈值", "slider", 0.05, "stage4.monitoring.daily_weight_drift_threshold", 0.02, 0.15, 0.01),
    ]


def benchmark_label(code: str) -> str:
    return f"{code} ({BENCHMARK_OPTIONS.get(code, code)})"


def scorecard_label(code: str) -> str:
    return SCORECARD_OPTIONS.get(code, code)


def constraint_label(code: str) -> str:
    return CONSTRAINT_OPTIONS.get(code, code)


def soft_penalty_label(code: str) -> str:
    return SOFT_PENALTY_OPTIONS.get(code, code)


def set_nested_value(target: dict, dotted_key: str, value) -> None:
    parts = dotted_key.split(".")
    node = target
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    node[parts[-1]] = value


def build_stage_params(values: dict, schema: list[DashboardParameter]) -> dict:
    params: dict = {"stage1": {}, "stage2": {}, "stage3": {}, "stage4": {}}
    for item in schema:
        if item.key not in values:
            continue
        target_parts = item.target.split(".")
        stage = target_parts[0]
        if stage not in params:
            continue
        set_nested_value(params[stage], ".".join(target_parts[1:]) if len(target_parts) > 1 else item.key, values[item.key])
    return params
