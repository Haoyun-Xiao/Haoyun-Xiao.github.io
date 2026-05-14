from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

import pandas as pd


@dataclass
class Alert:
    alert_type: str
    date: pd.Timestamp
    entity_id: str
    severity: Literal["green", "yellow", "red"]
    metric_value: float
    threshold: float
    message: str
    scope: Literal["portfolio", "fund"] = "portfolio"
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_record(self) -> dict[str, Any]:
        return {
            "alert_type": self.alert_type,
            "date": self.date,
            "entity_id": self.entity_id,
            "severity": self.severity,
            "metric_value": self.metric_value,
            "threshold": self.threshold,
            "message": self.message,
            "scope": self.scope,
            **self.metadata,
        }

    @property
    def category(self) -> str:
        return self.alert_type

    @property
    def level(self) -> str:
        return self.severity


@dataclass
class MonitorSnapshot:
    date: pd.Timestamp
    portfolio_exposure: pd.Series
    benchmark_exposure: pd.Series
    industry_exposure: pd.Series
    benchmark_industry_exposure: pd.Series
    alerts: list[Alert] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


class PostTradeRule(Protocol):
    def evaluate(self, portfolio_state, **kwargs) -> list[Alert]: ...


@dataclass
class RebalanceSignal:
    trigger_type: Literal["scheduled", "manager_change", "style_drift", "data_break", "constraint_breach"]
    trigger_date: pd.Timestamp
    severity: Literal["low", "high", "critical"]
    action: Literal["record_only", "full_optimize", "emergency_rebuild"]
    excluded_funds: list[str] = field(default_factory=list)
    reason: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_record(self) -> dict[str, Any]:
        return {
            "trigger_type": self.trigger_type,
            "trigger_date": self.trigger_date,
            "severity": self.severity,
            "action": self.action,
            "excluded_funds": ",".join(self.excluded_funds),
            "reason": self.reason,
            **self.metadata,
        }

    @property
    def category(self) -> str:
        return self.trigger_type

    @property
    def level(self) -> str:
        return self.severity
