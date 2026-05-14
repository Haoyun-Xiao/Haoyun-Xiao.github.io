from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .industry_regression import IndustryRegressionMonitor, IndustryRegressionConfig
from .interfaces import Alert
from .rolling_regression import RollingRegressionMonitor, RollingRegressionConfig
from .config_loader import load_stage4_config


@dataclass
class HighFrequencyMonitorConfig:
    daily_weight_drift_threshold: float = 0.05
    weekly_lookback_days: int = 252
    weekly_factor_drift_threshold: float = 0.5


class HighFrequencyMonitor:
    def __init__(self, config: HighFrequencyMonitorConfig | None = None):
        if config is not None:
            self.config = config
        else:
            cfg = load_stage4_config().get('monitoring', {})
            self.config = HighFrequencyMonitorConfig(
                daily_weight_drift_threshold=cfg.get('daily_weight_drift_threshold', 0.05),
                weekly_lookback_days=cfg.get('weekly_lookback_days', 252),
                weekly_factor_drift_threshold=cfg.get('weekly_factor_drift_threshold', 0.5),
            )
        self.weekly_regression = RollingRegressionMonitor(
            RollingRegressionConfig(
                lookback_days=self.config.weekly_lookback_days,
                min_periods=60,
                drift_threshold_sigma=self.config.weekly_factor_drift_threshold,
            )
        )
        self.weekly_industry_regression = IndustryRegressionMonitor(
            IndustryRegressionConfig(
                lookback_days=self.config.weekly_lookback_days,
                min_periods=60,
                drift_threshold_pct=0.10,
            )
        )

    def daily_monitor(self, portfolio_state) -> list[Alert]:
        alerts: list[Alert] = []
        weights = portfolio_state.weights.fillna(0.0)
        anchor = portfolio_state.anchor_weights if portfolio_state.anchor_weights is not None else weights
        drift = float((weights - anchor.reindex(weights.index).fillna(0.0)).abs().sum())
        if drift > self.config.daily_weight_drift_threshold:
            alerts.append(
                Alert(
                    alert_type="daily_weight_drift",
                    date=portfolio_state.date,
                    entity_id="portfolio",
                    severity="yellow",
                    metric_value=drift,
                    threshold=self.config.daily_weight_drift_threshold,
                    message=f"日频权重漂移超阈值: {drift:.4f}",
                    scope="portfolio",
                )
            )
        return alerts

    def weekly_monitor(self, portfolio_state, portfolio_returns: pd.Series | None = None, factor_returns: pd.DataFrame | None = None) -> list[Alert]:
        return self.weekly_regression.evaluate(portfolio_state, portfolio_returns=portfolio_returns, factor_returns=factor_returns)

    def weekly_industry_monitor(self, portfolio_state, portfolio_returns: pd.Series | None = None, industry_returns: pd.DataFrame | None = None) -> list[Alert]:
        return self.weekly_industry_regression.evaluate(portfolio_state, portfolio_returns=portfolio_returns, industry_returns=industry_returns)
