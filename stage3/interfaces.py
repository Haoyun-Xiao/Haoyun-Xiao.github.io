from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

import pandas as pd


@dataclass
class BacktestInput:
    weights: pd.DataFrame
    returns: pd.DataFrame
    transaction_cost: float = 0.003
    cost_model: Literal["fixed"] = "fixed"
    rebalance_execution: Literal["T0_close", "T1_open"] = "T1_open"


@dataclass
class BacktestOutput:
    nav: pd.Series
    metrics: dict[str, float]
    weights_history: pd.DataFrame
    turnover_series: pd.DataFrame
    transaction_log: pd.DataFrame
    daily_fund_attribution: pd.DataFrame | None = None


@dataclass
class SimulationConfig:
    start_date: str
    end_date: str
    transaction_cost: float = 0.003
    enable_stage4_rules: bool = True
    mode: Literal["fast", "full"] = "full"
    max_turnover: float = 0.30


@dataclass
class PortfolioState:
    date: pd.Timestamp
    weights: pd.Series
    nav: float
    fund_navs: pd.Series
    last_rebalance_date: pd.Timestamp
    target_weights: pd.Series | None = None
    anchor_weights: pd.Series | None = None
    target_factor_exposure: pd.Series | None = None
    anchor_factor_exposure: pd.Series | None = None
    portfolio_value: float = 0.0
    cash: float = 0.0
    factor_exposure: pd.Series | None = None
    benchmark_factor_exposure: pd.Series | None = None
    industry_exposure: pd.Series | None = None
    benchmark_industry_exposure: pd.Series | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
