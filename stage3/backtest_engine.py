from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from stage2.scripts.helpers import load_fund_nav_series

from .cost_models import fixed_cost
from .interfaces import BacktestInput, BacktestOutput
from .metrics import calculate_metrics


def load_nav_matrix(codes: list[str], nav_dir: Path, start_date: str, end_date: str) -> pd.DataFrame:
    nav_dict: dict[str, pd.Series] = {}
    for code in codes:
        nav = load_fund_nav_series(code, nav_dir=nav_dir)
        nav = nav[(nav.index >= pd.Timestamp(start_date)) & (nav.index <= pd.Timestamp(end_date))]
        # 防御性去重
        nav = nav[~nav.index.duplicated(keep='last')]
        nav_dict[code] = nav
    nav_df = pd.DataFrame(nav_dict).dropna(how="all").sort_index()
    nav_df = nav_df.loc[:, ~nav_df.columns.duplicated()]
    return nav_df


def build_returns_from_nav(nav_df: pd.DataFrame) -> pd.DataFrame:
    nav_df = nav_df.copy()
    nav_df = nav_df.sort_index()
    returns_df = nav_df.pct_change()
    returns_df = returns_df.iloc[1:]
    returns_df = returns_df.loc[:, ~returns_df.columns.duplicated()]
    return returns_df


def backtest_with_dynamic_weights(backtest_input: BacktestInput) -> BacktestOutput:
    weights_df = backtest_input.weights.copy()
    returns_df = backtest_input.returns.copy()
    if "date" not in weights_df.columns:
        raise ValueError("weights DataFrame must include 'date' column")
    weights_df["date"] = pd.to_datetime(weights_df["date"])
    weights_df = weights_df.sort_values("date").reset_index(drop=True)

    all_codes = [c for c in weights_df.columns if c != "date"]
    all_codes = list(dict.fromkeys(all_codes))
    nav_series: dict[pd.Timestamp, float] = {}
    turnover_records: list[dict] = []
    transaction_records: list[dict] = []
    weights_records: list[dict] = []
    attribution_records: list[dict] = []

    current_weights = {c: float(weights_df.iloc[0].get(c, 0.0)) for c in all_codes}
    portfolio_value = 1.0
    start_date = weights_df.iloc[0]["date"]
    nav_series[start_date] = portfolio_value
    weights_records.append({"date": start_date, **current_weights, "portfolio_value": portfolio_value})

    for i in range(1, len(weights_df)):
        prev_date = pd.Timestamp(weights_df.iloc[i - 1]["date"])
        curr_date = pd.Timestamp(weights_df.iloc[i]["date"])
        next_weights = {c: float(weights_df.iloc[i].get(c, 0.0)) for c in all_codes}

        period_dates = returns_df.index[(returns_df.index > prev_date) & (returns_df.index <= curr_date)]
        for date in period_dates:
            daily_rets = returns_df.loc[date]
            if isinstance(daily_rets, pd.DataFrame):
                daily_rets = daily_rets.iloc[0]
            valid_codes = [c for c in all_codes if pd.notna(daily_rets.get(c, np.nan))]
            if not valid_codes:
                continue
            valid_weight_sum = sum(current_weights.get(c, 0.0) for c in valid_codes)
            if valid_weight_sum <= 0:
                continue
            normalized_weights = {c: current_weights.get(c, 0.0) / valid_weight_sum for c in valid_codes}
            daily_ret = sum(normalized_weights.get(c, 0.0) * float(daily_rets.get(c, 0.0)) for c in valid_codes)
            for code in valid_codes:
                fund_return = float(daily_rets.get(code, 0.0))
                weight_begin = normalized_weights.get(code, 0.0)
                attribution_records.append({
                    "date": pd.Timestamp(date),
                    "ts_code": code,
                    "weight_begin": weight_begin,
                    "fund_return": fund_return,
                    "gross_contribution": weight_begin * fund_return,
                    "period_start": prev_date,
                    "period_end": curr_date,
                    "is_rebalance_day": pd.Timestamp(date) == curr_date,
                })
            portfolio_value *= (1 + daily_ret)
            nav_series[pd.Timestamp(date)] = portfolio_value

            drifted = {}
            total_val = 0.0
            for code in valid_codes:
                daily_value = daily_rets.get(code, np.nan)
                weight_value = normalized_weights.get(code, 0.0) * (1 + float(daily_value))
                drifted[code] = weight_value
                total_val += weight_value
            for code in all_codes:
                if code not in drifted:
                    drifted[code] = 0.0
            if total_val > 0:
                current_weights = {code: value / total_val for code, value in drifted.items()}

        turnover = sum(abs(next_weights.get(c, 0.0) - current_weights.get(c, 0.0)) for c in all_codes) / 2.0
        cost = fixed_cost(turnover, backtest_input.transaction_cost)
        portfolio_value *= (1 - cost)
        nav_series[curr_date] = portfolio_value
        transaction_records.append({"date": curr_date, "turnover": turnover, "cost": cost})
        turnover_records.append({"date": curr_date, "turnover": turnover, "cost": cost})
        current_weights = next_weights.copy()
        weights_records.append({"date": curr_date, **current_weights, "portfolio_value": portfolio_value})

    nav = pd.Series(nav_series).sort_index()
    return BacktestOutput(
        nav=nav,
        metrics=calculate_metrics(nav),
        weights_history=pd.DataFrame(weights_records),
        turnover_series=pd.DataFrame(turnover_records),
        transaction_log=pd.DataFrame(transaction_records),
        daily_fund_attribution=pd.DataFrame(attribution_records),
    )
