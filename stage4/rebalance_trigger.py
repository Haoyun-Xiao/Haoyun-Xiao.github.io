from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .interfaces import Alert, RebalanceSignal


@dataclass
class RebalanceTriggerConfig:
    scheduled_frequency: str = "quarterly"


class RebalanceTrigger:
    def __init__(self, config: RebalanceTriggerConfig | None = None):
        self.config = config or RebalanceTriggerConfig()

    def evaluate(self, date: pd.Timestamp, alerts: list[Alert], rebalance_dates: list[pd.Timestamp]) -> RebalanceSignal | None:
        red_alerts = [alert for alert in alerts if alert.severity == "red"]
        yellow_alerts = [alert for alert in alerts if alert.severity == "yellow"]

        if red_alerts:
            excluded = [alert.entity_id for alert in red_alerts if alert.scope == "fund"]
            return RebalanceSignal(
                trigger_type="constraint_breach",
                trigger_date=date,
                severity="critical",
                action="emergency_rebuild",
                excluded_funds=excluded,
                reason="红灯告警触发应急再平衡",
            )

        if date in rebalance_dates:
            return RebalanceSignal(
                trigger_type="scheduled",
                trigger_date=date,
                severity="low",
                action="full_optimize",
                reason="定期调仓日",
            )

        if yellow_alerts:
            return RebalanceSignal(
                trigger_type="style_drift",
                trigger_date=date,
                severity="high",
                action="record_only",
                reason="黄灯告警记录待跟进",
            )
        return None
