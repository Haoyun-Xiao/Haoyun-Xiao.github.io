from __future__ import annotations

import pandas as pd

from .interfaces import BacktestOutput


DAILY_COLUMNS = [
    "date",
    "ts_code",
    "weight_begin",
    "fund_return",
    "gross_contribution",
    "period_start",
    "period_end",
    "is_rebalance_day",
]


def build_category_attribution(daily: pd.DataFrame, fund_info: pd.DataFrame | None = None) -> pd.DataFrame:
    columns = ["category", "gross_contribution", "avg_weight", "n_funds", "n_days"]
    df = _attach_fund_info(daily, fund_info)
    if df.empty or "category" not in df.columns:
        return pd.DataFrame(columns=columns)
    out = (
        df.assign(
            category=df["category"].fillna("未分类"),
            gross_contribution=pd.to_numeric(df["gross_contribution"], errors="coerce").fillna(0.0),
            weight_begin=pd.to_numeric(df["weight_begin"], errors="coerce").fillna(0.0),
        )
        .groupby("category", as_index=False)
        .agg(
            gross_contribution=("gross_contribution", "sum"),
            avg_weight=("weight_begin", "mean"),
            n_funds=("ts_code", "nunique"),
            n_days=("date", "nunique"),
        )
        .sort_values("gross_contribution", ascending=False)
    )
    return out[columns]


def build_period_fund_attribution(daily: pd.DataFrame, fund_info: pd.DataFrame | None = None) -> pd.DataFrame:
    if daily is None or daily.empty:
        return pd.DataFrame(columns=["period_start", "period_end", "ts_code", "gross_contribution"])
    df = daily.copy()
    out = (
        df.groupby(["period_start", "period_end", "ts_code"], as_index=False)
        .agg(
            gross_contribution=("gross_contribution", "sum"),
            avg_weight=("weight_begin", "mean"),
            n_days=("date", "nunique"),
        )
        .sort_values(["period_end", "gross_contribution"], ascending=[True, False])
    )
    return _attach_fund_name(out, fund_info)


def build_weight_return_attribution(daily: pd.DataFrame, fund_info: pd.DataFrame | None = None) -> pd.DataFrame:
    columns = ["ts_code", "fund_name", "avg_weight", "fund_return_compounded", "gross_contribution", "n_days"]
    if daily is None or daily.empty:
        return pd.DataFrame(columns=columns)
    df = _attach_fund_name(daily.copy(), fund_info)
    df["weight_begin"] = pd.to_numeric(df["weight_begin"], errors="coerce").fillna(0.0)
    df["fund_return"] = pd.to_numeric(df["fund_return"], errors="coerce").fillna(0.0)
    df["gross_contribution"] = pd.to_numeric(df["gross_contribution"], errors="coerce").fillna(0.0)
    out = (
        df.groupby(["ts_code"] + (["fund_name"] if "fund_name" in df.columns else []), as_index=False)
        .agg(
            avg_weight=("weight_begin", "mean"),
            fund_return_compounded=("fund_return", lambda values: float((1.0 + values).prod() - 1.0)),
            gross_contribution=("gross_contribution", "sum"),
            n_days=("date", "nunique"),
        )
        .sort_values("gross_contribution", ascending=False)
    )
    if "fund_name" not in out.columns:
        out["fund_name"] = out["ts_code"]
    return out[columns]


def build_rebalance_attribution(
    daily: pd.DataFrame,
    weights: pd.DataFrame,
    fund_info: pd.DataFrame | None = None,
) -> pd.DataFrame:
    columns = ["period_start", "period_end", "ts_code", "fund_name", "action", "weight_prev", "weight_new", "weight_change", "gross_contribution"]
    if daily is None or daily.empty or weights is None or weights.empty or "date" not in weights.columns:
        return pd.DataFrame(columns=columns)

    weight_df = weights.copy()
    weight_df["date"] = pd.to_datetime(weight_df["date"], errors="coerce")
    fund_cols = [col for col in weight_df.columns if col not in {"date", "portfolio_value"}]
    period_contrib = (
        daily.assign(gross_contribution=pd.to_numeric(daily["gross_contribution"], errors="coerce").fillna(0.0))
        .groupby(["period_start", "period_end", "ts_code"], as_index=False)["gross_contribution"]
        .sum()
    )
    rows = []
    previous = pd.Series(dtype=float)
    for _, row in weight_df.sort_values("date").iterrows():
        start = pd.Timestamp(row["date"])
        current = pd.Series({code: float(row.get(code, 0.0) or 0.0) for code in fund_cols})
        period = period_contrib[pd.to_datetime(period_contrib["period_start"], errors="coerce") == start]
        end = period["period_end"].iloc[0] if not period.empty else start
        codes = sorted(set(current[current > 1e-8].index).union(previous[previous > 1e-8].index))
        for code in codes:
            prev_w = float(previous.get(code, 0.0))
            new_w = float(current.get(code, 0.0))
            if prev_w <= 1e-8 and new_w > 1e-8:
                action = "新增"
            elif prev_w > 1e-8 and new_w <= 1e-8:
                action = "清仓"
            elif new_w > prev_w + 1e-6:
                action = "加仓"
            elif new_w < prev_w - 1e-6:
                action = "减仓"
            else:
                action = "保留"
            contribution = period.loc[period["ts_code"] == code, "gross_contribution"].sum()
            rows.append(
                {
                    "period_start": start,
                    "period_end": end,
                    "ts_code": code,
                    "fund_name": code,
                    "action": action,
                    "weight_prev": prev_w,
                    "weight_new": new_w,
                    "weight_change": new_w - prev_w,
                    "gross_contribution": float(contribution),
                }
            )
        previous = current
    return _attach_fund_name(pd.DataFrame(rows), fund_info)[columns]


def build_style_attribution(
    daily: pd.DataFrame,
    step4_results_by_date: dict[pd.Timestamp, dict],
    factor_returns: pd.DataFrame | None,
) -> pd.DataFrame:
    return _build_exposure_attribution(daily, step4_results_by_date, factor_returns, "factor_exposure", "factor", "factor_return")


def build_industry_attribution(
    daily: pd.DataFrame,
    step4_results_by_date: dict[pd.Timestamp, dict],
    industry_returns: pd.DataFrame | None,
) -> pd.DataFrame:
    return _build_exposure_attribution(daily, step4_results_by_date, industry_returns, "industry_exposure", "industry", "industry_return")


def build_consistency_checks(
    daily: pd.DataFrame,
    period: pd.DataFrame,
    style: pd.DataFrame,
    industry: pd.DataFrame,
) -> pd.DataFrame:
    rows = []
    daily_sum = _sum_col(daily, "gross_contribution")
    rows.append(_check_row("日度贡献合计 vs 周期贡献合计", daily_sum, _sum_col(period, "gross_contribution")))
    rows.append(_check_row("日度贡献合计 vs 风格归因合计", daily_sum, _sum_col(style, "contribution"), missing=style is None or style.empty))
    rows.append(_check_row("日度贡献合计 vs 行业归因合计", daily_sum, _sum_col(industry, "contribution"), missing=industry is None or industry.empty))
    return pd.DataFrame(rows)


def build_attribution_outputs(backtest_output: BacktestOutput, fund_info: pd.DataFrame | None = None) -> dict[str, pd.DataFrame]:
    daily = getattr(backtest_output, "daily_fund_attribution", None)
    if daily is None:
        daily = pd.DataFrame(columns=DAILY_COLUMNS)
    else:
        daily = _attach_fund_name(daily.copy(), fund_info)

    period = build_period_fund_attribution(daily, fund_info)
    return {
        "daily_fund": daily,
        "period_fund": period,
        "category": build_category_attribution(daily, fund_info),
        "weight_return": build_weight_return_attribution(daily, fund_info),
    }


def _attach_fund_name(df: pd.DataFrame, fund_info: pd.DataFrame | None) -> pd.DataFrame:
    if fund_info is None or fund_info.empty or "ts_code" not in df.columns:
        return df
    name_col = "fund_name" if "fund_name" in fund_info.columns else None
    if name_col is None:
        return df
    if "fund_name" in df.columns:
        names = dict(zip(fund_info["ts_code"].astype(str), fund_info[name_col].astype(str)))
        df = df.copy()
        df["fund_name"] = df["ts_code"].astype(str).map(names).fillna(df["fund_name"])
        return df
    names = fund_info[["ts_code", name_col]].drop_duplicates("ts_code")
    return df.merge(names, on="ts_code", how="left")


def _attach_fund_info(df: pd.DataFrame, fund_info: pd.DataFrame | None) -> pd.DataFrame:
    if df is None or df.empty or fund_info is None or fund_info.empty or "ts_code" not in df.columns:
        return pd.DataFrame() if df is None else df.copy()
    cols = [col for col in ["ts_code", "fund_name", "category"] if col in fund_info.columns]
    if len(cols) <= 1:
        return df.copy()
    add_cols = [col for col in cols if col == "ts_code" or col not in df.columns]
    return df.copy().merge(fund_info[add_cols].drop_duplicates("ts_code"), on="ts_code", how="left")


def _build_exposure_attribution(
    daily: pd.DataFrame,
    step4_results_by_date: dict[pd.Timestamp, dict],
    returns: pd.DataFrame | None,
    exposure_key: str,
    label_col: str,
    return_col: str,
) -> pd.DataFrame:
    columns = ["period_start", "period_end", label_col, "exposure", return_col, "contribution"]
    if daily is None or daily.empty or not step4_results_by_date or returns is None or returns.empty:
        return pd.DataFrame(columns=columns)

    ret = returns.copy()
    ret.index = pd.to_datetime(ret.index, errors="coerce")
    ret = ret[ret.index.notna()].sort_index().apply(pd.to_numeric, errors="coerce")
    rows = []
    for (start_raw, end_raw), group in daily.groupby(["period_start", "period_end"]):
        start = pd.Timestamp(start_raw)
        end = pd.Timestamp(end_raw)
        payload = step4_results_by_date.get(start)
        matrix = payload.get(exposure_key) if isinstance(payload, dict) else None
        if not isinstance(matrix, pd.DataFrame) or matrix.empty:
            continue
        weights = (
            group.assign(weight_begin=pd.to_numeric(group["weight_begin"], errors="coerce").fillna(0.0))
            .groupby("ts_code")["weight_begin"]
            .mean()
        )
        exposure = (matrix.reindex(weights.index).fillna(0.0).T * weights).T.sum(axis=0)
        window = ret[(ret.index > start) & (ret.index <= end)]
        if window.empty:
            continue
        period_returns = (1.0 + window[[col for col in exposure.index if col in window.columns]]).prod() - 1.0
        total = 0.0
        for label, period_return in period_returns.dropna().items():
            exp = float(exposure.get(label, 0.0) or 0.0)
            contribution = exp * float(period_return)
            total += contribution
            rows.append(
                {
                    "period_start": start,
                    "period_end": end,
                    label_col: label,
                    "exposure": exp,
                    return_col: float(period_return),
                    "contribution": contribution,
                }
            )
        gross = float(pd.to_numeric(group["gross_contribution"], errors="coerce").fillna(0.0).sum())
        rows.append(
            {
                "period_start": start,
                "period_end": end,
                label_col: "残差",
                "exposure": 0.0,
                return_col: 0.0,
                "contribution": gross - total,
            }
        )
    return pd.DataFrame(rows, columns=columns)


def _sum_col(df: pd.DataFrame, col: str) -> float:
    if df is None or df.empty or col not in df.columns:
        return 0.0
    return float(pd.to_numeric(df[col], errors="coerce").fillna(0.0).sum())


def _check_row(name: str, left: float, right: float, missing: bool = False) -> dict:
    diff = left - right
    return {
        "check": name,
        "left_value": left,
        "right_value": right,
        "difference": diff,
        "status": "缺数据" if missing else ("通过" if abs(diff) < 1e-8 else "需关注"),
    }
