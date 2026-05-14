# -*- coding: utf-8 -*-
"""
step4_optimization_inputs.py — 准备组合优化的三件套输入
========================================================
    E : 期望 Alpha 向量（基于 Stage 1 综合得分 → quantile 分组映射）
    X : 风险因子暴露矩阵（基于 Stage 1 因子画像 + 行业画像，取最新期）
    Σ : 协方差矩阵（基金净值日收益率，Ledoit-Wolf 收缩估计）

额外输出：
    benchmark : 基准（沪深 300）的因子暴露 & 行业分布

运行方式：
    python step4_optimization_inputs.py
"""

import sys
import os
import pickle
import logging
from pathlib import Path
from datetime import datetime

import numpy as np
import pandas as pd

# ====== 确保 stage2/scripts/ 及项目根目录在 sys.path ======
SCRIPT_DIR = Path(__file__).resolve().parent
STAGE2_DIR = SCRIPT_DIR.parent
PROJECT_ROOT = STAGE2_DIR.parent

for p in [str(SCRIPT_DIR), str(STAGE2_DIR), str(PROJECT_ROOT)]:
    if p not in sys.path:
        sys.path.insert(0, p)

# ====== 本模块 / helpers / shared ======
from helpers import (
    load_config,
    resolve_path,
    OUTPUT_DIR,
    STAGE2_DIR as _STAGE2_DIR,
    read_csv_robust,
    load_fund_nav_series,
    ledoit_wolf_shrinkage,
)
from shared.constants import (
    STAGE1_OUTPUTS_DIR,
    FINAL_RANKINGS_CSV,
    FACTOR_PORTRAITS_PKL,
    INDUSTRY_PORTRAITS_PKL,
    FUND_REGISTRY_CSV,
    CNE5_DIR,
    CNE5_TO_SHORT,
    INDEX_WEIGHT_DIR,
    SW_INDUSTRY_MEMBERS_DIR,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


# ======================================================================
# 1. Alpha 向量
# ======================================================================

def _sigmoid(x: np.ndarray) -> np.ndarray:
    """数值稳定的 sigmoid。"""
    return np.where(x >= 0, 1 / (1 + np.exp(-x)), np.exp(x) / (1 + np.exp(x)))


def _detect_privilege_tags(
    rankings: pd.DataFrame,
    dimension_scores_path: Path,
    privilege_cfg: dict,
) -> pd.Series:
    """
    特权标签检测：若基金在指定子维度的 raw 值突破极端阈值，
    直接赋予特权 alpha，跳过总分映射。

    Returns
    -------
    pd.Series
        index = ts_code, values = privilege_alpha 或 NaN
    """
    if not privilege_cfg.get("enabled", False):
        return pd.Series(dtype=float)

    sub_dims = privilege_cfg.get("sub_dimensions", [])
    extreme_threshold = privilege_cfg.get("extreme_threshold", 95.0)
    privilege_alpha = privilege_cfg.get("privilege_alpha", 0.05)

    if not sub_dims or not dimension_scores_path.exists():
        return pd.Series(dtype=float)

    dim_df = read_csv_robust(str(dimension_scores_path))
    # 只保留在 rankings 中的基金
    dim_df = dim_df[dim_df["ts_code"].isin(rankings["ts_code"])].copy()

    available_cols = [c for c in sub_dims if c in dim_df.columns]
    if not available_cols:
        logger.warning("特权检测: 指定的子维度列 %s 在 dimension_scores 中不存在", sub_dims)
        return pd.Series(dtype=float)

    # 对每个指定子维度，检查是否突破阈值
    mask = pd.Series(False, index=dim_df.index)
    for col in available_cols:
        # 跳过空值
        col_vals = pd.to_numeric(dim_df[col], errors="coerce")
        mask |= col_vals > extreme_threshold

    privileged = dim_df.loc[mask, "ts_code"].unique()
    if len(privileged) > 0:
        logger.info(
            "特权标签检测: %d 只基金突破阈值 %s > %.2f → 直接赋予 E=%.4f",
            len(privileged), available_cols, extreme_threshold, privilege_alpha,
        )
        for code in privileged:
            name = rankings.loc[rankings["ts_code"] == code, "fund_name"]
            name = name.iloc[0] if not name.empty else code
            logger.info("  [PRIVILEGE] %s (%s)", name, code)

    return pd.Series(
        data=[privilege_alpha] * len(privileged),
        index=privileged,
        name="alpha_annual",
    )


def load_alpha_vector(
    fund_info: pd.DataFrame,
    config: dict,
    as_of_date: pd.Timestamp = None,
    strict_mode: bool = False,
) -> pd.Series:
    """
    根据 Stage 1 综合得分映射为年化 Alpha。

    支持三种模式（按优先级）：
    1. privilege_tag_detection : 子维度 raw 突破极端阈值 → 直接赋予特权 alpha
    2. method = "zscore"       : Z-score + sigmoid 非线性映射
    3. method = "quantile_group": 分位数分组映射（保留兼容）

    Parameters
    ----------
    fund_info : pd.DataFrame
        必须包含 ts_code 列（由 main 中过滤 fund_registry 得到）。
    config : dict
        stage2/config.yaml 字典，需含 alpha_mapping 节。
    as_of_date : pd.Timestamp, optional
        时序截断日期。若指定，读取 `final_rankings_YYYYMMDD.csv`。
    strict_mode : bool
        若为 True，历史截面文件不存在时直接抛异常（禁止静默回退到最新文件）。
        滚动回测必须设为 True，防止前视偏差。

    Returns
    -------
    pd.Series
        index = ts_code, values = 年化 alpha (float)
    """
    mapping_cfg = config["alpha_mapping"]
    method = mapping_cfg.get("method", "quantile_group")

    # 读取 final_rankings（支持历史截面）
    stage1_out = resolve_path(config["paths"]["stage1_outputs"])
    if as_of_date is not None:
        date_suffix = as_of_date.strftime("%Y%m%d")
        rankings_path = stage1_out / f"final_rankings_{date_suffix}.csv"
        if not rankings_path.exists():
            if strict_mode:
                raise FileNotFoundError(
                    f"历史排名文件不存在: {rankings_path}。"
                    f"滚动回测要求每个调仓日都有预先生成的 Stage 1 截面快照。"
                    f"请先运行 Stage 1 历史截面预跑，或关闭 strict_mode（不推荐）。"
                )
            logger.warning(
                "历史排名文件不存在: %s，回退到默认 %s",
                rankings_path, FINAL_RANKINGS_CSV,
            )
            rankings_path = stage1_out / FINAL_RANKINGS_CSV
    else:
        rankings_path = stage1_out / FINAL_RANKINGS_CSV
    logger.info(f"读取综合排名: {rankings_path}")
    rankings = read_csv_robust(str(rankings_path))

    # 只保留基金池内的基金
    selected_codes = set(fund_info["ts_code"])
    rankings = rankings[rankings["ts_code"].isin(selected_codes)].copy()
    logger.info(f"基金池匹配到 {len(rankings)} 只基金（共需 {len(selected_codes)} 只）")

    if rankings.empty:
        raise ValueError("基金池中的基金在 final_rankings.csv 里无匹配，请检查 fund_pool 配置")

    # ---------- 1. 特权标签检测 ----------
    privilege_cfg = mapping_cfg.get("privilege_tag_detection", {})
    dim_scores_path = stage1_out / "dimension_scores.csv"
    privilege_alpha = _detect_privilege_tags(rankings, dim_scores_path, privilege_cfg)

    # 特权基金从后续映射中排除
    if not privilege_alpha.empty:
        normal_mask = ~rankings["ts_code"].isin(privilege_alpha.index)
        rankings_normal = rankings[normal_mask].copy()
    else:
        rankings_normal = rankings.copy()

    # ---------- 2. 正常基金映射 ----------
    if rankings_normal.empty:
        # 全部特权
        alpha_series = privilege_alpha.reindex(rankings["ts_code"])
        alpha_series.name = "alpha_annual"
        logger.info(f"Alpha 向量 (全部特权):\n{alpha_series.to_string()}")
        return alpha_series

    if method == "quantile_group":
        top_pct = mapping_cfg.get("top_pct", 0.25)
        top_alpha = mapping_cfg.get("top_alpha", 0.03)
        mid_alpha = mapping_cfg.get("mid_alpha", 0.015)
        bottom_alpha = mapping_cfg.get("bottom_alpha", 0.0)

        n = len(rankings_normal)
        rankings_normal = rankings_normal.sort_values(
            "composite_score", ascending=False
        ).reset_index(drop=True)
        n_top = max(1, int(np.ceil(n * top_pct)))

        alphas = []
        for i in range(n):
            if i < n_top:
                alphas.append(top_alpha)
            else:
                alphas.append(mid_alpha)
        rankings_normal["alpha_annual"] = alphas

    elif method == "linear":
        linear_cfg = mapping_cfg.get("linear", {})
        intercept = float(linear_cfg.get("intercept", 0.04))
        slope = float(linear_cfg.get("slope", 0.11))
        score_min = float(linear_cfg.get("score_min", 0))
        score_max = float(linear_cfg.get("score_max", 100))

        scores = rankings_normal["composite_score"].astype(float)
        # 线性映射: E = intercept + slope * (score - score_min) / (score_max - score_min)
        normalized = (scores - score_min) / (score_max - score_min)
        normalized = normalized.clip(0, 1)
        alphas = intercept + slope * normalized
        rankings_normal["alpha_annual"] = alphas

        logger.info(
            "线性映射: intercept=%.4f, slope=%.4f, score_range=[%.1f, %.1f], "
            "alpha_range=[%.4f, %.4f]",
            intercept, slope, score_min, score_max,
            alphas.min(), alphas.max(),
        )

    elif method == "zscore":
        zscore_cfg = mapping_cfg.get("zscore", {})
        sigma_scale = zscore_cfg.get("sigma_scale", 1.0)
        min_alpha = zscore_cfg.get("min_alpha", 0.0)
        max_alpha = zscore_cfg.get("max_alpha", 0.03)

        scores = rankings_normal["composite_score"].astype(float)
        mean_s = scores.mean()
        std_s = scores.std(ddof=1)
        if std_s < 1e-12:
            # 分数全部相同，均匀映射到 midpoint
            rankings_normal["alpha_annual"] = (min_alpha + max_alpha) / 2.0
        else:
            z = (scores - mean_s) / std_s
            # sigmoid 非线性映射 → [0, 1]
            nonlinear = _sigmoid(z.values * sigma_scale)
            # 线性缩放到 [min_alpha, max_alpha]
            alphas = min_alpha + (max_alpha - min_alpha) * nonlinear
            rankings_normal["alpha_annual"] = alphas

        logger.info(
            "Z-score 映射: mean=%.3f, std=%.3f, scale=%.2f, "
            "alpha_range=[%.4f, %.4f]",
            mean_s, std_s, sigma_scale,
            rankings_normal["alpha_annual"].min(),
            rankings_normal["alpha_annual"].max(),
        )

    else:
        raise ValueError(f"不支持的 alpha_mapping.method: {method}")

    # ---------- 3. 合并特权 + 正常 ----------
    normal_alpha = rankings_normal.set_index("ts_code")["alpha_annual"]
    # 先以 normal_alpha 为基底，再覆盖特权标签（避免 empty concat warning）
    alpha_series = normal_alpha.reindex(rankings["ts_code"])
    if not privilege_alpha.empty:
        alpha_series.update(privilege_alpha)
    alpha_series.name = "alpha_annual"

    logger.info(f"Alpha 向量 (年化):\n{alpha_series.to_string()}")
    return alpha_series


def _select_latest_portrait_row(
    df: pd.DataFrame,
    as_of_date: pd.Timestamp,
    columns: list,
) -> pd.Series:
    """
    从基金的 portrait DataFrame 中提取截至 as_of_date 的最新已披露报告行。

    规则：
    1. end_date <= as_of_date（报告期不晚于调仓日）
    2. ann_date <= as_of_date（已披露，避免未来函数）
    3. 同一 end_date 下，优先保留完整持仓（semi_annual > annual > quarterly）
    """
    if df.empty:
        return None

    df_work = df.reset_index()

    # 确保日期列为 datetime
    for col in ["end_date", "ann_date"]:
        if col in df_work.columns:
            df_work[col] = pd.to_datetime(df_work[col], errors="coerce")

    if as_of_date is not None:
        as_of_date = pd.Timestamp(as_of_date)
        # 过滤报告期与披露期均不晚于 as_of_date
        df_work = df_work[df_work["end_date"] <= as_of_date]
        if "ann_date" in df_work.columns:
            df_work = df_work[df_work["ann_date"] <= as_of_date]

    if df_work.empty:
        return None

    # 对同一 end_date，优先保留完整持仓报告
    type_priority = {
        "semi_annual": 0,
        "annual": 1,
        "q2_quarterly": 2,
        "q4_quarterly": 3,
        "q3_quarterly": 4,
        "q1_quarterly": 5,
    }
    df_work["_priority"] = df_work["report_type"].map(
        lambda x: type_priority.get(x, 9)
    )
    df_work = df_work.sort_values("_priority")
    df_work = df_work.drop_duplicates(subset="end_date", keep="first")
    df_work = df_work.drop(columns=["_priority", "report_type"])
    df_work = df_work.set_index("end_date").sort_index()

    latest_date = df_work.index.max()
    row = df_work.loc[latest_date]
    return row[columns] if all(c in row.index for c in columns) else row


# ======================================================================
# 2. 因子暴露矩阵 X
# ======================================================================

def load_factor_exposure_matrix(
    fund_info: pd.DataFrame,
    stage1_outputs_dir: Path,
    as_of_date: pd.Timestamp = None,
) -> dict:
    """
    从 Stage 1 的 factor_portraits.pkl / industry_portraits.pkl 中提取
    每只基金最新期的因子暴露和行业分布，构建矩阵。

    Parameters
    ----------
    fund_info : pd.DataFrame
        必须包含 ts_code 列。
    stage1_outputs_dir : Path
        Stage 1 输出目录。
    as_of_date : pd.Timestamp, optional
        时序截断日期。若指定，读取 `factor_portraits_YYYYMMDD.pkl`。

    Returns
    -------
    dict
        {
            "factor_exposure": pd.DataFrame  (N_funds x 10_factors),
            "industry_exposure": pd.DataFrame  (N_funds x K_industries),
        }
    """
    selected_codes = set(fund_info["ts_code"])

    # ---- 因子暴露 ----
    # factor_portraits.pkl 包含全历史数据，_select_latest_portrait_row 会自动截断，
    # 因此不需要为每个日期生成独立文件，as_of_date 时回退到默认文件即可。
    if as_of_date is not None:
        date_suffix = as_of_date.strftime("%Y%m%d")
        fp_path = stage1_outputs_dir / f"factor_portraits_{date_suffix}.pkl"
        if not fp_path.exists():
            logger.info(
                "历史因子画像不存在: %s，回退到全历史默认 %s",
                fp_path, FACTOR_PORTRAITS_PKL,
            )
            fp_path = stage1_outputs_dir / FACTOR_PORTRAITS_PKL
    else:
        fp_path = stage1_outputs_dir / FACTOR_PORTRAITS_PKL
    if not fp_path.exists():
        raise FileNotFoundError(f"因子画像不存在: {fp_path}")
    logger.info(f"加载因子画像: {fp_path}")
    with open(fp_path, "rb") as f:
        factor_portraits = pickle.load(f)

    # CNE5 十因子列
    cne5_factors = list(CNE5_TO_SHORT.values())

    factor_rows = {}
    for code in selected_codes:
        if code not in factor_portraits:
            logger.warning(f"  {code}: 在 factor_portraits 中未找到，跳过")
            continue
        df = factor_portraits[code]
        row = _select_latest_portrait_row(df, as_of_date, cne5_factors)
        if row is None:
            logger.warning(f"  {code}: as_of_date={as_of_date} 无可用画像")
            continue
        factor_rows[code] = row

    factor_exposure = pd.DataFrame(factor_rows).T
    factor_exposure.index.name = "ts_code"
    logger.info(
        f"因子暴露矩阵: {factor_exposure.shape[0]} 只基金 x "
        f"{factor_exposure.shape[1]} 个因子"
    )

    # ---- 行业分布 ----
    # industry_portraits.pkl 同样包含全历史数据，不需要独立历史截面文件。
    if as_of_date is not None:
        date_suffix = as_of_date.strftime("%Y%m%d")
        ip_path = stage1_outputs_dir / f"industry_portraits_{date_suffix}.pkl"
        if not ip_path.exists():
            logger.info(
                "历史行业画像不存在: %s，回退到全历史默认 %s",
                ip_path, INDUSTRY_PORTRAITS_PKL,
            )
            ip_path = stage1_outputs_dir / INDUSTRY_PORTRAITS_PKL
    else:
        ip_path = stage1_outputs_dir / INDUSTRY_PORTRAITS_PKL
    if not ip_path.exists():
        raise FileNotFoundError(f"行业画像不存在: {ip_path}")
    logger.info(f"加载行业画像: {ip_path}")
    with open(ip_path, "rb") as f:
        industry_portraits = pickle.load(f)

    industry_rows = {}
    for code in selected_codes:
        if code not in industry_portraits:
            logger.warning(f"  {code}: 在 industry_portraits 中未找到，跳过")
            continue
        df = industry_portraits[code]
        ind_cols = [c for c in df.columns if c.startswith("ind_")]
        row = _select_latest_portrait_row(df, as_of_date, ind_cols)
        if row is None:
            logger.warning(f"  {code}: as_of_date={as_of_date} 无可用行业画像")
            continue
        industry_rows[code] = row

    industry_exposure = pd.DataFrame(industry_rows).T
    industry_exposure.index.name = "ts_code"
    # 填充 NaN 为 0
    industry_exposure = industry_exposure.infer_objects(copy=False).fillna(0.0)

    # ---------- 权益仓位归一化（等比例放大到 100%）----------
    # 公募基金通常非满仓（85-90%），若直接喂给约束矩阵 X，
    # 与基准 100% 权益仓位比对时会产生系统性敞口偏差，导致 Infeasible。
    row_sums = industry_exposure.sum(axis=1)
    nonzero_mask = row_sums > 0
    if nonzero_mask.any():
        n_scaled = nonzero_mask.sum()
        industry_exposure.loc[nonzero_mask] = (
            industry_exposure.loc[nonzero_mask]
            .div(row_sums[nonzero_mask], axis=0)
        )
        avg_before = row_sums[nonzero_mask].mean()
        logger.info(
            "权益仓位归一化: %d 只基金参与，平均原始仓位=%.2f%% → 放大到 100%%",
            n_scaled, avg_before * 100,
        )

    # 去掉全为 0 的列
    industry_exposure = industry_exposure.loc[:, industry_exposure.sum() > 0]
    logger.info(
        f"行业分布矩阵: {industry_exposure.shape[0]} 只基金 x "
        f"{industry_exposure.shape[1]} 个行业"
    )

    return {
        "factor_exposure": factor_exposure,
        "industry_exposure": industry_exposure,
    }


# ======================================================================
# 3. 协方差矩阵 Sigma
# ======================================================================

def compute_covariance_matrix(
    fund_info: pd.DataFrame,
    config: dict,
    as_of_date: pd.Timestamp = None,
) -> pd.DataFrame:
    """
    利用基金净值日收益率计算 Ledoit-Wolf 收缩协方差矩阵。

    Parameters
    ----------
    fund_info : pd.DataFrame
        必须包含 ts_code 列。
    config : dict
        需含 covariance 节。
    as_of_date : pd.Timestamp, optional
        时序截断日期。若指定，数据区间 = [as_of_date - lookback_years, as_of_date]。

    Returns
    -------
    pd.DataFrame
        N x N 协方差矩阵。
    """
    cov_cfg = config["covariance"]
    frequency = cov_cfg["frequency"]
    lookback_years = cov_cfg["lookback_years"]

    ts_codes = fund_info["ts_code"].tolist()
    nav_dir = resolve_path(config["paths"]["fund_nav_dir"])

    logger.info(
        f"计算协方差矩阵: {len(ts_codes)} 只基金, "
        f"频率={frequency}, 回溯={lookback_years}年"
    )

    # 手动加载每只基金的净值并去重，避免 helpers 中索引重复问题
    returns_dict = {}
    anchor = as_of_date if as_of_date is not None else pd.Timestamp.now()
    cutoff = anchor - pd.DateOffset(years=lookback_years)
    for code in ts_codes:
        try:
            nav = load_fund_nav_series(code, nav_dir=nav_dir)
            # 去重：Tushare NAV 数据同一 nav_date 可能有多条记录
            nav = nav[~nav.index.duplicated(keep="last")]
            nav = nav[(nav.index >= cutoff) & (nav.index <= anchor)]
            if len(nav) < 2:
                logger.warning(f"  {code}: 回溯期内净值数据不足 ({len(nav)} 行)")
                continue
            ret = nav.pct_change().iloc[1:]
            if frequency == "weekly":
                ret = ret.resample("W-FRI").apply(lambda x: (1 + x).prod() - 1)
            returns_dict[code] = ret
        except Exception as e:
            logger.warning(f"  {code}: 计算收益率失败 — {e}")

    if not returns_dict:
        raise ValueError("无法获取任何基金的收益率数据，协方差矩阵计算失败")

    returns_df = pd.DataFrame(returns_dict)
    returns_df = returns_df.dropna(how="all").sort_index()

    if returns_df.empty:
        raise ValueError("无法获取任何基金的收益率数据，协方差矩阵计算失败")

    # 对齐：只保留有收益率数据的基金
    available = returns_df.columns.tolist()
    missing = set(ts_codes) - set(available)
    if missing:
        logger.warning(f"以下基金无收益率数据: {missing}")

    logger.info(f"收益率矩阵: {returns_df.shape[0]} 个交易日 x {returns_df.shape[1]} 只基金")

    cov_matrix = ledoit_wolf_shrinkage(returns_df)

    # 周度协方差 → 年化协方差 (周频 × 52)
    cov_annual = cov_matrix * 52
    logger.info(f"年化协方差矩阵 (weekly × 52): {cov_annual.shape}")

    # 打印对角线（年化波动率）
    ann_vols = np.sqrt(np.diag(cov_annual.values)) * 100
    for code, vol in zip(cov_annual.index, ann_vols):
        logger.info(f"  {code}: 年化波动率 = {vol:.2f}%")

    return cov_annual


# ======================================================================
# 4. 基准暴露
# ======================================================================

def load_benchmark_exposure(
    config: dict,
    as_of_date: pd.Timestamp = None,
) -> dict:
    """
    计算基准指数（如沪深 300）的因子暴露和行业分布。

    步骤：
    1. 读取 index_weight 文件，取最新一天的成分股及权重
    2. 读取对应日期（或最近交易日）的 CNE5 因子数据
    3. 按权重加权平均得到基准因子暴露
    4. 按权重统计行业分布

    Parameters
    ----------
    config : dict
        需含 benchmark.index_code 和 paths.index_weight_dir / paths.cne5_dir。
    as_of_date : pd.Timestamp, optional
        时序截断日期。若指定，取 <= as_of_date 的最近一期指数权重。

    Returns
    -------
    dict
        {
            "factor_exposure": pd.Series (10个因子),
            "industry_exposure": pd.Series (K个行业),
            "benchmark_code": str,
            "benchmark_date": str,
        }
    """
    bench_cfg = config["benchmark"]
    index_code = bench_cfg["index_code"]  # e.g. "000300_SH"

    # ---- 读取指数成分权重 ----
    iw_dir = resolve_path(config["paths"]["index_weight_dir"])
    iw_path = iw_dir / f"{index_code}.csv"
    logger.info(f"加载指数权重: {iw_path}")
    iw_df = read_csv_robust(str(iw_path))

    # 权重归一化（原始权重可能不是百分比，这里做归一化处理）
    # trade_date 格式: '2025-12-31'
    iw_df["trade_date"] = pd.to_datetime(iw_df["trade_date"])
    if as_of_date is not None:
        valid_dates = iw_df[iw_df["trade_date"] <= as_of_date]["trade_date"]
        if valid_dates.empty:
            raise ValueError(f"指数权重文件中无 <= {as_of_date.date()} 的数据")
        latest_date = valid_dates.max()
    else:
        latest_date = iw_df["trade_date"].max()
    latest_weights = iw_df[iw_df["trade_date"] == latest_date].copy()
    logger.info(f"基准指数权重日期: {latest_date.strftime('%Y-%m-%d')}, 成分数: {len(latest_weights)}")

    # 归一化权重
    latest_weights["weight_norm"] = latest_weights["weight"] / latest_weights["weight"].sum()

    # ---- 找到 CNE5 目录中最近交易日的因子数据 ----
    # 将 index_weight 中的 con_code (如 600585.SH) 与 CNE5 code (如 600585.SH) 匹配
    cne5_dir = Path(str(resolve_path(config["paths"]["cne5_dir"])))
    cne5_files = sorted([f for f in os.listdir(str(cne5_dir)) if f.endswith(".parquet")])

    # 找到 <= latest_date 的最近交易日
    target_date_int = int(latest_date.strftime("%Y%m%d"))
    best_file = None
    for fn in reversed(cne5_files):
        date_int = int(fn.replace(".parquet", ""))
        if date_int <= target_date_int:
            best_file = fn
            break

    if best_file is None:
        raise FileNotFoundError(
            f"CNE5 目录中未找到 <= {target_date_int} 的 parquet 文件"
        )

    cne5_date_str = best_file.replace(".parquet", "")
    logger.info(f"使用 CNE5 数据日期: {cne5_date_str}")

    cne5_df = pd.read_parquet(cne5_dir / best_file)
    cne5_df = cne5_df.rename(columns={"code": "ts_code", "date": "trade_date"})

    # 将 CNE5 中的 code (600585.SH) 与 index_weight 中的 con_code 做匹配
    # 两者格式一致（如 600585.SH），将 latest_weights 的 con_code 重命名以 merge
    latest_weights = latest_weights.rename(columns={"con_code": "ts_code"})

    cne5_factors_long = list(CNE5_TO_SHORT.keys())  # CNE5 原始列名
    cne5_factors_short = list(CNE5_TO_SHORT.values())  # 映射后的缩写

    # 重命名因子列
    rename_map = dict(zip(cne5_factors_long, cne5_factors_short))
    cne5_df = cne5_df.rename(columns=rename_map)

    merge_df = latest_weights.merge(
        cne5_df[["ts_code"] + cne5_factors_short],
        on="ts_code",
        how="inner",
    )
    logger.info(f"基准成分与 CNE5 因子匹配: {len(merge_df)} / {len(latest_weights)}")

    # 按权重加权平均
    factor_exposure = pd.Series(
        {f: (merge_df[f] * merge_df["weight_norm"]).sum() for f in cne5_factors_short},
        name="benchmark",
    )
    # 日志用中文展示
    from shared.constants import SHORT_TO_CN
    factor_exposure_cn = factor_exposure.rename(index=SHORT_TO_CN)
    logger.info(f"基准因子暴露:\n{factor_exposure_cn.to_string()}")

    # ---- 行业分布 ----
    # 使用 CNE5 中的 code 匹配申万行业
    sw_dir = Path(str(SW_INDUSTRY_MEMBERS_DIR))
    ind_frames = []
    for fn in os.listdir(str(sw_dir)):
        if not fn.endswith("_SI.csv"):
            continue
        ind_df = pd.read_csv(
            str(sw_dir / fn),
            usecols=["l1_name", "ts_code", "in_date", "out_date"],
            dtype={"ts_code": str},
        )
        ind_frames.append(ind_df)

    if ind_frames:
        ind_all = pd.concat(ind_frames, ignore_index=True)
        ind_all["in_date"] = pd.to_datetime(
            ind_all["in_date"].apply(lambda x: str(int(x))),
            format="%Y%m%d",
            errors="coerce",
        )
        ind_all["out_date"] = pd.to_datetime(
            ind_all["out_date"].dropna().apply(lambda x: str(int(x))),
            format="%Y%m%d",
            errors="coerce",
        )
        # 对每只股票取最新行业
        ind_all = (
            ind_all.sort_values("in_date")
            .drop_duplicates(subset=["ts_code"], keep="last")
            .set_index("ts_code")
        )

        # 与成分股权重合并
        ind_merge = latest_weights.merge(
            ind_all[["l1_name"]],
            left_on="ts_code",
            right_index=True,
            how="left",
        )

        # 按行业汇总权重
        industry_exposure = (
            ind_merge.groupby("l1_name")["weight_norm"]
            .sum()
            .rename("benchmark")
        )
        industry_exposure.index = "ind_" + industry_exposure.index
        industry_exposure = industry_exposure.sort_values(ascending=False)
        logger.info(
            f"基准行业分布 ({len(industry_exposure)} 个行业):\n"
            f"{industry_exposure.to_string()}"
        )
    else:
        industry_exposure = pd.Series(name="benchmark", dtype=float)
        logger.warning("未找到申万行业数据，基准行业分布为空")

    return {
        "factor_exposure": factor_exposure,
        "industry_exposure": industry_exposure,
        "benchmark_code": index_code,
        "benchmark_date": cne5_date_str,
    }


# ======================================================================
# Auto fund pool resolution (anti-lookahead)
# ======================================================================

def _resolve_fund_pool(config: dict, stage1_out: Path, as_of_date: pd.Timestamp | None) -> list[str]:
    """
    解析基金池列表。

    若 config['auto_fund_pool']['enabled'] 为 True，则基于 final_rankings 动态选基；
    否则返回 config['fund_pool'] 手动列表。

    关键安全机制：
      - as_of_date 指定时，强制读取对应历史截面 final_rankings_YYYYMMDD.csv
      - 该文件不存在时直接抛异常，禁止静默回退到最新排名（防止前视偏差）
    """
    auto_cfg = config.get("auto_fund_pool", {})
    if not auto_cfg.get("enabled", False):
        return config["fund_pool"]

    # 读取 rankings（严格按时序截面）
    if as_of_date is not None:
        date_suffix = as_of_date.strftime("%Y%m%d")
        rankings_path = stage1_out / f"final_rankings_{date_suffix}.csv"
        if not rankings_path.exists():
            raise FileNotFoundError(
                f"自动选基失败：历史排名文件不存在: {rankings_path}。"
                f"请确保已运行 precompute_stage1_snapshots.py 生成该截面，"
                f"或关闭 auto_fund_pool.enabled。"
            )
    else:
        rankings_path = stage1_out / FINAL_RANKINGS_CSV

    logger.info(f"自动选基读取排名: {rankings_path}")
    rankings = read_csv_robust(str(rankings_path))
    if rankings.empty or "fund_name" not in rankings.columns:
        raise ValueError(f"排名文件无效或为空: {rankings_path}")

    # 动态导入同目录下的 selector（避免顶层循环依赖）
    from auto_fund_selector import select_funds

    fund_pool = select_funds(
        rankings,
        mode=auto_cfg.get("mode", "by_tag"),
        top_n_per_tag=auto_cfg.get("top_n_per_tag", 2),
        min_composite_score=auto_cfg.get("min_composite_score", None),
        max_total_funds=auto_cfg.get("max_total_funds", None),
    )
    logger.info("自动选基结果: %d 只", len(fund_pool))
    return fund_pool


# ======================================================================
# main
# ======================================================================

def main(as_of_date: pd.Timestamp = None, save_output: bool = True):
    """
    主流程：加载配置 → 过滤基金池 → 构建三件套 → 保存。

    Parameters
    ----------
    as_of_date : pd.Timestamp, optional
        时序截断日期。若指定，所有数据均截至该日期。

    Returns
    -------
    dict
        包含 alpha_vector, factor_exposure, industry_exposure,
        cov_matrix, benchmark, fund_info 的字典。
    """
    date_label = f" @ {as_of_date.date()}" if as_of_date else ""
    print("=" * 70)
    print(f"Step 4: 准备组合优化输入{date_label}")
    print("=" * 70)

    # 1. 加载配置
    config = load_config()

    # 2. 加载 fund_registry，映射 fund_name → ts_code
    stage1_out = resolve_path(config["paths"]["stage1_outputs"])
    registry_path = stage1_out / FUND_REGISTRY_CSV
    logger.info(f"加载基金注册表: {registry_path}")
    registry = read_csv_robust(str(registry_path))

    fund_pool = _resolve_fund_pool(config, stage1_out, as_of_date)
    fund_info = registry[registry["fund_name"].isin(fund_pool)].copy()
    logger.info(f"基金池: {len(fund_pool)} 只, 精确匹配到 {len(fund_info)} 只")

    # ---- 模糊匹配：注册表中的基金名可能是简称 ----
    unmatched = set(fund_pool) - set(fund_info["fund_name"])
    if unmatched:
        suffix_keywords = [
            "灵活配置混合", "灵活配置", "股票发起式", "混合发起式",
            "股票A", "混合A", "债券A",
        ]
        registry_names = registry["fund_name"].tolist()
        for pool_name in sorted(unmatched):
            matched = False
            prefix = pool_name
            for kw in suffix_keywords:
                if pool_name.endswith(kw):
                    prefix = pool_name[: -len(kw)]
                    break
            candidates = [n for n in registry_names if n.startswith(prefix)]
            if len(candidates) == 1:
                row = registry[registry["fund_name"] == candidates[0]]
                fund_info = pd.concat([fund_info, row], ignore_index=True)
                logger.info(
                    f"  模糊匹配: [{pool_name}] → [{candidates[0]}]"
                )
                matched = True
            elif len(candidates) > 1:
                best = min(candidates, key=lambda c: abs(len(c) - len(prefix)))
                logger.warning(
                    f"  模糊匹配多候选: [{pool_name}] → 候选 {candidates}, "
                    f"选 [{best}]"
                )
                row = registry[registry["fund_name"] == best]
                fund_info = pd.concat([fund_info, row], ignore_index=True)
                matched = True
            if not matched:
                logger.warning(
                    f"  未匹配: [{pool_name}] (前缀=[{prefix}])"
                )

    still_unmatched = set(fund_pool) - set(fund_info["fund_name"])
    if still_unmatched:
        already_matched_codes = set(fund_info["ts_code"])
        for pool_name in sorted(still_unmatched):
            for reg_name in registry_names:
                reg_code = registry.loc[
                    registry["fund_name"] == reg_name, "ts_code"
                ].iloc[0]
                if reg_code in already_matched_codes:
                    continue
                common = 0
                for a, b in zip(pool_name, reg_name):
                    if a == b:
                        common += 1
                    else:
                        break
                if common >= 3 and common >= min(len(pool_name), len(reg_name)) * 0.5:
                    row = registry[registry["fund_name"] == reg_name]
                    fund_info = pd.concat([fund_info, row], ignore_index=True)
                    already_matched_codes.add(reg_code)
                    logger.info(
                        f"  宽松匹配: [{pool_name}] → [{reg_name}] "
                        f"(共同前缀={common})"
                    )
                    break

    fund_info = fund_info.drop_duplicates(subset=["ts_code"], keep="first")

    if fund_info.empty:
        raise ValueError("基金池匹配结果为空，请检查 config.yaml 中的 fund_pool")

    for _, row in fund_info.iterrows():
        logger.info(f"  {row['fund_name']} → {row['ts_code']}")

    # 3. Alpha 向量 E
    print("\n" + "-" * 50)
    print("[1/4] 构建期望 Alpha 向量 (E)")
    print("-" * 50)
    alpha_vector = load_alpha_vector(
        fund_info, config, as_of_date=as_of_date,
        strict_mode=(as_of_date is not None),
    )

    # 4. 因子暴露矩阵 X
    print("\n" + "-" * 50)
    print("[2/4] 构建因子暴露矩阵 (X)")
    print("-" * 50)
    exposure_dict = load_factor_exposure_matrix(fund_info, stage1_out, as_of_date=as_of_date)

    # 5. 协方差矩阵 Sigma
    print("\n" + "-" * 50)
    print("[3/4] 构建协方差矩阵 (Sigma)")
    print("-" * 50)
    cov_matrix = compute_covariance_matrix(fund_info, config, as_of_date=as_of_date)

    # --- 同步过滤：cov_matrix 可能因 NAV 缺失过滤了部分基金，
    #     需要把 fund_info / alpha_vector / factor_exposure / industry_exposure
    #     对齐到 cov_matrix 的可用基金列表，否则 step5 中 N 与 Sigma 维度不一致 ---
    available_codes = cov_matrix.index.tolist()
    if len(available_codes) < len(fund_info):
        logger.warning(
            "协方差矩阵过滤后基金数量减少: %d → %d, 被过滤: %s",
            len(fund_info), len(available_codes),
            set(fund_info["ts_code"]) - set(available_codes),
        )
        fund_info = fund_info[fund_info["ts_code"].isin(available_codes)].copy()
        alpha_vector = alpha_vector.reindex(available_codes).dropna()
        factor_exp = exposure_dict["factor_exposure"]
        ind_exp = exposure_dict["industry_exposure"]
        if not factor_exp.empty:
            factor_exp = factor_exp.reindex(available_codes).dropna(how="all")
        if not ind_exp.empty:
            ind_exp = ind_exp.reindex(available_codes).dropna(how="all")
        exposure_dict["factor_exposure"] = factor_exp
        exposure_dict["industry_exposure"] = ind_exp
        # 重新对齐协方差矩阵
        cov_matrix = cov_matrix.reindex(index=available_codes, columns=available_codes)

    # --- 标记可参与优化的基金（有因子暴露数据的） ---
    factor_exp = exposure_dict["factor_exposure"]
    if not factor_exp.empty:
        eligible_codes = factor_exp.dropna(how="all").index.tolist()
    else:
        eligible_codes = []
    ineligible_codes = [c for c in fund_info["ts_code"].tolist() if c not in eligible_codes]
    if ineligible_codes:
        ineligible_names = fund_info[fund_info["ts_code"].isin(ineligible_codes)]["fund_name"].tolist()
        logger.info(
            "可参与优化: %d 只, 无因子暴露(权重=0): %d 只 — %s",
            len(eligible_codes), len(ineligible_codes), ineligible_names,
        )

    # 6. 基准暴露
    print("\n" + "-" * 50)
    print("[4/4] 构建基准暴露")
    print("-" * 50)
    benchmark = load_benchmark_exposure(config, as_of_date=as_of_date)

    # 7. 汇总保存
    result = {
        "alpha_vector": alpha_vector,
        "factor_exposure": exposure_dict["factor_exposure"],
        "industry_exposure": exposure_dict["industry_exposure"],
        "cov_matrix": cov_matrix,
        "benchmark": benchmark,
        "fund_info": fund_info,
        "eligible_codes": eligible_codes,
        "config_snapshot": {
            "fund_pool": fund_pool,
            "alpha_mapping": config["alpha_mapping"],
            "covariance": config["covariance"],
            "benchmark": config["benchmark"],
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "as_of_date": as_of_date.strftime("%Y-%m-%d") if as_of_date else None,
        },
    }

    if save_output:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        if as_of_date is not None:
            date_suffix = as_of_date.strftime("%Y%m%d")
            output_path = OUTPUT_DIR / f"optimization_inputs_{date_suffix}.pkl"
        else:
            output_path = OUTPUT_DIR / "optimization_inputs.pkl"
        with open(output_path, "wb") as f:
            pickle.dump(result, f)

        print("\n" + "=" * 70)
        print(f"优化输入已保存至: {output_path}")
        print(f"  - Alpha 向量: {len(alpha_vector)} 只基金")
        print(f"  - 因子暴露: {exposure_dict['factor_exposure'].shape}")
        print(f"  - 行业暴露: {exposure_dict['industry_exposure'].shape}")
        print(f"  - 协方差矩阵: {cov_matrix.shape}")
        print(f"  - 基准: {benchmark['benchmark_code']} @ {benchmark['benchmark_date']}")
        print("=" * 70)
    else:
        logger.info("Step 4 完成 (不保存中间文件)")

    return result


if __name__ == "__main__":
    main()
