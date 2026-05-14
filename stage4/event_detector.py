from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .interfaces import Alert
from .config_loader import load_stage4_config


@dataclass
class EventDetectorConfig:
    max_consecutive_nav_gap_days: int = 5


class EventDetector:
    def __init__(self, config: EventDetectorConfig | None = None):
        if config is not None:
            self.config = config
        else:
            cfg = load_stage4_config().get('monitoring', {})
            self.config = EventDetectorConfig(
                max_consecutive_nav_gap_days=cfg.get('max_consecutive_nav_gap_days', 5)
            )

    def evaluate(self, portfolio_state) -> list[Alert]:
        alerts: list[Alert] = []
        if portfolio_state.fund_navs is None or len(portfolio_state.fund_navs) == 0:
            alerts.append(
                Alert(
                    alert_type="data_break",
                    date=portfolio_state.date,
                    entity_id="portfolio",
                    severity="yellow",
                    metric_value=1.0,
                    threshold=0.0,
                    message="当前状态无基金净值数据可用。",
                    scope="portfolio",
                )
            )

        if portfolio_state.fund_navs is not None and len(portfolio_state.fund_navs) > 0:
            missing_count = int(portfolio_state.fund_navs.isna().sum())
            if missing_count > 0:
                alerts.append(
                    Alert(
                        alert_type="nav_missing",
                        date=portfolio_state.date,
                        entity_id="portfolio",
                        severity="yellow",
                        metric_value=float(missing_count),
                        threshold=0.0,
                        message=f"发现 {missing_count} 只基金净值缺失。",
                        scope="portfolio",
                    )
                )

        last_valid_nav_dates = portfolio_state.metadata.get("last_valid_nav_dates", {})
        for fund_code, last_valid_date in last_valid_nav_dates.items():
            if last_valid_date is None:
                continue
            gap_days = (portfolio_state.date - pd.Timestamp(last_valid_date)).days
            if gap_days > self.config.max_consecutive_nav_gap_days:
                alerts.append(
                    Alert(
                        alert_type="nav_stale",
                        date=portfolio_state.date,
                        entity_id=str(fund_code),
                        severity="yellow",
                        metric_value=float(gap_days),
                        threshold=float(self.config.max_consecutive_nav_gap_days),
                        message=f"基金净值断更 {gap_days} 天。",
                        scope="fund",
                    )
                )
        return alerts
