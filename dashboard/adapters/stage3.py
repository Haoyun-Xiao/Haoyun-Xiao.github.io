from __future__ import annotations

from pathlib import Path

from dashboard.adapters.base import ModuleAdapter
from dashboard.adapters.io import load_index_nav, normalize_metric_name, read_csv, read_series_csv
from dashboard.schema import ModuleMetadata, ViewModel


class Stage3Adapter(ModuleAdapter):
    metadata = ModuleMetadata(
        module_id="stage3",
        display_name="Stage 3 回测仿真",
        version="1.1",
        provides_views=[
            "nav",
            "metrics",
            "weights_history",
            "turnover",
            "transactions",
            "optimization_failures",
        ],
        depends_on=["stage2"],
    )

    @property
    def output_dir(self) -> Path:
        return self.project_root / "stage3" / "outputs"

    def load_views(self, run_result=None) -> dict[str, ViewModel]:
        benchmark_code = _benchmark_code(run_result)
        output_dir = self.stage_output_dir("stage3", run_result)
        nav = read_series_csv(output_dir / "nav.csv", value_col="portfolio_nav")
        nav_frame = self._join_benchmark(nav, benchmark_code)
        metrics = read_csv(output_dir / "metrics.csv")
        if not metrics.empty and "value" in metrics.columns:
            key_col = [c for c in metrics.columns if c != "value"][0]
            metrics = metrics.assign(metric=metrics[key_col].map(normalize_metric_name))[["metric", "value"]]
        weights = read_csv(output_dir / "weights_history.csv")
        turnover = read_csv(output_dir / "turnover.csv")
        transactions = read_csv(output_dir / "transaction_log.csv")
        optimization_failures = read_csv(output_dir / "optimization_failures.csv")
        return {
            "nav": ViewModel("nav", "组合业绩与回撤", "series", nav_frame, f"stage3/outputs/nav.csv + Data/index_daily/{benchmark_code}.csv"),
            "metrics": ViewModel("metrics", "回测指标", "metrics", metrics, "stage3/outputs/metrics.csv"),
            "weights_history": ViewModel("weights_history", "权重轨迹", "table", weights, "stage3/outputs/weights_history.csv"),
            "turnover": ViewModel("turnover", "换手与成本", "table", turnover, "stage3/outputs/turnover.csv"),
            "transactions": ViewModel("transactions", "交易日志", "table", transactions, "stage3/outputs/transaction_log.csv"),
            "optimization_failures": ViewModel("optimization_failures", "优化失败记录", "table", optimization_failures, "stage3/outputs/optimization_failures.csv"),
        }

    def _join_benchmark(self, nav, benchmark_code: str):
        if nav.empty:
            return nav
        frame = nav.rename("组合业绩").to_frame()
        benchmark = load_index_nav(self.project_root / "Data" / "index_daily" / f"{benchmark_code}.csv")
        if benchmark.empty:
            return frame
        benchmark = benchmark[(benchmark.index >= frame.index.min()) & (benchmark.index <= frame.index.max())]
        if benchmark.empty:
            return frame
        benchmark = benchmark / benchmark.iloc[0]
        return frame.join(benchmark.rename("基准业绩"), how="left").ffill()


def _benchmark_code(run_result) -> str:
    try:
        return run_result.params_snapshot.get("stage2", {}).get("benchmark", {}).get("index_code", "000300_SH")
    except AttributeError:
        return "000300_SH"
