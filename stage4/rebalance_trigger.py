from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .config_loader import load_stage4_config
from .interfaces import Alert, RebalanceSignal


@dataclass
class RebalanceTriggerConfig:
    scheduled_frequency: str = "quarterly"
    alert_escalation_days: int = 3


class RebalanceTrigger:
    def __init__(self, config: RebalanceTriggerConfig | None = None):
        if config is not None:
            self.config = config
        else:
            cfg = load_stage4_config()
            self.config = RebalanceTriggerConfig(
                scheduled_frequency=cfg.get("triggers", {}).get("scheduled_frequency", "quarterly"),
                alert_escalation_days=int(cfg.get("monitoring", {}).get("alert_escalation_days", 3)),
            )
        self._yellow_streaks: dict[str, int] = {}

    def evaluate(self, date: pd.Timestamp, alerts: list[Alert], rebalance_dates: list[pd.Timestamp]) -> RebalanceSignal | None:
        red_alerts = [alert for alert in alerts if alert.severity == "red"]
        yellow_alerts = [alert for alert in alerts if alert.severity == "yellow"]

        if red_alerts:
            self._yellow_streaks.clear()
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
            self._yellow_streaks.clear()
            return RebalanceSignal(
                trigger_type="scheduled",
                trigger_date=date,
                severity="low",
                action="full_optimize",
                reason="定期调仓日",
            )

        if yellow_alerts:
            max_streak = self._update_yellow_streaks(yellow_alerts)
            if max_streak >= self.config.alert_escalation_days:
                excluded = [alert.entity_id for alert in yellow_alerts if alert.scope == "fund"]
                return RebalanceSignal(
                    trigger_type="constraint_breach",
                    trigger_date=date,
                    severity="critical",
                    action="emergency_rebuild",
                    excluded_funds=excluded,
                    reason=f"黄灯连续 {max_streak} 次未处理，升级为应急再平衡",
                )
            return RebalanceSignal(
                trigger_type="style_drift",
                trigger_date=date,
                severity="high",
                action="record_only",
                reason="黄灯告警记录待跟进",
            )

        self._yellow_streaks.clear()
        return None

    def _update_yellow_streaks(self, yellow_alerts: list[Alert]) -> int:
        keys = {f"{alert.scope}:{alert.entity_id}:{alert.alert_type}" for alert in yellow_alerts}
        self._yellow_streaks = {
            key: count for key, count in self._yellow_streaks.items() if key in keys
        }
        for key in keys:
            self._yellow_streaks[key] = self._yellow_streaks.get(key, 0) + 1
        return max(self._yellow_streaks.values(), default=0)
