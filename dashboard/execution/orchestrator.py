from __future__ import annotations

import json
import traceback
import uuid
from datetime import datetime
from pathlib import Path

import pandas as pd

from dashboard.adapters import AdapterRegistry
from dashboard.execution.artifacts import ArtifactStore
from dashboard.execution.backend import ExecutionBackend, FilePatchExecutionBackend
from dashboard.schema import DashboardRunRequest, DashboardRunResult


class DashboardOrchestrator:
    def __init__(self, project_root: Path, registry: AdapterRegistry, backend: ExecutionBackend | None = None):
        self.project_root = Path(project_root)
        self.registry = registry
        self.backend = backend or FilePatchExecutionBackend(self.project_root)
        self.run_dir = self.project_root / "dashboard" / "runs"
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.artifact_store = ArtifactStore(self.project_root)

    def load_existing(self, params: dict | None = None) -> DashboardRunResult:
        latest = self.artifact_store.load_latest()
        if latest is not None:
            latest.views = self._load_all_views(latest)
            return latest

        started_at = datetime.now()
        status, raw_logs = self._existing_output_status()
        result = DashboardRunResult(
            run_id="existing",
            status=status,
            started_at=started_at,
            finished_at=started_at,
            params_snapshot=params or {},
            raw_logs=raw_logs,
            project_root=self.project_root,
        )
        result.views = self._load_all_views(result)
        return result

    def list_runs(self) -> list[dict]:
        return self.artifact_store.list_runs()

    def load_run(self, run_id: str) -> DashboardRunResult | None:
        result = self.artifact_store.load_run(run_id)
        if result is None:
            return None
        result.views = self._load_all_views(result)
        return result

    def run_pipeline(self, params: dict) -> DashboardRunResult:
        run_id = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:8]
        started_at = datetime.now()
        since_ts = started_at.timestamp() - 1.0
        result = DashboardRunResult(run_id=run_id, status="idle", started_at=started_at, params_snapshot=params, project_root=self.project_root)
        try:
            request = DashboardRunRequest(params=params, project_root=self.project_root, run_mode="run_pipeline")
            result.raw_logs = self.backend.run(request)
            result.status = "success"
        except Exception as exc:
            result.status = "failed"
            result.error = str(exc)
            result.raw_logs = result.raw_logs or traceback.format_exc()
        finally:
            result.finished_at = datetime.now()
            self.artifact_store.capture(result, since_ts)
            result.views = self._load_all_views(result)
            self._save_snapshot(result)
        return result

    def _load_all_views(self, result: DashboardRunResult) -> dict:
        return {adapter.metadata.module_id: adapter.load_views(result) for adapter in self.registry.all()}

    def _save_snapshot(self, result: DashboardRunResult) -> None:
        path = self.run_dir / f"{result.run_id}.json"
        payload = {
            "run_id": result.run_id,
            "status": result.status,
            "started_at": result.started_at.isoformat(),
            "finished_at": result.finished_at.isoformat() if result.finished_at else None,
            "params_snapshot": result.params_snapshot,
            "error": result.error,
            "artifacts": {key: str(path) for key, path in result.artifacts.items()},
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def _existing_output_status(self) -> tuple[str, str]:
        stage3_outputs = self.project_root / "stage3" / "outputs"
        failure_path = stage3_outputs / "optimization_failures.csv"
        if failure_path.exists() and failure_path.stat().st_size > 0:
            try:
                failures = pd.read_csv(failure_path)
                if not failures.empty:
                    return "failed", "Existing output artifacts contain optimization failures."
            except pd.errors.EmptyDataError:
                pass

        required = [
            stage3_outputs / "nav.csv",
            stage3_outputs / "weights_history.csv",
            stage3_outputs / "metrics.csv",
        ]
        if not all(path.exists() and path.stat().st_size > 0 for path in required):
            return "idle", "No complete existing output artifacts found. Run the pipeline first."
        return "success", "Loaded existing output artifacts."
