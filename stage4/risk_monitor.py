from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .interfaces import Alert, MonitorSnapshot
from .config_loader import load_stage4_config


@dataclass
class RiskMonitorConfig:
    factor_deviation_sigma: float = 0.3
    industry_deviation_pct: float = 0.02


class RiskMonitor:
    def __init__(self, config: RiskMonitorConfig | None = None):
        if config is not None:
            self.config = config
        else:
            cfg = load_stage4_config().get('monitoring', {})
            self.config = RiskMonitorConfig(
                factor_deviation_sigma=cfg.get('factor_deviation_sigma', 0.3),
                industry_deviation_pct=cfg.get('industry_deviation_pct', 0.03),
            )

    def evaluate(self, portfolio_state) -> list[Alert]:
        alerts: list[Alert] = []
        weights = portfolio_state.weights.fillna(0.0)
        if weights.empty:
            return alerts

        anchor = portfolio_state.anchor_weights if portfolio_state.anchor_weights is not None else weights
        diff = float((weights - anchor.reindex(weights.index).fillna(0.0)).abs().sum())
        severity = "yellow" if diff > self.config.factor_deviation_sigma else "green"
        if severity != "green":
            alerts.append(
                Alert(
                    alert_type="style_drift",
                    date=portfolio_state.date,
                    entity_id="portfolio",
                    severity=severity, 
                    metric_value=float(diff),
                    threshold=float(self.config.factor_deviation_sigma),
                    message=f"组合权重漂移: {diff:.4f}",
                    scope="portfolio",
                )
            )

        if portfolio_state.industry_exposure is not None and portfolio_state.benchmark_industry_exposure is not None:
            current = portfolio_state.industry_exposure.fillna(0.0)
            benchmark = portfolio_state.benchmark_industry_exposure.fillna(0.0)
            all_industries = current.index.union(benchmark.index)
            current = current.reindex(all_industries).fillna(0.0)
            benchmark = benchmark.reindex(all_industries).fillna(0.0)
            industry_diff = float((current - benchmark).abs().max()) if len(all_industries) else 0.0
            if industry_diff > self.config.industry_deviation_pct:
                alerts.append(
                    Alert(
                        alert_type="industry_deviation",
                        date=portfolio_state.date,
                        entity_id="portfolio",
                        severity="yellow",
                        metric_value=industry_diff,
                        threshold=self.config.industry_deviation_pct,
                        message=f"行业偏离超阈值: {industry_diff:.4f}",
                        scope="portfolio",
                    )
                )
        return alerts

    def build_snapshot(self, portfolio_state, benchmark_exposure: pd.Series | None = None) -> MonitorSnapshot:
        benchmark_exposure = benchmark_exposure if benchmark_exposure is not None else pd.Series(dtype=float)
        return MonitorSnapshot(
            date=portfolio_state.date,
            portfolio_exposure=portfolio_state.weights.copy(),
            benchmark_exposure=benchmark_exposure,
            industry_exposure=pd.Series(dtype=float),
            benchmark_industry_exposure=pd.Series(dtype=float),
            alerts=self.evaluate(portfolio_state),
        )

