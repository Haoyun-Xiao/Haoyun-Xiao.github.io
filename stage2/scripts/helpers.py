# -*- coding: utf-8 -*-
# helpers.py — Stage 2 共享工具函数
# 【组合配置2.0_第二阶段框架专属】

import sys
import os
import logging
from pathlib import Path
from typing import Optional, Dict, List

import numpy as np
import pandas as pd
import yaml

logger = logging.getLogger(__name__)

# ====== 项目路径常量 ======
SCRIPT_DIR = Path(__file__).resolve().parent
STAGE2_DIR = SCRIPT_DIR.parent
OUTPUT_DIR = STAGE2_DIR / 'outputs'

# ====== 确保可导入 shared 模块 ======
_PROJECT_ROOT = STAGE2_DIR.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


# ------------------------------------------------------------------
# 配置
# ------------------------------------------------------------------

def load_config() -> dict:
    """加载 stage2/config.yaml"""
    config_path = STAGE2_DIR / 'config.yaml'
    with open(config_path, 'r', encoding='utf-8') as f:
        return yaml.safe_load(f)


def resolve_path(rel_path: str) -> Path:
    """
    将 config.yaml 中的相对路径解析为绝对 Path。
    相对路径基于 STAGE2_DIR（即 stage2/）解析。
    """
    p = (STAGE2_DIR / rel_path).resolve()
    if p.exists():
        return p
    # 尝试直接作为绝对路径
    p2 = Path(rel_path)
    if p2.is_absolute() and p2.exists():
        return p2
    # 即使不存在也返回解析后的路径（后续步骤报错更清晰）
    return p


# ------------------------------------------------------------------
# CSV 读取
# ------------------------------------------------------------------

def read_csv_robust(filepath, encodings: list = None) -> pd.DataFrame:
    """多编码尝试读取 CSV"""
    if encodings is None:
        encodings = ['utf-8-sig', 'utf-8', 'gbk', 'gb2312', 'gb18030', 'latin1']
    for enc in encodings:
        try:
            return pd.read_csv(filepath, encoding=enc)
        except (UnicodeDecodeError, UnicodeError):
            continue
    raise ValueError(f"Cannot decode {filepath} with any encoding: {encodings}")


# ------------------------------------------------------------------
# 基金净值与收益率
# ------------------------------------------------------------------

def load_fund_nav_series(ts_code: str, nav_dir: str = None) -> pd.Series:
    """
    加载单只基金的复权净值序列。

    Parameters
    ----------
    ts_code : str
        基金代码，如 '006009.OF'
    nav_dir : str or Path, optional
        净值 CSV 所在目录。默认使用 config 中的 fund_nav_dir。

    Returns
    -------
    pd.Series
        复权净值 (adj_nav)，index 为日期 (DatetimeIndex)。
    """
    if nav_dir is None:
        cfg = load_config()
        nav_dir = resolve_path(cfg['paths']['fund_nav_dir'])

    nav_dir = Path(nav_dir)

    # 尝试带 .OF 后缀 / 不带后缀两种文件名
    candidates = [
        nav_dir / f'{ts_code}.csv',
        nav_dir / f'{ts_code.replace(".OF", "").replace(".of", "")}.csv',
    ]

    filepath = None
    for c in candidates:
        if c.exists():
            filepath = c
            break
    if filepath is None:
        raise FileNotFoundError(
            f"Cannot find NAV file for {ts_code} in {nav_dir}"
        )

    cfg = load_config()
    encoding = cfg.get('encodings', {}).get('fund_nav', 'utf-8-sig')
    df = read_csv_robust(str(filepath), encodings=[encoding])

    # 标准化列名
    df.columns = [c.strip().lower() for c in df.columns]

    # 解析日期
    date_col = 'nav_date' if 'nav_date' in df.columns else df.columns[0]
    df[date_col] = pd.to_datetime(df[date_col], format='%Y%m%d', errors='coerce')
    df = df.dropna(subset=[date_col]).set_index(date_col).sort_index()
    # 去重：同一天可能有多条记录，保留最后一条
    df = df[~df.index.duplicated(keep='last')]

    if 'adj_nav' not in df.columns:
        raise KeyError(f"'adj_nav' column not found in {filepath}. Columns: {list(df.columns)}")

    series = df['adj_nav'].astype(float)
    series.name = ts_code
    return series


def compute_fund_returns(
    ts_codes: List[str],
    nav_dir: str = None,
    frequency: str = 'daily',
    lookback_years: int = 2,
) -> pd.DataFrame:
    """
    批量计算多只基金的收益率 DataFrame。

    Parameters
    ----------
    ts_codes : list[str]
        基金代码列表。
    nav_dir : str or Path, optional
        净值目录。
    frequency : str
        'daily' 或 'weekly'。
    lookback_years : int
        回溯年数。

    Returns
    -------
    pd.DataFrame
        columns = ts_codes, index = DatetimeIndex, values = 日/周收益率。
    """
    if nav_dir is None:
        cfg = load_config()
        nav_dir = resolve_path(cfg['paths']['fund_nav_dir'])

    returns_dict = {}
    cutoff = pd.Timestamp.now() - pd.DateOffset(years=lookback_years)

    for code in ts_codes:
        try:
            nav = load_fund_nav_series(code, nav_dir=nav_dir)
            nav = nav[nav.index >= cutoff]
            if len(nav) < 2:
                logger.warning(f"{code}: insufficient NAV data after cutoff ({len(nav)} rows)")
                continue
            ret = nav.pct_change().iloc[1:]  # 丢弃第一个 NaN
            if frequency == 'weekly':
                ret = ret.resample('W-FRI').apply(lambda x: (1 + x).prod() - 1)
            returns_dict[code] = ret
        except Exception as e:
            logger.warning(f"{code}: failed to compute returns — {e}")

    if not returns_dict:
        return pd.DataFrame()

    returns_df = pd.DataFrame(returns_dict)
    returns_df = returns_df.dropna(how='all').sort_index()
    return returns_df


# ------------------------------------------------------------------
# 协方差估计 — Ledoit-Wolf 收缩
# ------------------------------------------------------------------

def ledoit_wolf_shrinkage(returns_df: pd.DataFrame) -> pd.DataFrame:
    """
    计算 Ledoit-Wolf 收缩协方差矩阵。

    优先使用 sklearn.covariance.LedoitWolf；若 sklearn 不可用，
    则手动实现 Oracle Approximating Shrinkage (OAS) 方法。

    Parameters
    ----------
    returns_df : pd.DataFrame
        T x N 收益率矩阵（columns = 资产，index = 日期）。

    Returns
    -------
    pd.DataFrame
        N x N 收缩协方差矩阵，columns & index = 资产代码。
    """
    X = returns_df.dropna().values
    n_samples, n_features = X.shape

    if n_samples < 2 or n_features < 1:
        raise ValueError(
            f"Insufficient data for covariance estimation: "
            f"T={n_samples}, N={n_features}"
        )

    # ---- 尝试 sklearn ----
    try:
        from sklearn.covariance import LedoitWolf
        lw = LedoitWolf().fit(X)
        cov = lw.covariance_
        logger.info(
            f"Ledoit-Wolf (sklearn): shrinkage={lw.shrinkage_:.4f}, "
            f"shape={cov.shape}"
        )
        return pd.DataFrame(
            cov,
            index=returns_df.columns,
            columns=returns_df.columns,
        )
    except ImportError:
        logger.info("sklearn not available, using manual Ledoit-Wolf implementation")
    except Exception as e:
        logger.warning(f"sklearn LedoitWolf failed ({e}), falling back to manual")

    # ---- 手动实现 Oracle Approximating Shrinkage (OAS) ----
    return _ledoit_wolf_manual(X, returns_df.columns)


def _ledoit_wolf_manual(X: np.ndarray, asset_names) -> pd.DataFrame:
    """
    手动 Ledoit-Wolf 收缩估计 (Oracle Approximating Shrinkage)。

    参考: Ledoit & Wolf (2004), "A well-conditioned estimator for
    large-dimensional covariance matrices".
    """
    T, N = X.shape
    mean = X.mean(axis=0)
    X_c = X - mean  # centered

    # 样本协方差
    S = (X_c.T @ X_c) / T

    # 收缩目标: 对角矩阵（只保留方差）
    target = np.diag(np.diag(S))

    # 计算 Phi_hat（非对角元素的渐近方差估计）
    # sum of squared off-diagonal entries of S
    sum_sq_off = np.sum(S ** 2) - np.sum(np.diag(S) ** 2)

    # pi_hat: asymptotic variance of vec(S)
    # = 1/T^2 * sum_t || x_t x_t' - S ||_F^2
    Y = X_c.T @ X_c / T  # = S  (recentered)
    phi_mat = np.zeros_like(S)
    for t in range(T):
        xt = X_c[t:t + 1, :]  # (1, N)
        outer = xt.T @ xt  # (N, N)
        phi_mat += (outer - S) ** 2
    phi_mat /= T ** 2
    pi = np.sum(phi_mat)

    # rho: sum of pi for diagonal only (target is diagonal, so only
    # diagonal estimation errors matter for shrinkage)
    rho = np.sum(np.diag(phi_mat))

    # gamma = || S - target ||_F^2
    gamma = np.sum((S - target) ** 2)

    # Optimal shrinkage intensity (Ledoit & Wolf 2004, Eq. 14)
    if gamma == 0:
        delta = 0.0
    else:
        kappa = (pi - rho) / gamma
        delta = max(0.0, min(1.0, kappa))

    shrunk_cov = delta * target + (1 - delta) * S

    logger.info(
        f"Ledoit-Wolf (manual): shrinkage={delta:.4f}, shape={shrunk_cov.shape}"
    )

    return pd.DataFrame(
        shrunk_cov,
        index=asset_names,
        columns=asset_names,
    )


# ------------------------------------------------------------------
# 年化统计
# ------------------------------------------------------------------

def annualize_stats(daily_returns: pd.Series, risk_free_rate: float = 0.0) -> Dict[str, float]:
    """
    从日收益率计算年化统计指标。

    Parameters
    ----------
    daily_returns : pd.Series
        日收益率序列。
    risk_free_rate : float
        年化无风险利率（用于 Sharpe 计算）。

    Returns
    -------
    dict
        keys: annual_return, annual_volatility, sharpe_ratio
    """
    daily_rf = risk_free_rate / 252
    excess = daily_returns - daily_rf

    n = len(daily_returns.dropna())
    if n < 2:
        return {
            'annual_return': np.nan,
            'annual_volatility': np.nan,
            'sharpe_ratio': np.nan,
        }

    # 年化收益率 — 复利公式
    cumulative = (1 + daily_returns.dropna()).prod()
    n_years = n / 252
    ann_ret = cumulative ** (1 / n_years) - 1 if n_years > 0 else np.nan

    # 年化波动率
    ann_vol = daily_returns.std() * np.sqrt(252)

    # Sharpe
    if ann_vol > 0:
        sharpe = (ann_ret - risk_free_rate) / ann_vol
    else:
        sharpe = np.nan

    return {
        'annual_return': round(ann_ret, 6),
        'annual_volatility': round(ann_vol, 6),
        'sharpe_ratio': round(sharpe, 4),
    }
