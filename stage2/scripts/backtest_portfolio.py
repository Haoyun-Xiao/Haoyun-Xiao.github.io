# -*- coding: utf-8 -*-
"""Deprecated compatibility wrapper for Stage 3 backtest engine."""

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

from stage3.backtest_engine import backtest_with_dynamic_weights, build_returns_from_nav, load_nav_matrix
from stage3.interfaces import BacktestInput


def backtest_portfolio(
    target_weights: dict,
    inception_dates: dict,
    nav_dir: Path,
    start_date: str = "2018-01-01",
    end_date: str = "2026-04-01",
    rebalance_freq: str = "QE",
):
    _ = inception_dates
    _ = rebalance_freq
    weights_df = pd.DataFrame([
        {"date": pd.Timestamp(start_date), **target_weights},
        {"date": pd.Timestamp(end_date), **target_weights},
    ])
    codes = list(target_weights.keys())
    nav_df = load_nav_matrix(codes, nav_dir=nav_dir, start_date=start_date, end_date=end_date)
    returns_df = build_returns_from_nav(nav_df)
    result = backtest_with_dynamic_weights(BacktestInput(weights=weights_df, returns=returns_df))
    return {
        "nav": result.nav,
        "weights_history": result.weights_history,
        "metrics": result.metrics,
    }


if __name__ == "__main__":
    raise SystemExit("Deprecated: use stage3.simulation_engine or stage3.backtest_engine instead.")

