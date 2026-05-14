from __future__ import annotations

from pathlib import Path

from dashboard.adapters.base import ModuleAdapter
from dashboard.adapters.io import read_csv
from dashboard.schema import ModuleMetadata, ViewModel


class AttributionAdapter(ModuleAdapter):
    metadata = ModuleMetadata(
        module_id="attribution",
        display_name="收益归因",
        version="1.0",
        provides_views=[
            "daily_fund",
            "period_fund",
            "category",
            "weight_return",
            "rebalance",
            "style",
            "industry",
            "checks",
        ],
        depends_on=["stage3"],
    )

    @property
    def output_dir(self) -> Path:
        return self.project_root / "stage3" / "outputs"

    def load_views(self, run_result=None) -> dict[str, ViewModel]:
        output_dir = self.stage_output_dir("stage3", run_result)
        return {
            "daily_fund": ViewModel("daily_fund", "日度基金贡献", "table", read_csv(output_dir / "attribution_daily_fund.csv"), "stage3/outputs/attribution_daily_fund.csv"),
            "period_fund": ViewModel("period_fund", "调仓周期基金贡献", "table", read_csv(output_dir / "attribution_period_fund.csv"), "stage3/outputs/attribution_period_fund.csv"),
            "category": ViewModel("category", "基金分类贡献", "table", read_csv(output_dir / "attribution_category.csv"), "stage3/outputs/attribution_category.csv"),
            "weight_return": ViewModel("weight_return", "权重与收益拆分", "table", read_csv(output_dir / "attribution_weight_return.csv"), "stage3/outputs/attribution_weight_return.csv"),
            "rebalance": ViewModel("rebalance", "调仓复盘", "table", read_csv(output_dir / "attribution_rebalance.csv"), "stage3/outputs/attribution_rebalance.csv"),
            "style": ViewModel("style", "风格归因", "table", read_csv(output_dir / "attribution_style.csv"), "stage3/outputs/attribution_style.csv"),
            "industry": ViewModel("industry", "行业归因", "table", read_csv(output_dir / "attribution_industry.csv"), "stage3/outputs/attribution_industry.csv"),
            "checks": ViewModel("checks", "归因一致性校验", "table", read_csv(output_dir / "attribution_checks.csv"), "stage3/outputs/attribution_checks.csv"),
        }
