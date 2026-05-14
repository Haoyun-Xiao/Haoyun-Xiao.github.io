# -*- coding: utf-8 -*-
# helpers.py — 共享工具函数

import pandas as pd
import numpy as np
from pathlib import Path
from typing import Optional, Tuple
import logging
import os
import glob as globmod
import yaml

# ====== 项目路径常量 ======
SCRIPT_DIR = Path(__file__).resolve().parent
STAGE1_DIR = SCRIPT_DIR.parent
OUTPUT_DIR = STAGE1_DIR / 'outputs'


def load_config() -> dict:
    """加载 stage1/config.yaml"""
    with open(STAGE1_DIR / 'config.yaml', 'r', encoding='utf-8') as f:
        return yaml.safe_load(f)

logger = logging.getLogger(__name__)


def read_csv_robust(filepath: str, encodings: list = None) -> pd.DataFrame:
    """多编码尝试读取 CSV"""
    if encodings is None:
        encodings = ['utf-8-sig', 'utf-8', 'gbk', 'gb2312', 'gb18030', 'latin1']
    for enc in encodings:
        try:
            df = pd.read_csv(filepath, encoding=enc)
            return df
        except (UnicodeDecodeError, UnicodeError):
            continue
    raise ValueError(f"Cannot decode {filepath} with any encoding: {encodings}")


def resolve_path(data_root: str, rel_path: str) -> Path:
    """将配置中的相对路径解析为绝对 Path"""
    root = Path(data_root)
    p = root / rel_path
    if p.exists():
        return p
    # 如果相对路径直接存在
    p2 = Path(rel_path)
    if p2.exists():
        return p2
    return p


def find_file_by_pattern(base_dir: str, patterns: list) -> Optional[str]:
    """在目录中按模式查找文件，解决中文路径终端编码问题"""
    base = Path(base_dir)
    for pattern in patterns:
        matches = sorted(base.glob(pattern))
        if matches:
            return str(matches[0])
    return None


def find_pool_csv(data_root: str) -> str:
    """查找基金池CSV文件"""
    base = Path(data_root).parent if Path(data_root).name == 'Data' else Path(data_root)
    patterns = ['*配置池*', '*重点*', '*基金池*']
    for pattern in patterns:
        matches = list(base.glob(pattern))
        if matches:
            return str(matches[0])
    raise FileNotFoundError("Cannot find fund pool CSV")


def percentile_score(values: pd.Series, score_range: Tuple[float, float] = (40, 100),
                     reverse: bool = False, min_n: int = 3) -> pd.Series:
    """
    将值映射到百分位分数。
    reverse=True 时，值越小分越高（用于集中度等指标）。
    """
    if len(values.dropna()) < min_n:
        return pd.Series(50.0, index=values.index)

    ranked = values.rank(pct=True, ascending=not reverse)
    lo, hi = score_range
    return lo + ranked * (hi - lo)


def clip_score(score: pd.Series, score_range: Tuple[float, float] = None) -> pd.Series:
    """裁剪分数到指定范围"""
    if score_range is not None:
        score = score.clip(*score_range)
    return score


def annualize_return(daily_returns: pd.Series, periods: int = 252) -> float:
    """年化收益率"""
    if len(daily_returns) == 0:
        return np.nan
    cumulative = (1 + daily_returns).prod()
    n_years = len(daily_returns) / periods
    return cumulative ** (1 / n_years) - 1 if n_years > 0 else np.nan


def annualize_volatility(daily_returns: pd.Series, periods: int = 252) -> float:
    """年化波动率"""
    if len(daily_returns) < 2:
        return np.nan
    return daily_returns.std() * np.sqrt(periods)


def information_ratio(daily_returns: pd.Series, daily_benchmark: pd.Series = None) -> float:
    """年化信息比率"""
    if daily_benchmark is not None:
        excess = daily_returns - daily_benchmark
    else:
        excess = daily_returns
    if len(excess) < 2 or excess.std() == 0:
        return np.nan
    return (excess.mean() / excess.std()) * np.sqrt(252)


def compute_daily_return(nav: pd.Series) -> pd.Series:
    """从净值序列计算日收益率"""
    return nav.pct_change()


def align_dates(df1: pd.DataFrame, df2: pd.DataFrame,
                date_col1: str, date_col2: str,
                direction: str = 'forward') -> pd.DataFrame:
    """
    对齐两个 DataFrame 的日期。
    direction: 'forward' = df1 日期向前找 df2 最近日期
    """
    merged = df1.merge(df2, left_on=date_col1, right_on=date_col2,
                       how='left', suffixes=('', '_right'))
    if direction == 'forward':
        for col in df2.columns:
            if col not in [date_col2, date_col1]:
                if col in merged.columns:
                    merged[col] = merged[col].ffill()
    return merged


def load_parquet_safe(path: str, **kwargs) -> pd.DataFrame:
    """安全加载 parquet 文件"""
    try:
        return pd.read_parquet(path, **kwargs)
    except Exception as e:
        logger.warning(f"Failed to load {path}: {e}")
        return pd.DataFrame()


def clean_column_names(df: pd.DataFrame) -> pd.DataFrame:
    """清洗列名：去除换行符、首尾空格"""
    df.columns = [c.replace('\n', '').replace('\r', '').strip() for c in df.columns]
    return df


def match_fund_code_from_portfolio(fund_code: str, portfolio_dir: str) -> Optional[str]:
    """
    基金 ts_code 格式为 XXXXXX.OF，portfolio 文件名为 XXXXXX.csv (无 .OF)
    返回 portfolio 文件路径，若不存在返回 None
    """
    base_code = fund_code.replace('.OF', '').replace('.of', '')
    filepath = os.path.join(portfolio_dir, f'{base_code}.csv')
    if os.path.exists(filepath):
        return filepath
    # 也尝试带 .OF 的格式
    filepath2 = os.path.join(portfolio_dir, f'{fund_code}.csv')
    if os.path.exists(filepath2):
        return filepath2
    return None


def match_fund_code_from_nav(fund_code: str, nav_dir: str) -> Optional[str]:
    """基金 ts_code 格式为 XXXXXX.OF，NAV 文件名可能为 XXXXXX.csv 或 XXXXXX.OF.csv"""
    # 先试带 .OF
    filepath = os.path.join(nav_dir, f'{fund_code}.csv')
    if os.path.exists(filepath):
        return filepath
    # 再试不带 .OF
    base_code = fund_code.replace('.OF', '').replace('.of', '')
    filepath2 = os.path.join(nav_dir, f'{base_code}.csv')
    if os.path.exists(filepath2):
        return filepath2
    return None


