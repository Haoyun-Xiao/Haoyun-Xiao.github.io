# -*- coding: utf-8 -*-
"""
precompute_stage1_snapshots.py — 批量预跑 Stage 1 历史截面
============================================================

对每个季度调仓日：
  1. 运行 step2_dimension_scores.py (as_of_date)
  2. 运行 step3_composite_ranking.py (as_of_date)

产出：
  stage1/outputs/dimension_scores_YYYYMMDD.pkl
  stage1/outputs/final_rankings_YYYYMMDD.csv

注意：
  - factor_portraits.pkl / industry_portraits.pkl 已包含全历史数据，
    step4 的 _select_latest_portrait_row 会自动截断，无需预跑 step1。
  - 此脚本需在项目根目录 (stage2/) 下运行。
"""

import sys
import os
from pathlib import Path
from datetime import datetime

import pandas as pd

# ------------------------------------------------------------------
# 路径设置
# ------------------------------------------------------------------
SCRIPT_DIR = Path(__file__).resolve().parent
STAGE2_DIR = SCRIPT_DIR.parent
PROJECT_ROOT = STAGE2_DIR.parent

for p in [str(SCRIPT_DIR), str(STAGE2_DIR), str(PROJECT_ROOT)]:
    if p not in sys.path:
        sys.path.insert(0, p)

from stage2.scripts.helpers import load_config, resolve_path
from stage2.scripts.run_rolling_backtest import generate_rebalance_dates

# 导入 Stage 1 模块
# 必须将 stage1/scripts 放在 sys.path 最前面，确保 step2/step3 的 `from helpers import`
# 找到的是 stage1 自己的 helpers.py，而非 stage2 的。
stage1_scripts = Path(PROJECT_ROOT) / "stage1" / "scripts"
if str(stage1_scripts) in sys.path:
    sys.path.remove(str(stage1_scripts))
sys.path.insert(0, str(stage1_scripts))

# 清除可能已被 stage2 缓存的 helpers 模块，强制重新导入 stage1 版本
for mod_name in list(sys.modules.keys()):
    if mod_name == "helpers" or mod_name.endswith(".helpers"):
        del sys.modules[mod_name]

import step2_dimension_scores as step2
import step3_composite_ranking as step3


def precompute_snapshots(start_date="2021-01-01", end_date="2025-12-31"):
    rebalance_dates = generate_rebalance_dates(start_date, end_date)
    print(f"需要预跑的截面数: {len(rebalance_dates)}")

    for i, date in enumerate(rebalance_dates, 1):
        date_str = date.strftime("%Y-%m-%d")
        print("\n" + "=" * 70)
        print(f"[{i}/{len(rebalance_dates)}] 预跑截面: {date_str}")
        print("=" * 70)

        # Step 2: 维度打分（Performance 模式，带 as_of_date 截断）
        try:
            step2.main(as_of_date=date)
        except Exception as e:
            print(f"  [ERROR] Step 2 失败 ({date_str}): {e}")
            continue

        # Step 3: 综合排名
        try:
            step3.main(as_of_date=date)
        except Exception as e:
            print(f"  [ERROR] Step 3 失败 ({date_str}): {e}")
            continue

    print("\n" + "=" * 70)
    print("预跑完成")
    print("=" * 70)


if __name__ == "__main__":
    precompute_snapshots()
