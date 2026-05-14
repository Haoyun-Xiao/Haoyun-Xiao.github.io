from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .interfaces import Alert


@dataclass
class RollingRegressionConfig:
    lookback_days: int = 252
    min_periods: int = 60
    drift_threshold_sigma: float = 0.5


class RollingRegressionMonitor:
    def __init__(self, config: RollingRegressionConfig | None = None):
        self.config = config or RollingRegressionConfig()

    def estimate_exposures(self, portfolio_returns: pd.Series, factor_returns: pd.DataFrame) -> pd.Series:
        aligned = pd.concat([portfolio_returns.rename("portfolio"), factor_returns], axis=1).dropna()
        if len(aligned) < self.config.min_periods:
            return pd.Series(dtype=float)
        y = aligned["portfolio"].astype(float).values
        x = aligned.drop(columns=["portfolio"]).astype(float).values
        x = np.column_stack([np.ones(len(x)), x])
        beta, *_ = np.linalg.lstsq(x, y, rcond=None)
        return pd.Series(beta[1:], index=aligned.drop(columns=["portfolio"]).columns)

    def evaluate(self, portfolio_state, portfolio_returns: pd.Series | None = None, factor_returns: pd.DataFrame | None = None) -> list[Alert]:
        alerts: list[Alert] = []
        if portfolio_returns is None or factor_returns is None:
            return alerts
        exposure = self.estimate_exposures(portfolio_returns.tail(self.config.lookback_days), factor_returns.tail(self.config.lookback_days))
        if exposure.empty:
            return alerts

        anchor = None
        if portfolio_state.anchor_factor_exposure is not None:
            anchor = portfolio_state.anchor_factor_exposure.reindex(exposure.index).fillna(0.0)
        elif portfolio_state.target_factor_exposure is not None:
            anchor = portfolio_state.target_factor_exposure.reindex(exposure.index).fillna(0.0)
        elif portfolio_state.benchmark_factor_exposure is not None:
            anchor = portfolio_state.benchmark_factor_exposure.reindex(exposure.index).fillna(0.0)

        if anchor is None:
            return alerts

        drift = float((exposure - anchor).abs().sum())
        if drift > self.config.drift_threshold_sigma:
            alerts.append(
                Alert(
                    alert_type="rolling_style_drift",
                    date=portfolio_state.date,
                    entity_id="portfolio",
                    severity="yellow" if drift <= self.config.drift_threshold_sigma * 2 else "red",
                    metric_value=drift,
                    threshold=self.config.drift_threshold_sigma,
                    message=f"滚动回归风格漂移超阈值: {drift:.4f}",
                    scope="portfolio",
                )
            )
        return alerts
