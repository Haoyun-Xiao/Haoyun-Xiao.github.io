from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import pandas as pd


WidgetType = Literal["selectbox", "multiselect", "slider", "number", "checkbox", "date", "scorecard_weights", "constraints_config", "penalties_config"]
ViewType = Literal["table", "series", "metrics", "bar", "line", "text", "empty"]


@dataclass(frozen=True)
class DashboardParameter:
    key: str
    label: str
    widget: WidgetType
    default: Any
    target: str
    min_value: Any | None = None
    max_value: Any | None = None
    step: Any | None = None
    options: list[Any] | None = None
    help: str = ""


@dataclass(frozen=True)
class ModuleMetadata:
    module_id: str
    display_name: str
    version: str
    provides_views: list[str]
    depends_on: list[str] = field(default_factory=list)
    output_contract: str = "dashboard ViewModel objects"


@dataclass
class ViewModel:
    view_id: str
    title: str
    view_type: ViewType
    data: Any = None
    source: str = ""
    note: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def empty(self) -> bool:
        if self.data is None:
            return True
        if isinstance(self.data, (pd.DataFrame, pd.Series)):
            return self.data.empty
        if isinstance(self.data, dict):
            return len(self.data) == 0
        return False


@dataclass
class DashboardRunRequest:
    params: dict[str, Any]
    project_root: Path
    run_mode: Literal["read_existing", "run_pipeline"] = "read_existing"


@dataclass
class DashboardRunResult:
    run_id: str
    status: Literal["success", "failed", "idle"]
    started_at: datetime
    finished_at: datetime | None = None
    params_snapshot: dict[str, Any] = field(default_factory=dict)
    raw_logs: str = ""
    artifacts: dict[str, Path] = field(default_factory=dict)
    views: dict[str, dict[str, ViewModel]] = field(default_factory=dict)
    error: str = ""
    project_root: Path | None = None
