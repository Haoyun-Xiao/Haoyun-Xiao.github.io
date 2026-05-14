from __future__ import annotations

import json
import pickle
import re
from pathlib import Path
from typing import Any

import pandas as pd
from pandas.errors import EmptyDataError
from pandas.api.types import is_object_dtype, is_string_dtype


FACTOR_LABELS = {
    "BETA": "市场贝塔",
    "RSTR": "动量",
    "LNCAP": "大盘",
    "EARNYILD": "盈利收益",
    "GROWTH": "成长",
    "LEVERAGE": "杠杆",
    "LIQUIDITY": "流动性",
    "RESVOL": "残差波动",
    "BTOP": "价值",
    "NLSIZE": "非线性市值",
}

METRIC_VALUE_LABELS = {
    "n_funds": "基金数量",
    "expected_alpha_annual": "预期年化阿尔法",
    "expected_volatility_annual": "预期年化波动率",
    "tracking_error_annual": "年化跟踪误差",
    "information_ratio": "信息比率",
    "gross_return_sum": "基金毛贡献合计",
    "cost_drag_sum": "成本拖累合计",
    "net_return": "组合净收益",
    "residual_compounding": "复利残差",
}

TEXT_VALUE_LABELS = {
    "Industry deviation exceeded": "行业偏离超阈值",
    "Factor deviation breach": "因子偏离突破硬约束",
    "Industry deviation breach": "行业偏离突破硬约束",
    "Portfolio weight drift detected": "组合权重漂移",
    "Daily weight drift exceeded": "日频权重漂移超阈值",
    "Rolling regression drift exceeded": "滚动回归风格漂移超阈值",
    "Critical alert triggered emergency rebalance": "红灯告警触发应急再平衡",
}

FUND_CODE_COLUMNS = ("ts_code", "fund_code")
FUND_NAME_COLUMNS = ("fund_name", "name")
FUND_CODE_PATTERN = re.compile(r"^\d{6}(?:\.OF)?$")

COLUMN_LABELS = {
    "ts_code": "基金代码",
    "fund_code": "基金代码",
    "code": "代码",
    "fund_name": "基金名称",
    "name": "名称",
    "category": "基金标签",
    "manager": "基金经理",
    "composite_score": "综合得分",
    "rank": "同类排名",
    "confidence": "排名置信度",
    "absolute_return_score": "绝对收益得分",
    "absolute_return_raw": "绝对收益原值",
    "absolute_win_rate_score": "绝对胜率得分",
    "absolute_win_rate_raw": "绝对胜率原值",
    "portfolio_value": "组合净值",
    "nav_file": "净值文件",
    "portfolio_file": "持仓文件",
    "has_nav": "有净值数据",
    "has_portfolio": "有持仓数据",
    "has_score": "有打分数据",
    "has_alpha": "有 Alpha 信号",
    "has_style": "有风格画像",
    "has_industry": "有行业画像",
    "status": "状态",
    "excluded_funds": "排除基金",
    "excess_return_score": "超额收益得分",
    "excess_return_raw": "超额收益原值",
    "win_rate_score": "胜率得分",
    "win_rate_raw": "胜率原值",
    "ulcer_index_score": "回撤痛苦指数得分",
    "ulcer_index_raw": "回撤痛苦指数原值",
    "downside_capture_score": "下行捕获得分",
    "downside_capture_raw": "下行捕获原值",
    "accruals": "应计质量",
    "op_profitability": "经营盈利能力",
    "asset_growth": "资产增长",
    "sue": "盈利惊喜",
    "coverage": "分析覆盖度",
    "匹配度": "持仓匹配度",
    "weight": "权重",
    "factor": "因子",
    "factor_cn": "因子",
    "industry": "行业",
    "portfolio": "组合",
    "benchmark": "基准",
    "deviation": "偏离",
    "date": "日期",
    "end_date": "截面日期",
    "report_type": "报告类型",
    "ann_date": "公告日期",
    "factor_date": "因子日期",
    "is_simulated": "是否模拟",
    "matched_pct": "持仓匹配比例",
    "metric": "指标",
    "value": "暴露值",
    "factor_return": "因子区间收益",
    "industry_return": "行业区间收益",
    "estimated_contribution": "估算收益贡献",
    "period_start": "收益起始日",
    "period_end": "收益结束日",
    "weight_begin": "期初权重",
    "fund_return": "基金收益",
    "gross_contribution": "毛收益贡献",
    "avg_weight": "平均权重",
    "fund_return_compounded": "基金区间收益",
    "n_days": "交易天数",
    "is_rebalance_day": "是否调仓日",
    "action": "调仓动作",
    "weight_prev": "调仓前权重",
    "weight_new": "调仓后权重",
    "weight_change": "权重变化",
    "exposure": "暴露",
    "factor_return": "因子收益",
    "industry_return": "行业收益",
    "contribution": "收益贡献",
    "check": "校验项",
    "left_value": "左侧值",
    "right_value": "右侧值",
    "difference": "差异",
    "gross_return_sum": "基金毛贡献合计",
    "cost_drag_sum": "成本拖累合计",
    "net_return": "组合净收益",
    "residual_compounding": "复利残差",
    "turnover": "换手率",
    "cost": "成本",
    "alert_type": "告警类型",
    "severity": "严重程度",
    "trigger_type": "触发类型",
    "trigger_date": "触发日期",
    "action": "动作",
    "reason": "原因",
    "entity_id": "对象",
    "metric_value": "指标值",
    "threshold": "阈值",
    "message": "说明",
    "scope": "层级",
    "record_type": "记录类型",
    "level": "级别",
    "nav_stale": "净值断更",
    "data_break": "数据中断",
    "weight_drift": "权重漂移",
    "factor_drift": "因子漂移",
    "industry_deviation": "行业偏离",
    "daily_weight_drift": "日频权重漂移",
    "rolling_style_drift": "滚动风格漂移",
    "style_drift": "风格漂移",
    "factor_deviation_breach": "因子偏离突破",
    "industry_deviation_breach": "行业偏离突破",
    "constraint_breach": "约束突破",
    "scheduled": "定期调仓",
    "event": "事件触发",
    "max_weight_breach": "单基权重超限",
    "nav_missing": "净值缺失",
}

VALUE_LABELS = {
    "normal": "正常",
    "low_peer_count": "同类样本少",
    "red": "红灯",
    "yellow": "黄灯",
    "green": "绿灯",
    "critical": "严重",
    "high": "高",
    "low": "低",
    "alert": "告警",
    "trigger": "触发",
    "record_only": "仅记录",
    "full_optimize": "完整再优化",
    "emergency_rebuild": "应急重建",
    "portfolio": "组合",
    "fund": "基金",
    "nav_stale": "净值断更",
    "data_break": "数据中断",
    "weight_drift": "权重漂移",
    "factor_drift": "因子漂移",
    "industry_deviation": "行业偏离",
    "daily_weight_drift": "日频权重漂移",
    "rolling_style_drift": "滚动风格漂移",
    "weekly_industry_drift": "周频行业漂移",
    "style_drift": "风格漂移",
    "turnover_drift_breach": "换手漂移突破",
    "factor_deviation_breach": "因子偏离突破",
    "industry_deviation_breach": "行业偏离突破",
    "constraint_breach": "约束突破",
    "max_weight_breach": "单基权重超限",
    "nav_missing": "净值缺失",
    "scheduled": "定期调仓",
    "manager_change": "基金经理变更",
    "event": "事件触发",
    "annual": "年报",
    "semi_annual": "半年报",
    "q1_quarterly": "一季报",
    "q2_quarterly": "二季报",
    "q3_quarterly": "三季报",
    "q4_quarterly": "四季报",
}


def read_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    if path.stat().st_size == 0:
        return pd.DataFrame()
    try:
        return pd.read_csv(path, encoding="utf-8-sig")
    except EmptyDataError:
        return pd.DataFrame()
    except UnicodeDecodeError:
        try:
            return pd.read_csv(path, encoding="gbk")
        except EmptyDataError:
            return pd.DataFrame()


def read_series_csv(path: Path, value_col: str | None = None) -> pd.Series:
    df = read_csv(path)
    if df.empty:
        return pd.Series(dtype=float)
    date_col = df.columns[0]
    df[date_col] = pd.to_datetime(df[date_col], errors="coerce")
    df = df.dropna(subset=[date_col]).set_index(date_col).sort_index()
    if df.empty:
        return pd.Series(dtype=float)
    if value_col and value_col in df.columns:
        return pd.to_numeric(df[value_col], errors="coerce")
    return pd.to_numeric(df.iloc[:, 0], errors="coerce")


def read_pickle(path: Path) -> Any:
    if not path.exists():
        return None
    with path.open("rb") as file:
        return pickle.load(file)


def dated_files(directory: Path, prefix: str, suffix: str = ".csv") -> list[Path]:
    if not directory.exists():
        return []
    pattern = re.compile(rf"^{re.escape(prefix)}_(\d{{8}}){re.escape(suffix)}$")
    return sorted([p for p in directory.iterdir() if pattern.match(p.name)])


def file_date(path: Path) -> pd.Timestamp | None:
    match = re.search(r"(\d{8})", path.name)
    if not match:
        return None
    return pd.to_datetime(match.group(1), format="%Y%m%d", errors="coerce")


def normalize_metric_name(key: str) -> str:
    mapping = {
        "total_return": "累计收益",
        "annualized_return": "年化收益",
        "annualized_volatility": "年化波动",
        "max_drawdown": "最大回撤",
        "sharpe_ratio": "夏普比率",
        "calmar_ratio": "卡玛比率",
        "n_days": "样本天数",
        "n_years": "样本年数",
    }
    return mapping.get(str(key), METRIC_VALUE_LABELS.get(str(key), str(key)))


def load_fund_name_map() -> dict[str, str]:
    """Load the latest fund code/name mapping for display-only replacement."""
    project_root = Path(__file__).resolve().parents[2]
    candidates = _fund_registry_candidates(project_root)
    for path in candidates:
        registry = read_csv(path)
        if registry.empty or not {"ts_code", "fund_name"}.issubset(registry.columns):
            continue
        return _normalize_fund_name_map(dict(zip(registry["ts_code"].astype(str), registry["fund_name"].astype(str))))
    return {}


def fund_display_name(value, name_map: dict[str, str] | None = None):
    if pd.isna(value):
        return value
    text = str(value).strip()
    lookup = _normalize_fund_name_map(name_map) if name_map is not None else load_fund_name_map()
    return _lookup_fund_name(text, lookup) or value


def replace_code_only_fund_columns(df: pd.DataFrame, name_map: dict[str, str] | None = None) -> pd.DataFrame:
    """Replace a fund-code-only column with fund names, but keep code+name tables unchanged."""
    if df.empty:
        return df
    out = df.copy()
    if _has_fund_name_column(out):
        return out
    lookup = _normalize_fund_name_map(name_map) if name_map is not None else load_fund_name_map()
    if not lookup:
        return out

    for col in FUND_CODE_COLUMNS:
        if col in out.columns and _series_all_known_funds(out[col], lookup):
            out[col] = out[col].map(lambda value: fund_display_name(value, lookup))
            return out.rename(columns={col: "fund_name"})

    if "code" in out.columns and _series_all_known_funds(out["code"], lookup):
        out["code"] = out["code"].map(lambda value: fund_display_name(value, lookup))
        return out.rename(columns={"code": "fund_name"})

    if "entity_id" in out.columns:
        out["entity_id"] = out["entity_id"].map(lambda value: fund_display_name(value, lookup))
    return out


def rename_fund_code_columns(df: pd.DataFrame, name_map: dict[str, str] | None = None) -> pd.DataFrame:
    """Rename wide-form fund-code columns, such as weight history, to fund names."""
    if df.empty:
        return df
    lookup = _normalize_fund_name_map(name_map) if name_map is not None else load_fund_name_map()
    if not lookup:
        return df
    rename_map = {}
    for col in df.columns:
        name = _lookup_fund_name(str(col).strip(), lookup)
        if name and name != str(col):
            rename_map[col] = name
    if not rename_map:
        return df.copy()
    out = df.rename(columns=rename_map)
    out.columns = _deduplicate_columns([str(col) for col in out.columns])
    return out


def display_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    out = df.copy()
    out = replace_code_only_fund_columns(out)
    out = rename_fund_code_columns(out)
    if "factor" in out.columns:
        out["factor"] = out["factor"].map(lambda value: FACTOR_LABELS.get(str(value), value) if pd.notna(value) else value)
    if "metric" in out.columns:
        out["metric"] = out["metric"].map(lambda value: METRIC_VALUE_LABELS.get(str(value), value) if pd.notna(value) else value)
    for col in out.columns:
        if _is_text_column(out[col]):
            out[col] = out[col].map(_translate_value)
    for col in out.columns:
        if out[col].dtype == bool:
            out[col] = out[col].map({True: "有", False: "无"})
    out = out.rename(columns={col: COLUMN_LABELS.get(str(col), FACTOR_LABELS.get(str(col), str(col))) for col in out.columns})
    out.columns = _deduplicate_columns([str(col) for col in out.columns])
    return out


def _fund_registry_candidates(project_root: Path) -> list[Path]:
    candidates: list[Path] = []
    latest_path = project_root / "dashboard" / "run_artifacts" / "latest.json"
    try:
        if latest_path.exists():
            run_id = json.loads(latest_path.read_text(encoding="utf-8")).get("run_id")
            if run_id:
                candidates.append(project_root / "dashboard" / "run_artifacts" / str(run_id) / "stage1" / "fund_registry.csv")
    except Exception:
        pass
    candidates.append(project_root / "stage1" / "outputs" / "fund_registry.csv")
    return candidates


def _normalize_fund_name_map(name_map: dict[str, str] | None) -> dict[str, str]:
    if not name_map:
        return {}
    normalized: dict[str, str] = {}
    for raw_code, raw_name in name_map.items():
        if raw_code is None or raw_name is None or pd.isna(raw_code) or pd.isna(raw_name):
            continue
        code = str(raw_code).strip()
        name = str(raw_name).strip()
        if not code or not name:
            continue
        normalized[code] = name
        if code.endswith(".OF"):
            normalized[code[:-3]] = name
        elif FUND_CODE_PATTERN.match(code):
            normalized[f"{code}.OF"] = name
    return normalized


def _lookup_fund_name(code: str, name_map: dict[str, str]) -> str | None:
    if not code:
        return None
    if code in name_map:
        return name_map[code]
    if code.endswith(".OF"):
        return name_map.get(code[:-3])
    return name_map.get(f"{code}.OF")


def _has_fund_name_column(df: pd.DataFrame) -> bool:
    return any(col in df.columns for col in FUND_NAME_COLUMNS)


def _series_all_known_funds(series: pd.Series, name_map: dict[str, str]) -> bool:
    values = series.dropna().astype(str).map(str.strip)
    values = values[values != ""]
    if values.empty:
        return False
    return all(_lookup_fund_name(value, name_map) is not None for value in values)


def _deduplicate_columns(columns: list[str]) -> list[str]:
    counts: dict[str, int] = {}
    result = []
    for col in columns:
        counts[col] = counts.get(col, 0) + 1
        result.append(col if counts[col] == 1 else f"{col}({counts[col]})")
    return result


def _translate_value(value):
    if pd.isna(value):
        return value
    if isinstance(value, bool):
        return "有" if value else "无"
    text = str(value)
    if text in VALUE_LABELS:
        return VALUE_LABELS[text]
    if text in METRIC_VALUE_LABELS:
        return METRIC_VALUE_LABELS[text]
    for prefix, translated in TEXT_VALUE_LABELS.items():
        if text.startswith(prefix):
            return text.replace(prefix, translated, 1)
    return value


def _is_text_column(series: pd.Series) -> bool:
    dtype = series.dtype
    return bool(is_object_dtype(dtype) or is_string_dtype(dtype) or isinstance(dtype, pd.CategoricalDtype))


def clean_industry_name(value: str) -> str:
    text = str(value)
    return text[4:] if text.startswith("ind_") else text


def load_index_nav(index_file: Path) -> pd.Series:
    df = read_csv(index_file)
    if df.empty or "trade_date" not in df.columns or "close" not in df.columns:
        return pd.Series(dtype=float)
    df["trade_date"] = pd.to_datetime(df["trade_date"], format="%Y%m%d", errors="coerce")
    df = df.dropna(subset=["trade_date"]).sort_values("trade_date")
    nav = pd.to_numeric(df["close"], errors="coerce")
    nav.index = df["trade_date"]
    nav = nav.dropna()
    return nav / nav.iloc[0] if not nav.empty else nav


def resolve_fund_nav_file(nav_dir: Path, code: str) -> Path | None:
    candidates = [nav_dir / f"{code}.csv"]
    if code.endswith(".OF"):
        candidates.append(nav_dir / f"{code[:-3]}.csv")
    else:
        candidates.append(nav_dir / f"{code}.OF.csv")
    for path in candidates:
        if path.exists():
            return path
    return None


def load_fund_nav(nav_file: Path | None) -> pd.Series:
    if nav_file is None:
        return pd.Series(dtype=float)
    df = read_csv(nav_file)
    if df.empty or "nav_date" not in df.columns:
        return pd.Series(dtype=float)
    value_col = "adj_nav" if "adj_nav" in df.columns else "accum_nav" if "accum_nav" in df.columns else "unit_nav"
    if value_col not in df.columns:
        return pd.Series(dtype=float)
    df["nav_date"] = pd.to_datetime(df["nav_date"], format="%Y%m%d", errors="coerce")
    df = df.dropna(subset=["nav_date"]).sort_values("nav_date")
    nav = pd.to_numeric(df[value_col], errors="coerce")
    nav.index = df["nav_date"]
    nav = nav.dropna()
    return nav / nav.iloc[0] if not nav.empty else nav
