from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import yaml

from .interfaces import Alert
from .config_loader import load_stage4_config


@dataclass
class ConstraintCheckerConfig:
    max_weight: float = 0.20
    max_turnover: float = 0.30
    factor_deviation_sigma: float = 0.30
    industry_deviation_pct: float = 0.03


class ConstraintChecker:
    def __init__(self, config: ConstraintCheckerConfig | None = None):
        if config is not None:
            self.config = config
        else:
            cfg = load_stage4_config().get('monitoring', {})
            stage2_constraints = _load_stage2_constraints()
            max_weight_cfg = stage2_constraints.get("max_weight", {})
            turnover_cfg = stage2_constraints.get("turnover", {})
            self.config = ConstraintCheckerConfig(
                max_weight=float(cfg.get('max_weight', max_weight_cfg.get('max_weight', 0.20))),
                max_turnover=float(cfg.get('max_turnover', turnover_cfg.get('max_turnover', 0.30))),
                factor_deviation_sigma=cfg.get('factor_deviation_sigma', 0.30),
                industry_deviation_pct=cfg.get('industry_deviation_pct', 0.03),
            )

    def evaluate(self, portfolio_state) -> list[Alert]:
        alerts: list[Alert] = []
        weights = portfolio_state.weights.fillna(0.0)
        if not weights.empty:
            max_weight = float(weights.max())
            if max_weight > self.config.max_weight:
                alerts.append(
                    Alert(
                        alert_type="max_weight_breach",
                        date=portfolio_state.date,
                        entity_id=str(weights.idxmax()),
                        severity="red",
                        metric_value=max_weight,
                        threshold=self.config.max_weight,
                        message=f"单基权重超限: {max_weight:.4f} > {self.config.max_weight:.4f}",
                        scope="fund",
                    )
                )

        if portfolio_state.target_weights is not None:
            drift_turnover = float(
                (weights.reindex(portfolio_state.target_weights.index).fillna(0.0) - portfolio_state.target_weights.fillna(0.0)).abs().sum() / 2.0
            )
            if drift_turnover > self.config.max_turnover:
                alerts.append(
                    Alert(
                        alert_type="turnover_drift_breach",
                        date=portfolio_state.date,
                        entity_id="portfolio",
                        severity="yellow",
                        metric_value=drift_turnover,
                        threshold=self.config.max_turnover,
                        message=f"换手率漂移突破: {drift_turnover:.4f} > {self.config.max_turnover:.4f}",
                        scope="portfolio",
                    )
                )

        if portfolio_state.factor_exposure is not None and portfolio_state.benchmark_factor_exposure is not None:
            current = portfolio_state.factor_exposure.fillna(0.0)
            benchmark = portfolio_state.benchmark_factor_exposure.fillna(0.0)
            all_factors = current.index.union(benchmark.index)
            current = current.reindex(all_factors).fillna(0.0)
            benchmark = benchmark.reindex(all_factors).fillna(0.0)
            factor_gap = float((current - benchmark).abs().max()) if len(all_factors) else 0.0
            if factor_gap > self.config.factor_deviation_sigma:
                alerts.append(
                    Alert(
                        alert_type="factor_deviation_breach",
                        date=portfolio_state.date,
                        entity_id="portfolio",
                        severity="red" if factor_gap > self.config.factor_deviation_sigma * 2 else "yellow",
                        metric_value=factor_gap,
                        threshold=self.config.factor_deviation_sigma,
                        message=f"因子偏离突破: {factor_gap:.4f}",
                        scope="portfolio",
                    )
                )

        if portfolio_state.industry_exposure is not None and portfolio_state.benchmark_industry_exposure is not None:
            current = portfolio_state.industry_exposure.fillna(0.0)
            benchmark = portfolio_state.benchmark_industry_exposure.fillna(0.0)
            all_industries = current.index.union(benchmark.index)
            current = current.reindex(all_industries).fillna(0.0)
            benchmark = benchmark.reindex(all_industries).fillna(0.0)
            industry_gap = float((current - benchmark).abs().max()) if len(all_industries) else 0.0
            if industry_gap > self.config.industry_deviation_pct:
                alerts.append(
                    Alert(
                        alert_type="industry_deviation_breach",
                        date=portfolio_state.date,
                        entity_id="portfolio",
                        severity="red" if industry_gap > self.config.industry_deviation_pct * 2 else "yellow",
                        metric_value=industry_gap,
                        threshold=self.config.industry_deviation_pct,
                        message=f"行业偏离突破: {industry_gap:.4f}",
                        scope="portfolio",
                    )
                )
        return alerts


def _load_stage2_constraints() -> dict:
    config_path = Path(__file__).resolve().parents[1] / "stage2" / "config.yaml"
    if not config_path.exists():
        return {}
    with config_path.open("r", encoding="utf-8") as file:
        config = yaml.safe_load(file) or {}
    constraints = config.get("constraints", {})
    return constraints if isinstance(constraints, dict) else {}
