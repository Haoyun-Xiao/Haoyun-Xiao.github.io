from __future__ import annotations

from pathlib import Path

from dashboard.adapters.base import ModuleAdapter
from dashboard.adapters.io import read_csv
from dashboard.schema import ModuleMetadata, ViewModel


class Stage4Adapter(ModuleAdapter):
    metadata = ModuleMetadata(
        module_id="stage4",
        display_name="Stage 4 投后监控",
        version="1.1",
        provides_views=["alerts", "triggers", "high_frequency"],
        depends_on=["stage3"],
    )

    @property
    def output_dir(self) -> Path:
        return self.project_root / "stage4" / "outputs"

    def load_views(self, run_result=None) -> dict[str, ViewModel]:
        output_dir = self.stage_output_dir("stage4", run_result)
        stage3_dir = self.stage_output_dir("stage3", run_result)
        alerts = read_csv(output_dir / "alerts_log.csv")
        triggers = read_csv(output_dir / "trigger_log.csv")
        high_frequency = read_csv(output_dir / "high_frequency_monitor_log.csv")
        if alerts.empty:
            alerts = read_csv(stage3_dir / "alerts_log.csv")
        if triggers.empty:
            triggers = read_csv(stage3_dir / "trigger_log.csv")
        if high_frequency.empty:
            high_frequency = read_csv(stage3_dir / "high_frequency_monitor_log.csv")
        return {
            "alerts": ViewModel("alerts", "告警日志", "table", alerts, "stage4/outputs/alerts_log.csv"),
            "triggers": ViewModel("triggers", "再平衡触发信号", "table", triggers, "stage4/outputs/trigger_log.csv"),
            "high_frequency": ViewModel("high_frequency", "高频监控日志", "table", high_frequency, "stage4/outputs/high_frequency_monitor_log.csv"),
        }
