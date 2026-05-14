from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .interfaces import Alert


@dataclass
class IndustryRegressionConfig:
    lookback_days: int = 252
    min_periods: int = 60
    drift_threshold_pct: float = 0.10


class IndustryRegressionMonitor:
    def __init__(self, config: IndustryRegressionConfig | None = None):
        self.config = config or IndustryRegressionConfig()

    def estimate_industry_exposures(self, portfolio_returns: pd.Series, industry_returns: pd.DataFrame) -> pd.Series:
        aligned = pd.concat([portfolio_returns.rename("portfolio"), industry_returns], axis=1).dropna()
        if len(aligned) < self.config.min_periods:
            return pd.Series(dtype=float)
        y = aligned["portfolio"].astype(float).values
        x = aligned.drop(columns=["portfolio"]).astype(float).values
        x = np.column_stack([np.ones(len(x)), x])
        beta, *_ = np.linalg.lstsq(x, y, rcond=None)
        return pd.Series(beta[1:], index=aligned.drop(columns=["portfolio"]).columns)

    def evaluate(self, portfolio_state, portfolio_returns: pd.Series | None = None, industry_returns: pd.DataFrame | None = None) -> list[Alert]:
        alerts: list[Alert] = []
        if portfolio_returns is None or industry_returns is None:
            return alerts
        exposure = self.estimate_industry_exposures(portfolio_returns.tail(self.config.lookback_days), industry_returns.tail(self.config.lookback_days))
        if exposure.empty:
            return alerts

        anchor = None
        benchmark_returns = None
        if portfolio_state.metadata:
            benchmark_returns = portfolio_state.metadata.get("benchmark_industry_returns")

        if isinstance(benchmark_returns, pd.Series) and not benchmark_returns.empty:
            benchmark_anchor = self.estimate_industry_exposures(
                benchmark_returns.tail(self.config.lookback_days),
                industry_returns.tail(self.config.lookback_days),
            )
            if not benchmark_anchor.empty:
                anchor = benchmark_anchor.reindex(exposure.index).fillna(0.0)

        if anchor is None:
            return alerts

        drift = float((exposure - anchor).abs().sum())
        if drift > self.config.drift_threshold_pct:
            alerts.append(
                Alert(
                    alert_type="weekly_industry_drift",
                    date=portfolio_state.date,
                    entity_id="portfolio",
                    severity="yellow" if drift <= self.config.drift_threshold_pct * 2 else "red",
                    metric_value=drift,
                    threshold=self.config.drift_threshold_pct,
                    message=f"周频行业回归漂移超阈值: {drift:.4f}",
                    scope="portfolio",
                )
            )
        return alerts

