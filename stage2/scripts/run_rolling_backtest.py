# -*- coding: utf-8 -*-
"""Deprecated compatibility wrapper for Stage 3 simulation engine."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
STAGE2_DIR = SCRIPT_DIR.parent
PROJECT_ROOT = STAGE2_DIR.parent

for path in [str(SCRIPT_DIR), str(STAGE2_DIR), str(PROJECT_ROOT)]:
    if path not in sys.path:
        sys.path.insert(0, path)

from stage3.simulation_engine import generate_rebalance_dates, run_full_simulation


def run_rolling_backtest(
    start_date: str = "2021-01-01",
    end_date: str = "2025-12-31",
    transaction_cost: float = 0.003,
    max_turnover: float = 0.30,
):
    _ = max_turnover
    result = run_full_simulation(
        start_date=start_date,
        end_date=end_date,
        transaction_cost=transaction_cost,
        enable_stage4_rules=True,
    )
    output_dir = STAGE2_DIR / "outputs"
    output_dir.mkdir(parents=True, exist_ok=True)
    result["nav"].to_csv(output_dir / "backtest_nav.csv", header=["portfolio_nav"])
    result["weights_history"].to_csv(output_dir / "backtest_weights_history.csv", index=False)
    if "weights_history" in result and not result["weights_history"].empty:
        summary = result["weights_history"].copy()
        summary.to_csv(output_dir / "rolling_rebalance_weights.csv", index=False)
    return result


if __name__ == "__main__":
    run_rolling_backtest()
