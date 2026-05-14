"""
pipeline_runner.py — 最简版中间层
=================================
职责：把前端参数字典 → 临时 config → 调 Stage 1-4 → 返回 DataFrame/dict
原则：只做"改配置、读结果"两件事，不封装任何业务逻辑。

实现方式（可靠性优先）：
  1. 备份原 config.yaml
  2. 把用户参数合并后写回原 config.yaml
  3. 依次调 step4 → step5 → run_full_simulation
     （底层代码的 load_config() 每次都会重新打开文件，所以一定读到新内容）
  4. 读 outputs/ CSV 为 DataFrame 返回
  5. finally 块恢复原 config.yaml
  6. __init__ 时自动清理上次异常退出留下的备份
"""
from __future__ import annotations

import copy
import os
import sys
from contextlib import redirect_stdout
from dataclasses import dataclass
from io import StringIO
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

# ------------------------------------------------------------------
# 路径对齐：确保无论从哪里启动都能找到 stage1/stage2/stage3
# ------------------------------------------------------------------
_DASHBOARD_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _DASHBOARD_DIR.parent
for _p in [str(_PROJECT_ROOT), str(_PROJECT_ROOT / "stage2" / "scripts")]:
    if _p not in sys.path:
        sys.path.insert(0, _p)

from stage2.scripts import step4_optimization_inputs as step4
from stage2.scripts import step5_portfolio_optimization as step5
from stage3.simulation_engine import run_full_simulation


# ------------------------------------------------------------------
# 结果容器 — 只用原生类型，不自定义类
# ------------------------------------------------------------------
@dataclass
class PipelineResult:
    """透传底层结果，前端直接消费 DataFrame/dict。"""

    portfolio_weights: pd.DataFrame | None = None
    portfolio_report: dict[str, Any] | None = None
    backtest_nav: pd.Series | None = None
    backtest_metrics: dict[str, float] | None = None
    weights_history: pd.DataFrame | None = None
    turnover_series: pd.DataFrame | None = None
    transaction_log: pd.DataFrame | None = None
    factor_exposure_comparison: pd.DataFrame | None = None
    industry_exposure_comparison: pd.DataFrame | None = None
    alerts_log: pd.DataFrame | None = None
    trigger_log: pd.DataFrame | None = None
    high_frequency_monitor_log: pd.DataFrame | None = None
    raw_logs: str = ""           # 捕获的 print / logging 输出
    raw_config: dict | None = None


class PipelineRunner:
    """
    最薄封装：备份→改原文件→运行→恢复。
    不使用 monkey-patch / importlib.reload，避免 Streamlit 模块缓存导致失效。
    """

    def __init__(self, project_root: str | Path | None = None):
        self.project_root = Path(project_root).resolve() if project_root else _PROJECT_ROOT
        self.stage1_dir = self.project_root / "stage1"
        self.stage2_dir = self.project_root / "stage2"
        self.stage3_dir = self.project_root / "stage3"
        self.stage2_outputs = self.stage2_dir / "outputs"
        self.stage3_outputs = self.stage3_dir / "outputs"

        # 启动时检查并恢复上次异常退出留下的备份
        self._cleanup_stale_backups()

    # --------------------------------------------------------------
    # 公有接口
    # --------------------------------------------------------------
    def run(self, params: dict) -> PipelineResult:
        """
        执行完整链路。

        Parameters
        ----------
        params : dict
            前端收集的用户参数，例如：
            {
                "fund_pool": [...],
                "benchmark": {"index_code": "000300_SH"},
                "optimization": {"risk_aversion": 3.0},
                "constraints": {"max_weight": 0.20, ...},
                "start_date": "2021-01-01",
                "end_date": "2025-12-31",
                "transaction_cost": 0.003,
            }
        """
        log_buffer = StringIO()

        with redirect_stdout(log_buffer):
            # 1. 读取现有 config
            s1_cfg = self._load_yaml(self.stage1_dir / "config.yaml")
            s2_cfg = self._load_yaml(self.stage2_dir / "config.yaml")

            # 2. 与用户参数深度合并
            s1_cfg = self._deep_merge(s1_cfg, self._filter_params(params, "stage1"))
            s2_cfg = self._deep_merge(s2_cfg, self._filter_params(params, "stage2"))

            # 3. 备份原文件并写入新内容
            s1_backup_path = self._backup_config(self.stage1_dir / "config.yaml")
            s2_backup_path = self._backup_config(self.stage2_dir / "config.yaml")

            try:
                self._write_yaml(self.stage1_dir / "config.yaml", s1_cfg)
                self._write_yaml(self.stage2_dir / "config.yaml", s2_cfg)

                # 4. 运行核心链路（此时底层 load_config 读到的就是新内容）
                step4_result = step4.main(as_of_date=None, save_output=True)
                weights_df = step5.main(
                    w_prev=None,
                    as_of_date=None,
                    save_output=True,
                    input_data=step4_result,
                )
                sim_result = run_full_simulation(
                    start_date=params.get("start_date", "2021-01-01"),
                    end_date=params.get("end_date", "2025-12-31"),
                    transaction_cost=params.get("transaction_cost", 0.003),
                    enable_stage4_rules=params.get("enable_stage4_rules", True),
                )
            finally:
                # 5. 恢复原始 config（避免污染后续调用）
                self._restore_config(self.stage1_dir / "config.yaml", s1_backup_path)
                self._restore_config(self.stage2_dir / "config.yaml", s2_backup_path)

        # 6. 读取输出文件为 DataFrame
        result = self._collect_results()
        result.raw_logs = log_buffer.getvalue()
        result.raw_config = {"stage1": s1_cfg, "stage2": s2_cfg}
        return result

    # --------------------------------------------------------------
    # 内部：配置处理
    # --------------------------------------------------------------
    @staticmethod
    def _load_yaml(path: Path) -> dict:
        if not path.exists():
            return {}
        with open(path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}

    @staticmethod
    def _write_yaml(path: Path, data: dict) -> None:
        path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")

    @staticmethod
    def _deep_merge(base: dict, override: dict) -> dict:
        """递归合并，override 优先。"""
        result = copy.deepcopy(base)
        for key, val in override.items():
            if isinstance(val, dict) and isinstance(result.get(key), dict):
                result[key] = PipelineRunner._deep_merge(result[key], val)
            else:
                result[key] = val
        return result

    @staticmethod
    def _filter_params(params: dict, stage: str) -> dict:
        """
        把统一参数字典拆给 stage1 / stage2。
        当前规则：已知 stage1 专属键走 stage1，其余默认走 stage2。
        """
        stage1_keys = {
            "performance_dimensions",
            "alpha_signals",
            "ranking",
            "step0",
            "step1",
        }
        if stage == "stage1":
            return {k: v for k, v in params.items() if k in stage1_keys}
        # stage2 收剩余 + 所有通用键
        return {k: v for k, v in params.items() if k not in stage1_keys}

    # --------------------------------------------------------------
    # 内部：备份与恢复
    # --------------------------------------------------------------
    def _cleanup_stale_backups(self) -> None:
        """启动时检查并恢复上次异常退出留下的备份。"""
        for cfg_path in [self.stage1_dir / "config.yaml", self.stage2_dir / "config.yaml"]:
            backup_path = cfg_path.with_suffix(cfg_path.suffix + ".bak")
            if backup_path.exists():
                self._restore_config(cfg_path, backup_path)

    @staticmethod
    def _backup_config(config_path: Path) -> Path:
        """备份原 config，返回备份文件路径。"""
        backup_path = config_path.with_suffix(config_path.suffix + ".bak")
        if backup_path.exists():
            # 已存在备份（理论上不应发生，因为 __init__ 已清理），保留旧备份
            pass
        else:
            backup_path.write_bytes(config_path.read_bytes())
        return backup_path

    @staticmethod
    def _restore_config(config_path: Path, backup_path: Path) -> None:
        """从备份恢复 config，并删除备份文件。"""
        if backup_path.exists():
            config_path.write_bytes(backup_path.read_bytes())
            backup_path.unlink(missing_ok=True)

    # --------------------------------------------------------------
    # 内部：结果收集
    # --------------------------------------------------------------
    def _collect_results(self) -> PipelineResult:
        r = PipelineResult()

        # Stage 2 输出
        r.portfolio_weights = self._read_csv(self.stage2_outputs / "portfolio_weights.csv")
        r.factor_exposure_comparison = self._read_csv(
            self.stage2_outputs / "factor_exposure_comparison.csv"
        )
        r.industry_exposure_comparison = self._read_csv(
            self.stage2_outputs / "industry_exposure_comparison.csv"
        )
        r.portfolio_report = self._read_report_csv(self.stage2_outputs / "portfolio_report.csv")

        # Stage 3 输出
        r.backtest_nav = self._read_series(self.stage3_outputs / "nav.csv", col=0)
        r.backtest_metrics = self._read_metrics_csv(self.stage3_outputs / "metrics.csv")
        r.weights_history = self._read_csv(self.stage3_outputs / "weights_history.csv")
        r.turnover_series = self._read_csv(self.stage3_outputs / "turnover.csv")
        r.transaction_log = self._read_csv(self.stage3_outputs / "transaction_log.csv")
        r.alerts_log = self._read_csv(self.stage3_outputs / "alerts_log.csv")
        r.trigger_log = self._read_csv(self.stage3_outputs / "trigger_log.csv")
        r.high_frequency_monitor_log = self._read_csv(
            self.stage3_outputs / "high_frequency_monitor_log.csv"
        )
        return r

    @staticmethod
    def _read_csv(path: Path) -> pd.DataFrame | None:
        if path.exists():
            return pd.read_csv(path, encoding="utf-8-sig")
        return None

    @staticmethod
    def _read_series(path: Path, col: int = 0) -> pd.Series | None:
        df = PipelineRunner._read_csv(path)
        if df is None or df.empty:
            return None
        # 假设第一列是日期索引
        date_col = df.columns[0]
        df[date_col] = pd.to_datetime(df[date_col], errors="coerce")
        return df.set_index(date_col).iloc[:, col]

    @staticmethod
    def _read_report_csv(path: Path) -> dict | None:
        df = PipelineRunner._read_csv(path)
        if df is None or df.empty:
            return None
        return dict(zip(df.iloc[:, 0], df.iloc[:, 1]))

    @staticmethod
    def _read_metrics_csv(path: Path) -> dict[str, float] | None:
        df = PipelineRunner._read_csv(path)
        if df is None or df.empty:
            return None
        # metrics.csv 由 pd.Series(..., name="value").to_csv() 写入，格式为：
        #   ,value
        #   total_return,0.123
        #   annualized_return,0.05
        #   ...
        # 第一列是 metric 名，第二列是数值。
        if len(df.columns) == 2 and "value" in df.columns:
            key_col = [c for c in df.columns if c != "value"][0]
            return {
                str(k): float(v) if pd.notna(v) else 0.0
                for k, v in zip(df[key_col], df["value"])
            }
        # 兜底：已有标准 header 的情况
        if "value" in df.columns:
            return df["value"].to_dict()
        return df.to_dict()


# ------------------------------------------------------------------
# 便捷函数：一行调用
# ------------------------------------------------------------------
def run_pipeline(params: dict) -> PipelineResult:
    return PipelineRunner().run(params)
