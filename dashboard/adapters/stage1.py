from __future__ import annotations

from pathlib import Path

import pandas as pd

from dashboard.adapters.base import ModuleAdapter
from dashboard.adapters.io import dated_files, file_date, read_csv
from dashboard.schema import ModuleMetadata, ViewModel


class Stage1Adapter(ModuleAdapter):
    metadata = ModuleMetadata(
        module_id="stage1",
        display_name="Stage 1 基金研究",
        version="1.1",
        provides_views=["rankings", "dimension_scores", "score_history", "registry"],
    )

    @property
    def output_dir(self) -> Path:
        return self.project_root / "stage1" / "outputs"

    def load_views(self, run_result=None) -> dict[str, ViewModel]:
        output_dir = self.stage_output_dir("stage1", run_result)
        rankings = read_csv(output_dir / "final_rankings.csv")
        drop_cols = ["absolute_return_score", "absolute_return_raw", "absolute_win_rate_score", "absolute_win_rate_raw", "confidence"]
        rankings = rankings.drop(columns=[c for c in drop_cols if c in rankings.columns])
        scores = read_csv(output_dir / "dimension_scores.csv")
        registry = read_csv(output_dir / "fund_registry.csv")
        score_history = self._score_history(output_dir)
        return {
            "rankings": ViewModel("rankings", "基金综合排名", "table", rankings, "stage1/outputs/final_rankings.csv"),
            "dimension_scores": ViewModel("dimension_scores", "维度打分卡", "table", scores, "stage1/outputs/dimension_scores.csv"),
            "score_history": ViewModel("score_history", "历史截面综合得分", "line", score_history, "stage1/outputs/dimension_scores_*.csv"),
            "registry": ViewModel("registry", "基金注册表", "table", registry, "stage1/outputs/fund_registry.csv"),
        }

    def _score_history(self, output_dir: Path | None = None) -> pd.DataFrame:
        output_dir = output_dir or self.output_dir
        rows = []
        for path in dated_files(output_dir, "dimension_scores"):
            date = file_date(path)
            df = read_csv(path)
            if date is None or df.empty or "ts_code" not in df.columns or "composite_score" not in df.columns:
                continue
            for _, row in df.iterrows():
                rows.append({"date": date, "ts_code": row.get("ts_code"), "composite_score": row.get("composite_score")})
        return pd.DataFrame(rows)
