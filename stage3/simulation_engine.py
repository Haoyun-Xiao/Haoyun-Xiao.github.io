from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from stage2.scripts.helpers import load_config as load_stage2_config, resolve_path
from stage2.scripts.step4_optimization_inputs import main as step4_main
from stage2.scripts.step5_portfolio_optimization import main as step5_main

from stage4.constraint_checker import ConstraintChecker
from stage4.event_detector import EventDetector
from stage4.high_frequency_monitor import HighFrequencyMonitor
from stage4.interfaces import PostTradeRule
from stage4.rebalance_trigger import RebalanceTrigger
from stage4.risk_monitor import RiskMonitor
from stage4.rolling_regression import RollingRegressionMonitor

from .backtest_engine import build_returns_from_nav, load_nav_matrix
from .attribution_engine import (
    build_attribution_outputs,
    build_consistency_checks,
    build_industry_attribution,
    build_rebalance_attribution,
    build_style_attribution,
)
from .interfaces import BacktestInput, PortfolioState, SimulationConfig
from .backtest_engine import backtest_with_dynamic_weights


STAGE3_DIR = Path(__file__).resolve().parent
STAGE3_OUTPUT_DIR = STAGE3_DIR / "outputs"
STAGE4_OUTPUT_DIR = STAGE3_DIR.parent / "stage4" / "outputs"

ALERT_COLUMNS = [
    "alert_type",
    "date",
    "entity_id",
    "severity",
    "metric_value",
    "threshold",
    "message",
    "scope",
]
TRIGGER_COLUMNS = [
    "trigger_type",
    "trigger_date",
    "severity",
    "action",
    "excluded_funds",
    "reason",
]
OPTIMIZATION_FAILURE_COLUMNS = ["date", "stage", "message"]


def _clear_optimization_failure() -> None:
    STAGE3_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(columns=OPTIMIZATION_FAILURE_COLUMNS).to_csv(
        STAGE3_OUTPUT_DIR / "optimization_failures.csv",
        index=False,
    )


def _clear_obsolete_attribution_outputs() -> None:
    for name in ["attribution_cost.csv", "attribution_summary.csv"]:
        path = STAGE3_OUTPUT_DIR / name
        if path.exists():
            path.unlink()


def load_config() -> dict:
    with open(STAGE3_DIR / "config.yaml", "r", encoding="utf-8") as file:
        return yaml.safe_load(file)


def load_sw_industry_returns(sw_daily_dir: Path) -> pd.DataFrame:
    industry_series = {}
    for csv_file in sw_daily_dir.glob('*.csv'):
        try:
            df = pd.read_csv(csv_file, encoding='utf-8-sig')
            if 'trade_date' not in df.columns:
                continue
            df['trade_date'] = pd.to_datetime(df['trade_date'], format='%Y%m%d', errors='coerce')
            df = df.dropna(subset=['trade_date']).sort_values('trade_date')
            if 'pct_change' in df.columns:
                series = pd.to_numeric(df['pct_change'], errors='coerce') / 100.0
            elif 'close' in df.columns:
                series = pd.to_numeric(df['close'], errors='coerce').pct_change()
            else:
                continue
            industry_name = str(df['name'].iloc[0]) if 'name' in df.columns and len(df) > 0 else csv_file.stem
            industry_series[f'ind_{industry_name}'] = pd.Series(series.values, index=df['trade_date'])
        except Exception:
            continue
    if not industry_series:
        return pd.DataFrame()
    return pd.DataFrame(industry_series).sort_index()


def generate_rebalance_dates(start_date, end_date, freq="QE-JAN"):
    cfg = load_stage2_config()
    index_daily_dir = resolve_path(cfg["paths"]["index_daily_dir"])
    bench_code = cfg["benchmark"]["index_code"]
    market_cal_path = index_daily_dir / f"{bench_code}.csv"
    market_df = pd.read_csv(market_cal_path, encoding="utf-8-sig")
    date_col = "trade_date" if "trade_date" in market_df.columns else market_df.columns[0]
    market_df[date_col] = pd.to_datetime(market_df[date_col], format="%Y%m%d", errors="coerce")
    trade_dates = pd.DatetimeIndex(market_df[date_col].dropna().unique()).sort_values()
    quarter_ends = pd.date_range(start=pd.Timestamp(start_date), end=pd.Timestamp(end_date), freq=freq)
    rebalance_dates = []
    for quarter_end in quarter_ends:
        future = trade_dates[trade_dates >= quarter_end]
        if len(future) > 0:
            rebalance_dates.append(future[0])
    return sorted(set([d for d in rebalance_dates if pd.Timestamp(start_date) <= d <= pd.Timestamp(end_date)]))


def _is_last_trading_day_of_week(date: pd.Timestamp, trade_dates: pd.DatetimeIndex) -> bool:
    date = pd.Timestamp(date)
    trade_dates = pd.DatetimeIndex(pd.to_datetime(trade_dates)).dropna().sort_values()
    if date not in trade_dates:
        return False
    year, week, _ = date.isocalendar()
    same_week = [
        trade_date
        for trade_date in trade_dates
        if trade_date.isocalendar().year == year and trade_date.isocalendar().week == week
    ]
    return bool(same_week) and date == max(same_week)


class StrategySimulator:
    def __init__(self, config: SimulationConfig):
        self.config = config
        self.stage2_config = load_stage2_config()
        self.stage3_config = load_config()
        self.nav_dir = resolve_path(self.stage2_config["paths"]["fund_nav_dir"])
        self.risk_monitor: PostTradeRule = RiskMonitor()
        self.constraint_checker: PostTradeRule = ConstraintChecker()
        self.event_detector: PostTradeRule = EventDetector()
        self.high_frequency_monitor = HighFrequencyMonitor()
        self.rebalance_trigger = RebalanceTrigger()
        self.rolling_monitor = RollingRegressionMonitor()

    def run(self) -> dict:
        _clear_optimization_failure()
        _clear_obsolete_attribution_outputs()
        rebalance_dates = generate_rebalance_dates(self.config.start_date, self.config.end_date)
        weights_history: list[dict] = []
        step4_results_by_date: dict[pd.Timestamp, dict] = {}
        previous_target_weights = None
        previous_target_factor_exposure = None
        w_prev = None

        for date in rebalance_dates:
            step4_result = step4_main(as_of_date=date, save_output=False)
            step4_results_by_date[pd.Timestamp(date)] = step4_result
            try:
                weights_df = step5_main(
                    w_prev=w_prev,
                    as_of_date=date,
                    save_output=False,
                    input_data=step4_result,
                )
            except ValueError as exc:
                self._write_optimization_failure(date, exc)
                raise
            weights_dict = weights_df.set_index("ts_code")["weight"].to_dict()
            weights_history.append({"date": date, **weights_dict})
            w_prev = pd.Series(weights_dict, dtype=float)

        if not weights_history:
            raise ValueError("No rebalance weights generated.")

        # 收集所有调仓日出现过的基金代码（不同日期可优化基金可能不同）
        codes = sorted({column for wh in weights_history for column in wh.keys() if column != "date"})
        weights_df = pd.DataFrame(weights_history)
        weights_df = weights_df.fillna(0.0)
        nav_df = load_nav_matrix(codes, self.nav_dir, self.config.start_date, self.config.end_date)
        returns_df = build_returns_from_nav(nav_df)
        result = backtest_with_dynamic_weights(BacktestInput(weights=weights_df, returns=returns_df, transaction_cost=self.config.transaction_cost))
        fund_info_for_attribution = _fund_info_from_step4_results(step4_results_by_date)
        attribution_outputs = build_attribution_outputs(result, fund_info_for_attribution)
        portfolio_returns = result.nav.pct_change().dropna()

        factor_returns = None
        industry_returns = None
        factor_returns_path = resolve_path(self.stage2_config["paths"].get("cne5_factor_returns", ""))
        if factor_returns_path.exists():
            try:
                factor_returns = pd.read_parquet(factor_returns_path)
                factor_returns.index = pd.to_datetime(factor_returns.index)
                factor_returns = factor_returns.sort_index()
            except Exception:
                factor_returns = None

        sw_daily_dir = resolve_path('../Data/sw_daily')
        if sw_daily_dir.exists():
            industry_returns = load_sw_industry_returns(sw_daily_dir)

        attribution_outputs["rebalance"] = build_rebalance_attribution(
            attribution_outputs["daily_fund"],
            weights_df,
            fund_info_for_attribution,
        )
        attribution_outputs["style"] = build_style_attribution(
            attribution_outputs["daily_fund"],
            step4_results_by_date,
            factor_returns,
        )
        attribution_outputs["industry"] = build_industry_attribution(
            attribution_outputs["daily_fund"],
            step4_results_by_date,
            industry_returns,
        )
        attribution_outputs["checks"] = build_consistency_checks(
            attribution_outputs["daily_fund"],
            attribution_outputs["period_fund"],
            attribution_outputs["style"],
            attribution_outputs["industry"],
        )

        alerts_log = []
        trigger_log = []
        weights_history_df = result.weights_history.fillna(0.0)
        monitor_calendar = pd.DatetimeIndex(result.nav.index).sort_values()
        daily_monitor_log = []
        for _, row in weights_history_df.iterrows():
            date = pd.Timestamp(row["date"])
            weight_series = pd.Series({c: row[c] for c in weights_history_df.columns if c not in {"date", "portfolio_value"}})
            fund_navs = nav_df.loc[date] if date in nav_df.index else pd.Series(dtype=float)
            step4_payload = step4_results_by_date.get(date)
            factor_exposure = None
            benchmark_factor_exposure = None
            industry_exposure = None
            benchmark_industry_exposure = None
            if step4_payload is not None:
                if "factor_exposure" in step4_payload and not step4_payload["factor_exposure"].empty:
                    matrix = step4_payload["factor_exposure"].reindex(weight_series.index).infer_objects(copy=False).fillna(0.0)
                    factor_exposure = (matrix.T * weight_series.reindex(matrix.index).fillna(0.0)).T.sum(axis=0)
                if "industry_exposure" in step4_payload and not step4_payload["industry_exposure"].empty:
                    matrix = step4_payload["industry_exposure"].reindex(weight_series.index).infer_objects(copy=False).fillna(0.0)
                    industry_exposure = (matrix.T * weight_series.reindex(matrix.index).fillna(0.0)).T.sum(axis=0)
                benchmark = step4_payload.get("benchmark", {})
                benchmark_factor_exposure = benchmark.get("factor_exposure")
                benchmark_industry_exposure = benchmark.get("industry_exposure")
            state = PortfolioState(
                date=date,
                weights=weight_series,
                nav=float(result.nav.loc[date]) if date in result.nav.index else float(row.get("portfolio_value", 0.0)),
                fund_navs=fund_navs,
                last_rebalance_date=date,
                target_weights=weight_series.copy(),
                anchor_weights=previous_target_weights.copy() if previous_target_weights is not None else weight_series.copy(),
                target_factor_exposure=factor_exposure.copy() if factor_exposure is not None else None,
                anchor_factor_exposure=previous_target_factor_exposure.copy() if previous_target_factor_exposure is not None else (factor_exposure.copy() if factor_exposure is not None else None),
                portfolio_value=float(row.get("portfolio_value", 0.0)),
                factor_exposure=factor_exposure,
                benchmark_factor_exposure=benchmark_factor_exposure,
                industry_exposure=industry_exposure,
                benchmark_industry_exposure=benchmark_industry_exposure,
                metadata={
                    "last_valid_nav_dates": {
                        code: (nav_df[code].loc[:date].dropna().index.max() if code in nav_df.columns and not nav_df[code].loc[:date].dropna().empty else None)
                        for code in weight_series.index
                    }
                },
            )
            alerts = []
            if self.config.enable_stage4_rules:
                alerts.extend(self.risk_monitor.evaluate(state))
                alerts.extend(self.constraint_checker.evaluate(state))
                alerts.extend(self.event_detector.evaluate(state))
                alerts.extend(self.high_frequency_monitor.daily_monitor(state))
                if _is_last_trading_day_of_week(date, monitor_calendar):
                    alerts.extend(self.high_frequency_monitor.weekly_monitor(state, portfolio_returns=portfolio_returns.loc[:date], factor_returns=factor_returns.loc[:date] if factor_returns is not None else None))
                    alerts.extend(self.high_frequency_monitor.weekly_industry_monitor(state, portfolio_returns=portfolio_returns.loc[:date], industry_returns=industry_returns.loc[:date] if industry_returns is not None else None))
                signal = self.rebalance_trigger.evaluate(date=date, alerts=alerts, rebalance_dates=rebalance_dates)
                if signal is not None:
                    trigger_log.append(signal.to_record())
            alerts_log.extend([alert.to_record() for alert in alerts])
            daily_monitor_log.extend([alert.to_record() for alert in alerts if alert.alert_type in {"daily_weight_drift", "rolling_style_drift", "weekly_industry_drift"}])
            previous_target_weights = weight_series.copy()
            previous_target_factor_exposure = factor_exposure.copy() if factor_exposure is not None else None

        output = {
            "nav": result.nav,
            "weights_history": result.weights_history,
            "turnover_series": result.turnover_series,
            "transaction_log": result.transaction_log,
            "attribution_daily_fund": attribution_outputs["daily_fund"],
            "attribution_period_fund": attribution_outputs["period_fund"],
            "attribution_category": attribution_outputs["category"],
            "attribution_weight_return": attribution_outputs["weight_return"],
            "attribution_rebalance": attribution_outputs["rebalance"],
            "attribution_style": attribution_outputs["style"],
            "attribution_industry": attribution_outputs["industry"],
            "attribution_checks": attribution_outputs["checks"],
            "metrics": result.metrics,
            "alerts_log": pd.DataFrame(alerts_log, columns=ALERT_COLUMNS),
            "trigger_log": pd.DataFrame(trigger_log, columns=TRIGGER_COLUMNS),
            "high_frequency_monitor_log": pd.DataFrame(daily_monitor_log, columns=ALERT_COLUMNS),
        }

        if not output["alerts_log"].empty:
            output["alerts_log"] = output["alerts_log"].assign(
                record_type="alert",
                category=lambda df: df.get("alert_type", ""),
                level=lambda df: df.get("severity", ""),
            )
        if not output["trigger_log"].empty:
            output["trigger_log"] = output["trigger_log"].assign(
                record_type="trigger",
                category=lambda df: df.get("trigger_type", ""),
                level=lambda df: df.get("severity", ""),
            )

        STAGE3_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        STAGE4_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        output["nav"].to_csv(STAGE3_OUTPUT_DIR / "nav.csv", header=["portfolio_nav"])
        output["weights_history"].to_csv(STAGE3_OUTPUT_DIR / "weights_history.csv", index=False)
        output["turnover_series"].to_csv(STAGE3_OUTPUT_DIR / "turnover.csv", index=False)
        output["transaction_log"].to_csv(STAGE3_OUTPUT_DIR / "transaction_log.csv", index=False)
        output["attribution_daily_fund"].to_csv(STAGE3_OUTPUT_DIR / "attribution_daily_fund.csv", index=False)
        output["attribution_period_fund"].to_csv(STAGE3_OUTPUT_DIR / "attribution_period_fund.csv", index=False)
        output["attribution_category"].to_csv(STAGE3_OUTPUT_DIR / "attribution_category.csv", index=False)
        output["attribution_weight_return"].to_csv(STAGE3_OUTPUT_DIR / "attribution_weight_return.csv", index=False)
        output["attribution_rebalance"].to_csv(STAGE3_OUTPUT_DIR / "attribution_rebalance.csv", index=False)
        output["attribution_style"].to_csv(STAGE3_OUTPUT_DIR / "attribution_style.csv", index=False)
        output["attribution_industry"].to_csv(STAGE3_OUTPUT_DIR / "attribution_industry.csv", index=False)
        output["attribution_checks"].to_csv(STAGE3_OUTPUT_DIR / "attribution_checks.csv", index=False)
        output["alerts_log"].to_csv(STAGE3_OUTPUT_DIR / "alerts_log.csv", index=False)
        output["trigger_log"].to_csv(STAGE3_OUTPUT_DIR / "trigger_log.csv", index=False)
        output["high_frequency_monitor_log"].to_csv(STAGE3_OUTPUT_DIR / "high_frequency_monitor_log.csv", index=False)
        pd.Series(output["metrics"], name="value").to_csv(STAGE3_OUTPUT_DIR / "metrics.csv")
        output["alerts_log"].to_csv(STAGE4_OUTPUT_DIR / "alerts_log.csv", index=False)
        output["trigger_log"].to_csv(STAGE4_OUTPUT_DIR / "trigger_log.csv", index=False)
        output["high_frequency_monitor_log"].to_csv(STAGE4_OUTPUT_DIR / "high_frequency_monitor_log.csv", index=False)
        return output

    def _write_optimization_failure(self, date, exc: Exception) -> None:
        STAGE3_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        STAGE4_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        failure = pd.DataFrame([{
            "date": pd.Timestamp(date),
            "stage": "stage2_step5",
            "message": str(exc),
        }], columns=OPTIMIZATION_FAILURE_COLUMNS)
        failure.to_csv(STAGE3_OUTPUT_DIR / "optimization_failures.csv", index=False)

        pd.DataFrame(columns=["date", "portfolio_nav"]).to_csv(STAGE3_OUTPUT_DIR / "nav.csv", index=False)
        pd.DataFrame(columns=["date", "portfolio_value"]).to_csv(STAGE3_OUTPUT_DIR / "weights_history.csv", index=False)
        pd.DataFrame(columns=["date", "turnover", "cost"]).to_csv(STAGE3_OUTPUT_DIR / "turnover.csv", index=False)
        pd.DataFrame(columns=["date", "turnover", "cost"]).to_csv(STAGE3_OUTPUT_DIR / "transaction_log.csv", index=False)
        pd.DataFrame(columns=["metric", "value"]).to_csv(STAGE3_OUTPUT_DIR / "metrics.csv", index=False)
        pd.DataFrame(columns=["date", "ts_code", "weight_begin", "fund_return", "gross_contribution", "period_start", "period_end", "is_rebalance_day"]).to_csv(STAGE3_OUTPUT_DIR / "attribution_daily_fund.csv", index=False)
        pd.DataFrame(columns=["period_start", "period_end", "ts_code", "gross_contribution", "avg_weight", "n_days"]).to_csv(STAGE3_OUTPUT_DIR / "attribution_period_fund.csv", index=False)
        pd.DataFrame(columns=["category", "gross_contribution", "avg_weight", "n_funds", "n_days"]).to_csv(STAGE3_OUTPUT_DIR / "attribution_category.csv", index=False)
        pd.DataFrame(columns=["ts_code", "fund_name", "avg_weight", "fund_return_compounded", "gross_contribution", "n_days"]).to_csv(STAGE3_OUTPUT_DIR / "attribution_weight_return.csv", index=False)
        pd.DataFrame(columns=["period_start", "period_end", "ts_code", "fund_name", "action", "weight_prev", "weight_new", "weight_change", "gross_contribution"]).to_csv(STAGE3_OUTPUT_DIR / "attribution_rebalance.csv", index=False)
        pd.DataFrame(columns=["period_start", "period_end", "factor", "exposure", "factor_return", "contribution"]).to_csv(STAGE3_OUTPUT_DIR / "attribution_style.csv", index=False)
        pd.DataFrame(columns=["period_start", "period_end", "industry", "exposure", "industry_return", "contribution"]).to_csv(STAGE3_OUTPUT_DIR / "attribution_industry.csv", index=False)
        pd.DataFrame(columns=["check", "left_value", "right_value", "difference", "status"]).to_csv(STAGE3_OUTPUT_DIR / "attribution_checks.csv", index=False)
        pd.DataFrame(columns=ALERT_COLUMNS).to_csv(STAGE3_OUTPUT_DIR / "alerts_log.csv", index=False)
        pd.DataFrame(columns=TRIGGER_COLUMNS).to_csv(STAGE3_OUTPUT_DIR / "trigger_log.csv", index=False)
        pd.DataFrame(columns=ALERT_COLUMNS).to_csv(STAGE3_OUTPUT_DIR / "high_frequency_monitor_log.csv", index=False)
        pd.DataFrame(columns=ALERT_COLUMNS).to_csv(STAGE4_OUTPUT_DIR / "alerts_log.csv", index=False)
        pd.DataFrame(columns=TRIGGER_COLUMNS).to_csv(STAGE4_OUTPUT_DIR / "trigger_log.csv", index=False)
        pd.DataFrame(columns=ALERT_COLUMNS).to_csv(STAGE4_OUTPUT_DIR / "high_frequency_monitor_log.csv", index=False)


def run_full_simulation(start_date="2021-01-01", end_date="2025-12-31", transaction_cost=0.003, enable_stage4_rules=True):
    simulator = StrategySimulator(
        SimulationConfig(
            start_date=start_date,
            end_date=end_date,
            transaction_cost=transaction_cost,
            enable_stage4_rules=enable_stage4_rules,
            mode="full",
        )
    )
    return simulator.run()


def _fund_info_from_step4_results(step4_results_by_date: dict[pd.Timestamp, dict]) -> pd.DataFrame:
    frames = []
    for payload in step4_results_by_date.values():
        fund_info = payload.get("fund_info") if isinstance(payload, dict) else None
        if isinstance(fund_info, pd.DataFrame) and not fund_info.empty:
            frames.append(fund_info)
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True).drop_duplicates("ts_code", keep="first")

