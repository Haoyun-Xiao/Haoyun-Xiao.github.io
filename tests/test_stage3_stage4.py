import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
import cvxpy as cp

STAGE2_SCRIPTS = Path(__file__).resolve().parents[1] / "stage2" / "scripts"
if str(STAGE2_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(STAGE2_SCRIPTS))

from stage2.scripts.step5_portfolio_optimization import _build_objective, _validate_hard_constraint_feasibility, relaxed_solve
from stage3.backtest_engine import backtest_with_dynamic_weights
from stage3.attribution_engine import (
    build_attribution_outputs,
    build_consistency_checks,
    build_industry_attribution,
    build_rebalance_attribution,
    build_style_attribution,
)
from stage3.metrics import calculate_metrics
from stage3.interfaces import BacktestInput, PortfolioState
from stage3 import simulation_engine
from stage4.constraint_checker import ConstraintChecker
from stage4.event_detector import EventDetector
from stage4.high_frequency_monitor import HighFrequencyMonitor
from stage4.industry_regression import IndustryRegressionMonitor
from stage4.rebalance_trigger import RebalanceTrigger, RebalanceTriggerConfig
from stage4.risk_monitor import RiskMonitor
from stage4.rolling_regression import RollingRegressionMonitor
from stage4.interfaces import Alert


def test_hard_constraint_precheck_rejects_too_few_funds_for_max_weight():
    config = {
        "fully_invested": True,
        "no_short": True,
        "max_weight": {"enabled": True, "max_weight": 0.2},
    }

    try:
        _validate_hard_constraint_feasibility(config, n_funds=4, as_of_date=pd.Timestamp("2021-02-01"))
    except ValueError as exc:
        assert "max_weight" in str(exc)
        assert "at least 5" in str(exc)
    else:
        raise AssertionError("Expected infeasible max_weight precheck to raise")


def test_relaxed_solve_keeps_hard_weight_constraints():
    params = {
        "E": np.array([1.0, 0.0]),
        "covariance": np.eye(2) * 0.01,
    }
    config = {
        "fully_invested": True,
        "no_short": True,
        "max_weight": {"enabled": True, "max_weight": 0.6},
        "min_weight": {"enabled": True, "min_weight": 0.1},
    }

    weights, removed, is_fallback = relaxed_solve(params, 2, config, pd.DataFrame({"ts_code": ["A", "B"]}))

    assert not is_fallback
    assert removed == []
    assert weights.max() <= 0.6 + 1e-6
    assert weights[weights > 1e-6].min() >= 0.1 - 1e-6


def test_backtest_engine_runs_with_simple_inputs():
    weights = pd.DataFrame([
        {"date": pd.Timestamp("2024-01-01"), "A": 0.5, "B": 0.5},
        {"date": pd.Timestamp("2024-01-03"), "A": 0.4, "B": 0.6},
    ])
    returns = pd.DataFrame(
        {"A": [0.0, 0.01, -0.02], "B": [0.0, 0.00, 0.01]},
        index=pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03"]),
    )
    result = backtest_with_dynamic_weights(BacktestInput(weights=weights, returns=returns))
    assert not result.nav.empty
    assert "annualized_return" in result.metrics
    assert not result.weights_history.empty


def test_attribution_outputs_reconcile_simple_backtest():
    weights = pd.DataFrame([
        {"date": pd.Timestamp("2024-01-01"), "A": 0.6, "B": 0.4},
        {"date": pd.Timestamp("2024-01-03"), "A": 0.5, "B": 0.5},
    ])
    returns = pd.DataFrame(
        {"A": [0.01, -0.02], "B": [0.02, 0.01]},
        index=pd.to_datetime(["2024-01-02", "2024-01-03"]),
    )

    result = backtest_with_dynamic_weights(
        BacktestInput(weights=weights, returns=returns, transaction_cost=0.01)
    )
    outputs = build_attribution_outputs(result)
    daily = outputs["daily_fund"]
    period = outputs["period_fund"]

    expected_daily = (
        daily.assign(expected=lambda df: df["weight_begin"] * df["fund_return"])
        .groupby("date")[["gross_contribution", "expected"]]
        .sum()
    )
    assert np.allclose(expected_daily["gross_contribution"], expected_daily["expected"])
    assert np.allclose(
        period["gross_contribution"].sum(),
        daily["gross_contribution"].sum(),
    )
    assert "cost" not in outputs
    assert "summary" not in outputs


def test_attribution_outputs_tolerate_backtest_output_without_daily_field():
    class LegacyBacktestOutput:
        nav = pd.Series([1.0, 1.01])
        transaction_log = pd.DataFrame({"date": ["2024-01-02"], "turnover": [0.1], "cost": [0.001]})

    outputs = build_attribution_outputs(LegacyBacktestOutput())

    assert outputs["daily_fund"].empty
    assert list(outputs["daily_fund"].columns) == [
        "date",
        "ts_code",
        "weight_begin",
        "fund_return",
        "gross_contribution",
        "period_start",
        "period_end",
        "is_rebalance_day",
    ]
    assert "cost" not in outputs


def test_extended_attribution_outputs_cover_rebalance_style_and_industry():
    daily = pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-02", "2024-01-02"]),
            "ts_code": ["A", "B"],
            "weight_begin": [0.6, 0.4],
            "fund_return": [0.01, 0.02],
            "gross_contribution": [0.006, 0.008],
            "period_start": [pd.Timestamp("2024-01-01")] * 2,
            "period_end": [pd.Timestamp("2024-01-02")] * 2,
            "is_rebalance_day": [False, False],
        }
    )
    weights = pd.DataFrame([{"date": pd.Timestamp("2024-01-01"), "A": 0.6, "B": 0.4}])
    step4 = {
        pd.Timestamp("2024-01-01"): {
            "factor_exposure": pd.DataFrame({"BETA": [1.0, 0.5]}, index=["A", "B"]),
            "industry_exposure": pd.DataFrame({"ind_A": [0.8, 0.2]}, index=["A", "B"]),
        }
    }
    factor_returns = pd.DataFrame({"BETA": [0.01]}, index=[pd.Timestamp("2024-01-02")])
    industry_returns = pd.DataFrame({"ind_A": [0.02]}, index=[pd.Timestamp("2024-01-02")])

    rebalance = build_rebalance_attribution(daily, weights)
    style = build_style_attribution(daily, step4, factor_returns)
    industry = build_industry_attribution(daily, step4, industry_returns)
    checks = build_consistency_checks(daily, daily.groupby(["period_start", "period_end", "ts_code"], as_index=False)["gross_contribution"].sum(), style, industry)

    assert set(rebalance["action"]) == {"新增"}
    assert "残差" in set(style["factor"])
    assert "残差" in set(industry["industry"])
    assert set(checks["status"]) == {"通过"}


def test_rebalance_attribution_uses_fund_names_when_available():
    daily = pd.DataFrame(
        {
            "date": [pd.Timestamp("2024-01-02")],
            "ts_code": ["A"],
            "weight_begin": [1.0],
            "fund_return": [0.01],
            "gross_contribution": [0.01],
            "period_start": [pd.Timestamp("2024-01-01")],
            "period_end": [pd.Timestamp("2024-01-02")],
        }
    )
    weights = pd.DataFrame([{"date": pd.Timestamp("2024-01-01"), "A": 1.0}])
    fund_info = pd.DataFrame({"ts_code": ["A"], "fund_name": ["基金A"]})

    rebalance = build_rebalance_attribution(daily, weights, fund_info)

    assert rebalance["fund_name"].iloc[0] == "基金A"


def test_consistency_checks_mark_missing_exposure_attribution_as_missing_data():
    daily = pd.DataFrame({"gross_contribution": [0.01]})
    period = pd.DataFrame({"gross_contribution": [0.01]})

    checks = build_consistency_checks(daily, period, pd.DataFrame(), pd.DataFrame())

    statuses = dict(zip(checks["check"], checks["status"]))
    assert statuses["日度贡献合计 vs 周期贡献合计"] == "通过"
    assert statuses["日度贡献合计 vs 风格归因合计"] == "缺数据"
    assert statuses["日度贡献合计 vs 行业归因合计"] == "缺数据"


def test_successful_stage3_run_clears_stale_optimization_failure(tmp_path, monkeypatch):
    stale = tmp_path / "optimization_failures.csv"
    stale.write_text("date,stage,message\n2021-02-01,stage2_step5,old failure\n", encoding="utf-8")
    monkeypatch.setattr(simulation_engine, "STAGE3_OUTPUT_DIR", tmp_path)

    simulation_engine._clear_optimization_failure()

    cleared = pd.read_csv(stale)
    assert list(cleared.columns) == ["date", "stage", "message"]
    assert cleared.empty


def test_constraint_checker_uses_actual_drifted_weights():
    state = PortfolioState(
        date=pd.Timestamp("2024-01-31"),
        weights=pd.Series({"A": 0.25, "B": 0.75}),
        nav=1.0,
        fund_navs=pd.Series({"A": 1.0, "B": 1.0}),
        last_rebalance_date=pd.Timestamp("2024-01-01"),
        target_weights=pd.Series({"A": 0.20, "B": 0.80}),
        anchor_weights=pd.Series({"A": 0.20, "B": 0.80}),
    )
    alerts = ConstraintChecker().evaluate(state)
    assert any(alert.alert_type == "max_weight_breach" for alert in alerts)


def test_constraint_checker_uses_configured_weight_limits(monkeypatch):
    monkeypatch.setattr(
        "stage4.constraint_checker.load_stage4_config",
        lambda: {"monitoring": {"max_weight": 0.35, "max_turnover": 0.42}},
    )

    checker = ConstraintChecker()

    assert checker.config.max_weight == 0.35
    assert checker.config.max_turnover == 0.42


def test_risk_monitor_does_not_report_weight_drift_as_style_drift():
    state = PortfolioState(
        date=pd.Timestamp("2024-01-31"),
        weights=pd.Series({"A": 0.10, "B": 0.90}),
        nav=1.0,
        fund_navs=pd.Series({"A": 1.0, "B": 1.0}),
        last_rebalance_date=pd.Timestamp("2024-01-01"),
        anchor_weights=pd.Series({"A": 0.50, "B": 0.50}),
    )
    alerts = RiskMonitor().evaluate(state)
    assert not any(alert.alert_type == "style_drift" for alert in alerts)


def test_risk_monitor_detects_factor_exposure_style_drift():
    state = PortfolioState(
        date=pd.Timestamp("2024-01-31"),
        weights=pd.Series({"A": 0.50, "B": 0.50}),
        nav=1.0,
        fund_navs=pd.Series({"A": 1.0, "B": 1.0}),
        last_rebalance_date=pd.Timestamp("2024-01-01"),
        factor_exposure=pd.Series({"BETA": 0.80, "RSTR": 0.10}),
        anchor_factor_exposure=pd.Series({"BETA": 0.40, "RSTR": 0.00}),
    )

    alerts = RiskMonitor().evaluate(state)

    assert any(alert.alert_type == "style_drift" and alert.metric_value == 0.4 for alert in alerts)


def test_event_detector_warns_when_nav_data_missing():
    state = PortfolioState(
        date=pd.Timestamp("2024-01-31"),
        weights=pd.Series({"A": 0.50, "B": 0.50}),
        nav=1.0,
        fund_navs=pd.Series(dtype=float),
        last_rebalance_date=pd.Timestamp("2024-01-01"),
    )
    alerts = EventDetector().evaluate(state)
    assert any(alert.alert_type == "data_break" for alert in alerts)


def test_rebalance_trigger_handles_scheduled_and_critical_alerts():
    trigger = RebalanceTrigger()
    scheduled = trigger.evaluate(pd.Timestamp("2024-01-31"), [], [pd.Timestamp("2024-01-31")])
    assert scheduled is not None and scheduled.trigger_type == "scheduled"

    red_alert = Alert(
        alert_type="max_weight_breach",
        date=pd.Timestamp("2024-01-31"),
        entity_id="A",
        severity="red",
        metric_value=0.3,
        threshold=0.2,
        message="breach",
        scope="fund",
    )
    emergency = trigger.evaluate(pd.Timestamp("2024-01-31"), [red_alert], [pd.Timestamp("2024-01-31")])
    assert emergency is not None and emergency.action == "emergency_rebuild"


def test_constraint_checker_detects_factor_and_industry_breaches():
    state = PortfolioState(
        date=pd.Timestamp("2024-01-31"),
        weights=pd.Series({"A": 0.50, "B": 0.50}),
        nav=1.0,
        fund_navs=pd.Series({"A": 1.0, "B": 1.0}),
        last_rebalance_date=pd.Timestamp("2024-01-01"),
        factor_exposure=pd.Series({"beta": 0.8, "size": 0.5}),
        benchmark_factor_exposure=pd.Series({"beta": 0.1, "size": 0.1}),
        industry_exposure=pd.Series({"ind_A": 0.8, "ind_B": 0.2}),
        benchmark_industry_exposure=pd.Series({"ind_A": 0.4, "ind_B": 0.6}),
    )
    alerts = ConstraintChecker().evaluate(state)
    types = {alert.alert_type for alert in alerts}
    assert "factor_deviation_breach" in types
    assert "industry_deviation_breach" in types


def test_factor_deviation_threshold_is_single_factor_gap():
    state = PortfolioState(
        date=pd.Timestamp("2024-01-31"),
        weights=pd.Series({"A": 0.50, "B": 0.50}),
        nav=1.0,
        fund_navs=pd.Series({"A": 1.0, "B": 1.0}),
        last_rebalance_date=pd.Timestamp("2024-01-01"),
        factor_exposure=pd.Series({"BETA": 0.20, "RSTR": 0.20, "LNCAP": 0.20, "GROWTH": 0.20}),
        benchmark_factor_exposure=pd.Series({"BETA": 0.00, "RSTR": 0.00, "LNCAP": 0.00, "GROWTH": 0.00}),
    )

    alerts = ConstraintChecker().evaluate(state)

    assert not any(alert.alert_type == "factor_deviation_breach" for alert in alerts)


def test_industry_deviation_threshold_is_single_industry_gap():
    state = PortfolioState(
        date=pd.Timestamp("2024-01-31"),
        weights=pd.Series({"A": 0.50, "B": 0.50}),
        nav=1.0,
        fund_navs=pd.Series({"A": 1.0, "B": 1.0}),
        last_rebalance_date=pd.Timestamp("2024-01-01"),
        anchor_weights=pd.Series({"A": 0.50, "B": 0.50}),
        industry_exposure=pd.Series({"ind_A": 0.34, "ind_B": 0.33, "ind_C": 0.33}),
        benchmark_industry_exposure=pd.Series({"ind_A": 0.32, "ind_B": 0.34, "ind_C": 0.34}),
    )

    risk_alerts = RiskMonitor().evaluate(state)
    constraint_alerts = ConstraintChecker().evaluate(state)

    assert not any(alert.alert_type == "industry_deviation" for alert in risk_alerts)
    assert not any(alert.alert_type == "industry_deviation_breach" for alert in constraint_alerts)


def test_risk_monitor_detects_real_industry_deviation():
    state = PortfolioState(
        date=pd.Timestamp("2024-01-31"),
        weights=pd.Series({"A": 0.50, "B": 0.50}),
        nav=1.0,
        fund_navs=pd.Series({"A": 1.0, "B": 1.0}),
        last_rebalance_date=pd.Timestamp("2024-01-01"),
        anchor_weights=pd.Series({"A": 0.50, "B": 0.50}),
        industry_exposure=pd.Series({"ind_A": 0.9, "ind_B": 0.1}),
        benchmark_industry_exposure=pd.Series({"ind_A": 0.3, "ind_B": 0.7}),
    )
    alerts = RiskMonitor().evaluate(state)
    assert any(alert.alert_type == "industry_deviation" for alert in alerts)


def test_event_detector_detects_stale_nav_days_from_metadata():
    state = PortfolioState(
        date=pd.Timestamp("2024-01-31"),
        weights=pd.Series({"A": 0.5}),
        nav=1.0,
        fund_navs=pd.Series({"A": 1.0}),
        last_rebalance_date=pd.Timestamp("2024-01-01"),
        metadata={"last_valid_nav_dates": {"A": pd.Timestamp("2024-01-20")}},
    )
    alerts = EventDetector().evaluate(state)
    assert any(alert.alert_type == "nav_stale" for alert in alerts)
    assert all(alert.severity == "yellow" for alert in alerts)


def test_rolling_regression_uses_factor_anchor_not_weight_anchor():
    dates = pd.date_range("2024-01-01", periods=80, freq="B")
    beta_series = [0.01 if i % 2 == 0 else -0.01 for i in range(80)]
    factor_returns = pd.DataFrame({"beta": beta_series, "size": [0.0] * 80}, index=dates)
    portfolio_returns = pd.Series(beta_series, index=dates)
    state = PortfolioState(
        date=dates[-1],
        weights=pd.Series({"FUND_A": 1.0}),
        nav=1.0,
        fund_navs=pd.Series({"FUND_A": 1.0}),
        last_rebalance_date=dates[0],
        anchor_weights=pd.Series({"FUND_A": 1.0}),
        anchor_factor_exposure=pd.Series({"beta": 1.0, "size": 0.0}),
    )
    alerts = RollingRegressionMonitor().evaluate(state, portfolio_returns=portfolio_returns, factor_returns=factor_returns)
    assert len(alerts) == 0


def test_high_frequency_daily_monitor_detects_weight_drift():
    state = PortfolioState(
        date=pd.Timestamp("2024-01-31"),
        weights=pd.Series({"A": 0.7, "B": 0.3}),
        nav=1.0,
        fund_navs=pd.Series({"A": 1.0, "B": 1.0}),
        last_rebalance_date=pd.Timestamp("2024-01-01"),
        anchor_weights=pd.Series({"A": 0.5, "B": 0.5}),
    )
    alerts = HighFrequencyMonitor().daily_monitor(state)
    assert any(alert.alert_type == "daily_weight_drift" for alert in alerts)


def test_stage4_yaml_config_is_loaded():
    monitor = HighFrequencyMonitor()
    assert monitor.config.daily_weight_drift_threshold == 0.05
    detector = EventDetector()
    assert detector.config.max_consecutive_nav_gap_days == 5
    risk_monitor = RiskMonitor()
    assert risk_monitor.config.industry_deviation_pct == 0.03


def test_last_trading_day_of_week_handles_friday_holiday():
    trade_dates = pd.DatetimeIndex(pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04"]))

    assert simulation_engine._is_last_trading_day_of_week(pd.Timestamp("2024-01-04"), trade_dates)
    assert not simulation_engine._is_last_trading_day_of_week(pd.Timestamp("2024-01-03"), trade_dates)


def test_yellow_alerts_escalate_after_configured_days():
    trigger = RebalanceTrigger(config=RebalanceTriggerConfig(alert_escalation_days=2))
    yellow_alert = Alert(
        alert_type="daily_weight_drift",
        date=pd.Timestamp("2024-01-02"),
        entity_id="portfolio",
        severity="yellow",
        metric_value=0.06,
        threshold=0.05,
        message="yellow",
        scope="portfolio",
    )

    first = trigger.evaluate(pd.Timestamp("2024-01-02"), [yellow_alert], [])
    second = trigger.evaluate(pd.Timestamp("2024-01-03"), [yellow_alert], [])

    assert first is not None and first.action == "record_only"
    assert second is not None
    assert second.severity == "critical"
    assert second.action == "emergency_rebuild"


def test_linear_alpha_mapping_has_no_positive_floor():
    cfg = yaml.safe_load((Path(__file__).resolve().parents[1] / "stage2" / "config.yaml").read_text(encoding="utf-8"))

    assert cfg["alpha_mapping"]["linear"]["intercept"] == 0.0


def test_optimizer_turnover_penalty_is_separate_from_transaction_cost():
    w = cp.Variable(2)
    params = {
        "E": np.array([1.0, 0.0]),
        "covariance": np.zeros((2, 2)),
        "risk_aversion": 0.0,
        "w_prev": np.array([0.0, 1.0]),
        "transaction_cost": 100.0,
        "turnover_penalty_lambda": 0.0,
    }
    problem = cp.Problem(_build_objective(w, params), [cp.sum(w) == 1, w >= 0])

    problem.solve()

    assert w.value[0] > 0.99


def test_industry_regression_monitor_detects_industry_drift():
    dates = pd.date_range("2024-01-01", periods=80, freq="B")
    industry_series = [0.01 if i % 2 == 0 else -0.01 for i in range(80)]
    industry_returns = pd.DataFrame({"ind_????": industry_series, "ind_??": [0.0] * 80}, index=dates)
    portfolio_returns = pd.Series(industry_series, index=dates)
    state = PortfolioState(
        date=dates[-1],
        weights=pd.Series({"A": 1.0}),
        nav=1.0,
        fund_navs=pd.Series({"A": 1.0}),
        last_rebalance_date=dates[0],
        metadata={"benchmark_industry_returns": pd.Series([0.0] * 80, index=dates)},
    )
    alerts = IndustryRegressionMonitor().evaluate(state, portfolio_returns=portfolio_returns, industry_returns=industry_returns)
    assert any(alert.alert_type == "weekly_industry_drift" for alert in alerts)




def test_industry_regression_monitor_skips_without_benchmark_return_anchor():
    dates = pd.date_range("2024-01-01", periods=80, freq="B")
    industry_series = [0.01 if i % 2 == 0 else -0.01 for i in range(80)]
    industry_returns = pd.DataFrame({"ind_????": industry_series, "ind_??": [0.0] * 80}, index=dates)
    portfolio_returns = pd.Series(industry_series, index=dates)
    state = PortfolioState(
        date=dates[-1],
        weights=pd.Series({"A": 1.0}),
        nav=1.0,
        fund_navs=pd.Series({"A": 1.0}),
        last_rebalance_date=dates[0],
    )
    alerts = IndustryRegressionMonitor().evaluate(state, portfolio_returns=portfolio_returns, industry_returns=industry_returns)
    assert alerts == []

def test_metrics_use_trading_day_annualization():
    dates = pd.date_range("2024-01-01", periods=252, freq="B")
    nav = pd.Series(np.linspace(1.0, 1.2, len(dates)), index=dates)
    metrics = calculate_metrics(nav)
    assert metrics["annualized_return"] > 0

