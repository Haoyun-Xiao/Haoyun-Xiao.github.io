from __future__ import annotations

import copy
import importlib
import sys
import traceback
from abc import ABC, abstractmethod
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from typing import Any

import yaml

from dashboard.schema import DashboardRunRequest


class ExecutionBackend(ABC):
    name = "abstract"

    @abstractmethod
    def run(self, request: DashboardRunRequest) -> str:
        raise NotImplementedError


class FilePatchExecutionBackend(ExecutionBackend):
    name = "FilePatchExecutionBackend"

    def __init__(self, project_root: Path):
        self.project_root = Path(project_root)
        self.stage1_config = self.project_root / "stage1" / "config.yaml"
        self.stage2_config = self.project_root / "stage2" / "config.yaml"
        self.stage4_config = self.project_root / "stage4" / "config.yaml"
        for path in [str(self.project_root)]:
            if path not in sys.path:
                sys.path.insert(0, path)

    def run(self, request: DashboardRunRequest) -> str:
        buffer = StringIO()
        params = request.params
        with redirect_stdout(buffer):
            stage1_cfg = self._load_yaml(self.stage1_config)
            stage2_cfg = self._load_yaml(self.stage2_config)
            stage4_cfg = self._load_yaml(self.stage4_config)
            patched_stage1 = self._deep_merge(stage1_cfg, params.get("stage1", {}))
            patched_stage2 = self._deep_merge(stage2_cfg, params.get("stage2", {}))
            patched_stage4 = self._deep_merge(stage4_cfg, params.get("stage4", {}))
            backup1 = self._backup(self.stage1_config)
            backup2 = self._backup(self.stage2_config)
            backup4 = self._backup(self.stage4_config)
            try:
                self._write_yaml(self.stage1_config, patched_stage1)
                self._write_yaml(self.stage2_config, patched_stage2)
                self._write_yaml(self.stage4_config, patched_stage4)
                step2, step3 = self._import_stage1_modules()
                step2.main(as_of_date=None)
                step3.main(as_of_date=None)
                step4, step5, step6, run_full_simulation = self._import_stage2_modules()
                simulation_engine = importlib.import_module("stage3.simulation_engine")
                # 重新将 stage1/scripts 置顶并清除 helpers 缓存，防止循环里 step2/step3 误引 stage2 的 helpers
                stage1_scripts = str(self.project_root / "stage1" / "scripts")
                if stage1_scripts in sys.path:
                    sys.path.remove(stage1_scripts)
                sys.path.insert(0, stage1_scripts)
                sys.modules.pop("helpers", None)
                for date in simulation_engine.generate_rebalance_dates(
                    params.get("stage3", {}).get("start_date", "2021-01-01"),
                    params.get("stage3", {}).get("end_date", "2025-12-31"),
                ):
                    step2.main(as_of_date=date)
                    step3.main(as_of_date=date)
                step4_result = step4.main(as_of_date=None, save_output=True)
                step5.main(w_prev=None, as_of_date=None, save_output=True, input_data=step4_result)
                step6.main()
                run_full_simulation(
                    start_date=params.get("stage3", {}).get("start_date", "2021-01-01"),
                    end_date=params.get("stage3", {}).get("end_date", "2025-12-31"),
                    transaction_cost=params.get("stage3", {}).get("transaction_cost", 0.003),
                    enable_stage4_rules=params.get("stage3", {}).get("enable_stage4_rules", True),
                )
            finally:
                self._restore(self.stage1_config, backup1)
                self._restore(self.stage2_config, backup2)
                self._restore(self.stage4_config, backup4)
        return buffer.getvalue()

    def _import_stage1_modules(self):
        stage1_scripts = str(self.project_root / "stage1" / "scripts")
        if stage1_scripts in sys.path:
            sys.path.remove(stage1_scripts)
        sys.path.insert(0, stage1_scripts)
        sys.modules.pop("helpers", None)
        step2 = importlib.import_module("stage1.scripts.step2_dimension_scores")
        step3 = importlib.import_module("stage1.scripts.step3_composite_ranking")
        return importlib.reload(step2), importlib.reload(step3)

    def _import_stage2_modules(self):
        stage2_scripts = str(self.project_root / "stage2" / "scripts")
        if stage2_scripts not in sys.path:
            sys.path.insert(0, stage2_scripts)
        else:
            sys.path.remove(stage2_scripts)
            sys.path.insert(0, stage2_scripts)
        sys.modules.pop("helpers", None)
        step4 = importlib.import_module("stage2.scripts.step4_optimization_inputs")
        step5 = importlib.import_module("stage2.scripts.step5_portfolio_optimization")
        step6 = importlib.import_module("stage2.scripts.step6_output_report")
        for name in [
            "stage3.interfaces",
            "stage3.backtest_engine",
            "stage3.attribution_engine",
            "stage3.simulation_engine",
        ]:
            module = sys.modules.get(name)
            if module is not None:
                importlib.reload(module)
        simulation_engine = importlib.import_module("stage3.simulation_engine")
        return importlib.reload(step4), importlib.reload(step5), importlib.reload(step6), importlib.reload(simulation_engine).run_full_simulation

    @staticmethod
    def _load_yaml(path: Path) -> dict[str, Any]:
        if not path.exists():
            return {}
        with path.open("r", encoding="utf-8") as file:
            return yaml.safe_load(file) or {}

    @staticmethod
    def _write_yaml(path: Path, data: dict[str, Any]) -> None:
        path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")

    @staticmethod
    def _deep_merge(base: dict, override: dict) -> dict:
        result = copy.deepcopy(base)
        for key, value in override.items():
            if isinstance(value, dict) and isinstance(result.get(key), dict):
                result[key] = FilePatchExecutionBackend._deep_merge(result[key], value)
            else:
                result[key] = value
        return result

    @staticmethod
    def _backup(path: Path) -> Path:
        backup = path.with_suffix(path.suffix + ".dashboard.bak")
        backup.write_bytes(path.read_bytes())
        return backup

    @staticmethod
    def _restore(path: Path, backup: Path) -> None:
        if backup.exists():
            path.write_bytes(backup.read_bytes())
            backup.unlink(missing_ok=True)
