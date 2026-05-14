from __future__ import annotations

from pathlib import Path

from dashboard.adapters.attribution import AttributionAdapter
from dashboard.adapters.base import ModuleAdapter
from dashboard.adapters.fund_analysis import FundAnalysisAdapter
from dashboard.adapters.stage1 import Stage1Adapter
from dashboard.adapters.stage2 import Stage2Adapter
from dashboard.adapters.stage3 import Stage3Adapter
from dashboard.adapters.stage4 import Stage4Adapter


class AdapterRegistry:
    def __init__(self, adapters: list[ModuleAdapter]):
        self._adapters = {adapter.metadata.module_id: adapter for adapter in adapters}

    def all(self) -> list[ModuleAdapter]:
        return list(self._adapters.values())

    def get(self, module_id: str) -> ModuleAdapter:
        return self._adapters[module_id]

    def metadata_table(self):
        return [
            {
                "module_id": adapter.metadata.module_id,
                "display_name": adapter.metadata.display_name,
                "version": adapter.metadata.version,
                "views": ", ".join(adapter.metadata.provides_views),
                "depends_on": ", ".join(adapter.metadata.depends_on),
            }
            for adapter in self.all()
        ]


def build_default_registry(project_root: Path) -> AdapterRegistry:
    return AdapterRegistry(
        [
            Stage1Adapter(project_root),
            Stage2Adapter(project_root),
            Stage3Adapter(project_root),
            AttributionAdapter(project_root),
            Stage4Adapter(project_root),
            FundAnalysisAdapter(project_root),
        ]
    )
