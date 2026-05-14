from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from dashboard.schema import DashboardParameter, DashboardRunRequest, DashboardRunResult, ModuleMetadata, ViewModel


class ModuleAdapter(ABC):
    metadata: ModuleMetadata

    def __init__(self, project_root: Path):
        self.project_root = Path(project_root)

    def stage_output_dir(self, stage: str, run_result: DashboardRunResult | None = None) -> Path:
        if run_result is not None and run_result.artifacts.get(stage):
            return Path(run_result.artifacts[stage])
        return self.project_root / stage / "outputs"

    def get_parameter_schema(self) -> list[DashboardParameter]:
        return []

    def validate_request(self, request: DashboardRunRequest) -> list[str]:
        return []

    def run(self, request: DashboardRunRequest) -> None:
        return None

    @abstractmethod
    def load_views(self, run_result: DashboardRunResult | None = None) -> dict[str, ViewModel]:
        raise NotImplementedError

    def list_supported_views(self) -> list[str]:
        return self.metadata.provides_views
