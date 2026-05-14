from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from dashboard.schema import DashboardRunResult


STAGES = ("stage1", "stage2", "stage3", "stage4")


class ArtifactStore:
    def __init__(self, project_root: Path, keep_success: int = 10, keep_failed: int = 3):
        self.project_root = Path(project_root)
        self.root = self.project_root / "dashboard" / "run_artifacts"
        self.latest_path = self.root / "latest.json"
        self.keep_success = keep_success
        self.keep_failed = keep_failed
        self.root.mkdir(parents=True, exist_ok=True)

    def capture(self, result: DashboardRunResult, since_ts: float) -> Path:
        tmp_dir = self.root / f".tmp_{result.run_id}"
        final_dir = self.root / result.run_id
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir)
        tmp_dir.mkdir(parents=True)

        artifacts: dict[str, Path] = {}
        for stage in STAGES:
            dst = tmp_dir / stage
            dst.mkdir(parents=True, exist_ok=True)
            self._copy_recent_files(self.project_root / stage / "outputs", dst, since_ts)
            artifacts[stage] = final_dir / stage

        manifest = self._manifest(result, final_dir, artifacts)
        (tmp_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        if final_dir.exists():
            shutil.rmtree(final_dir)
        shutil.move(str(tmp_dir), str(final_dir))
        result.artifacts = artifacts

        if result.status == "success":
            self.latest_path.write_text(
                json.dumps({"run_id": result.run_id}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        self.cleanup()
        return final_dir

    def load_latest(self) -> DashboardRunResult | None:
        if not self.latest_path.exists():
            return None
        try:
            payload = json.loads(self.latest_path.read_text(encoding="utf-8"))
            run_id = payload.get("run_id")
        except Exception:
            return None
        return self.load_run(run_id) if run_id else None

    def load_run(self, run_id: str) -> DashboardRunResult | None:
        manifest_path = self.root / str(run_id) / "manifest.json"
        if not manifest_path.exists():
            return None
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            started_at = datetime.fromisoformat(manifest["started_at"])
            finished_raw = manifest.get("finished_at")
            artifacts = {
                stage: self.project_root / path
                for stage, path in (manifest.get("artifacts") or {}).items()
            }
            return DashboardRunResult(
                run_id=manifest["run_id"],
                status=manifest.get("status", "success"),
                started_at=started_at,
                finished_at=datetime.fromisoformat(finished_raw) if finished_raw else None,
                params_snapshot=manifest.get("params_snapshot") or {},
                raw_logs=manifest.get("raw_logs", ""),
                artifacts=artifacts,
                error=manifest.get("error", ""),
                project_root=self.project_root,
            )
        except Exception:
            return None

    def list_runs(self) -> list[dict[str, Any]]:
        return list(reversed(self._runs()))

    def cleanup(self) -> None:
        runs = self._runs()
        latest_id = self._latest_run_id()
        keep: set[str] = set()
        if latest_id:
            keep.add(latest_id)

        success = [run for run in runs if run["status"] == "success"]
        failed = [run for run in runs if run["status"] == "failed"]
        keep.update(run["run_id"] for run in success[-self.keep_success :])
        keep.update(run["run_id"] for run in failed[-self.keep_failed :])

        for path in self.root.iterdir():
            if not path.is_dir():
                continue
            if path.name.startswith(".tmp_"):
                shutil.rmtree(path, ignore_errors=True)
                continue
            if path.name not in keep:
                shutil.rmtree(path, ignore_errors=True)

    def clear_failed_runs(self) -> int:
        count = 0
        for run in self._runs():
            if run["status"] != "failed":
                continue
            path = self.root / run["run_id"]
            if path.exists():
                shutil.rmtree(path, ignore_errors=True)
                count += 1
        return count

    def _runs(self) -> list[dict[str, Any]]:
        runs = []
        if not self.root.exists():
            return runs
        for manifest_path in self.root.glob("*/manifest.json"):
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                finished = manifest.get("finished_at") or manifest.get("started_at") or ""
                runs.append(
                    {
                        "run_id": manifest.get("run_id", manifest_path.parent.name),
                        "status": manifest.get("status", "success"),
                        "finished_at": finished,
                    }
                )
            except Exception:
                continue
        return sorted(runs, key=lambda item: item["finished_at"])

    def _latest_run_id(self) -> str | None:
        if not self.latest_path.exists():
            return None
        try:
            return json.loads(self.latest_path.read_text(encoding="utf-8")).get("run_id")
        except Exception:
            return None

    def _copy_recent_files(self, src: Path, dst: Path, since_ts: float) -> None:
        if not src.exists():
            return
        for path in src.rglob("*"):
            if not path.is_file():
                continue
            if path.stat().st_mtime < since_ts:
                continue
            target = dst / path.relative_to(src)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)

    def _manifest(self, result: DashboardRunResult, artifact_dir: Path, artifacts: dict[str, Path]) -> dict[str, Any]:
        return {
            "run_id": result.run_id,
            "status": result.status,
            "started_at": result.started_at.isoformat(),
            "finished_at": result.finished_at.isoformat() if result.finished_at else None,
            "params_snapshot": result.params_snapshot,
            "error": result.error,
            "raw_logs": result.raw_logs,
            "artifact_dir": self._relative(artifact_dir),
            "artifacts": {stage: self._relative(path) for stage, path in artifacts.items()},
        }

    def _relative(self, path: Path) -> str:
        try:
            return str(Path(path).relative_to(self.project_root))
        except ValueError:
            return str(path)
