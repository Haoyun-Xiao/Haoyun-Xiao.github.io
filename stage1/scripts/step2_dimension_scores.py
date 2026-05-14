# -*- coding: utf-8 -*-
# step2_dimension_scores.py — 维度打分卡框架 + 四大维度打分器
"""
Phase 2: 四大维度定量打分卡

架构:
  BaseDimensionScorer (抽象基类)
    ├── StockSelectionScorer      D1: 选股能力 (净值回归)
    ├── FactorTimingScorer        D2: 择时智能度
    ├── PortfolioStructureScorer  D3: 持仓结构稳健性
    └── HiddenTradingScorer       D4: 隐性交易能力

新增维度只需要继承 BaseDimensionScorer 并实现 score()，然后在 DIMENSION_REGISTRY 注册。
"""

import sys
import os
from pathlib import Path
import pickle
import warnings
warnings.filterwarnings('ignore')

import pandas as pd
import numpy as np
from scipy import stats as sp_stats
from tqdm import tqdm
import logging

from helpers import load_config, STAGE1_DIR, OUTPUT_DIR, read_csv_robust

logger = logging.getLogger(__name__)


# ============================================================
# 工具函数
# ============================================================

def percentile_score_within_group(values: pd.Series, score_range: tuple = (40, 100)) -> pd.Series:
    """组内百分位排名 → 线性映射到 [score_min, score_max]"""
    if len(values.dropna()) < 2:
        return pd.Series(50.0, index=values.index)
    ranked = values.rank(pct=True, ascending=True)
    lo, hi = score_range
    return lo + ranked * (hi - lo)


# ============================================================
# 抽象基类
# ============================================================

class BaseDimensionScorer:
    """维度打分器基类"""

    def __init__(self, config: dict, data_context: dict):
        self.config = config
        self.data = data_context  # fund_registry, factor_portraits, etc.

    @property
    def name(self) -> str:
        raise NotImplementedError

    def score(self) -> pd.DataFrame:
        """返回 DataFrame, index=ts_code, columns=[{name}_raw, {name}_score]"""
        raise NotImplementedError

    def validate(self) -> list:
        """返回数据完整性警告列表"""
        return []


# ============================================================
# 业绩四维度打分卡 (Performance Mode)
# ============================================================

def _load_fund_nav(ts_code: str, nav_dir: Path, as_of_date: pd.Timestamp = None) -> pd.Series:
    """加载基金复权净值序列，支持 as_of_date 截断（防前视偏差）"""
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
        raise FileNotFoundError(f"NAV file not found for {ts_code}")

    df = read_csv_robust(str(filepath))
    df.columns = [c.strip().lower() for c in df.columns]
    date_col = 'nav_date' if 'nav_date' in df.columns else df.columns[0]
    df[date_col] = pd.to_datetime(df[date_col], format='%Y%m%d', errors='coerce')
    df = df.dropna(subset=[date_col]).set_index(date_col).sort_index()
    if 'adj_nav' not in df.columns:
        raise KeyError(f"'adj_nav' not found in {filepath}")
    nav = df['adj_nav'].astype(float)
    if as_of_date is not None:
        nav = nav[nav.index <= as_of_date]
    return nav


class ExcessReturnScorer(BaseDimensionScorer):
    """D1: 赚钱高度 - 区间年化超额收益"""

    @property
    def name(self):
        return 'excess_return'

    def score(self, as_of_date: pd.Timestamp = None) -> pd.DataFrame:
        cfg = self.config.get('performance_dimensions', {})
        lookback_years = cfg.get('lookback_years', 3)
        score_range = tuple(cfg.get('score_range', [0, 100]))

        fund_registry = self.data['fund_registry']
        benchmark_returns = self.data.get('benchmark_returns')
        nav_dir = Path(self.data.get('nav_dir', ''))

        if benchmark_returns is None or benchmark_returns.empty:
            logger.error("[D1] benchmark_returns 缺失")
            return pd.DataFrame()

        anchor = as_of_date if as_of_date is not None else pd.Timestamp.now()
        cutoff = anchor - pd.DateOffset(years=lookback_years)
        results = []

        for _, fund in fund_registry.iterrows():
            ts_code = fund['ts_code']
            try:
                nav = _load_fund_nav(ts_code, nav_dir, as_of_date=as_of_date)
                nav = nav[nav.index >= cutoff]
                if len(nav) < 2:
                    results.append({'ts_code': ts_code, 'raw': np.nan})
                    continue

                # 基金区间年化收益
                total_ret = nav.iloc[-1] / nav.iloc[0] - 1
                fund_ann = (1 + total_ret) ** (1 / lookback_years) - 1

                # 基准区间年化收益（按同期间对齐，且截断到 as_of_date）
                bm_slice = benchmark_returns[
                    (benchmark_returns.index >= cutoff) &
                    (benchmark_returns.index <= anchor)
                ]
                bm_slice = bm_slice[bm_slice.index >= nav.index[0]]
                bm_slice = bm_slice[bm_slice.index <= nav.index[-1]]
                if len(bm_slice) < 2:
                    results.append({'ts_code': ts_code, 'raw': np.nan})
                    continue

                bm_total = (1 + bm_slice).prod() - 1
                bm_ann = (1 + bm_total) ** (1 / lookback_years) - 1

                raw = fund_ann - bm_ann
                results.append({'ts_code': ts_code, 'raw': raw})
            except Exception as e:
                logger.warning(f"[D1] {ts_code}: {e}")
                results.append({'ts_code': ts_code, 'raw': np.nan})

        df = pd.DataFrame(results).set_index('ts_code')
        ranked = df['raw'].rank(pct=True, ascending=True)
        lo, hi = score_range
        df['excess_return_score'] = lo + ranked * (hi - lo)
        df = df.rename(columns={'raw': 'excess_return_raw'})
        return df


class AbsoluteReturnScorer(BaseDimensionScorer):
    """D1b: 绝对赚钱高度 - 区间年化收益"""

    @property
    def name(self):
        return 'absolute_return'

    def score(self, as_of_date: pd.Timestamp = None) -> pd.DataFrame:
        cfg = self.config.get('performance_dimensions', {})
        lookback_years = cfg.get('lookback_years', 3)
        score_range = tuple(cfg.get('score_range', [0, 100]))

        fund_registry = self.data['fund_registry']
        nav_dir = Path(self.data.get('nav_dir', ''))

        anchor = as_of_date if as_of_date is not None else pd.Timestamp.now()
        cutoff = anchor - pd.DateOffset(years=lookback_years)
        results = []

        for _, fund in fund_registry.iterrows():
            ts_code = fund['ts_code']
            try:
                nav = _load_fund_nav(ts_code, nav_dir, as_of_date=as_of_date)
                nav = nav[nav.index >= cutoff]
                if len(nav) < 2:
                    results.append({'ts_code': ts_code, 'raw': np.nan})
                    continue

                total_ret = nav.iloc[-1] / nav.iloc[0] - 1
                raw = (1 + total_ret) ** (1 / lookback_years) - 1
                results.append({'ts_code': ts_code, 'raw': raw})
            except Exception as e:
                logger.warning(f"[D1b] {ts_code}: {e}")
                results.append({'ts_code': ts_code, 'raw': np.nan})

        df = pd.DataFrame(results).set_index('ts_code')
        ranked = df['raw'].rank(pct=True, ascending=True)
        lo, hi = score_range
        df['absolute_return_score'] = lo + ranked * (hi - lo)
        df = df.rename(columns={'raw': 'absolute_return_raw'})
        return df


class WinRateScorer(BaseDimensionScorer):
    """D2: 赚钱长度 - 滚动月度胜率"""

    @property
    def name(self):
        return 'win_rate'

    def score(self, as_of_date: pd.Timestamp = None) -> pd.DataFrame:
        cfg = self.config.get('performance_dimensions', {})
        lookback_years = cfg.get('lookback_years', 3)
        score_range = tuple(cfg.get('score_range', [0, 100]))

        fund_registry = self.data['fund_registry']
        benchmark_returns = self.data.get('benchmark_returns')
        nav_dir = Path(self.data.get('nav_dir', ''))

        if benchmark_returns is None or benchmark_returns.empty:
            logger.error("[D2] benchmark_returns 缺失")
            return pd.DataFrame()

        anchor = as_of_date if as_of_date is not None else pd.Timestamp.now()
        cutoff = anchor - pd.DateOffset(years=lookback_years)
        results = []

        for _, fund in fund_registry.iterrows():
            ts_code = fund['ts_code']
            try:
                nav = _load_fund_nav(ts_code, nav_dir, as_of_date=as_of_date)
                nav = nav[nav.index >= cutoff]
                if len(nav) < 2:
                    results.append({'ts_code': ts_code, 'raw': np.nan})
                    continue

                # 月频收益率
                fund_monthly = nav.resample('ME').last().pct_change().iloc[1:].dropna()
                bm_monthly = benchmark_returns[
                    (benchmark_returns.index >= cutoff) &
                    (benchmark_returns.index <= anchor)
                ].resample('ME').apply(lambda x: (1 + x).prod() - 1)
                bm_monthly = bm_monthly.iloc[1:].dropna()

                # 对齐
                common_idx = fund_monthly.index.intersection(bm_monthly.index)
                if len(common_idx) < 3:
                    results.append({'ts_code': ts_code, 'raw': np.nan})
                    continue

                excess = fund_monthly.loc[common_idx] - bm_monthly.loc[common_idx]
                n_win = (excess > 0).sum()
                raw = n_win / len(excess)
                results.append({'ts_code': ts_code, 'raw': raw})
            except Exception as e:
                logger.warning(f"[D2] {ts_code}: {e}")
                results.append({'ts_code': ts_code, 'raw': np.nan})

        df = pd.DataFrame(results).set_index('ts_code')
        ranked = df['raw'].rank(pct=True, ascending=True)
        lo, hi = score_range
        df['win_rate_score'] = lo + ranked * (hi - lo)
        df = df.rename(columns={'raw': 'win_rate_raw'})
        return df


class AbsoluteWinRateScorer(BaseDimensionScorer):
    """D2b: 绝对赚钱长度 - 月度正收益胜率"""

    @property
    def name(self):
        return 'absolute_win_rate'

    def score(self, as_of_date: pd.Timestamp = None) -> pd.DataFrame:
        cfg = self.config.get('performance_dimensions', {})
        lookback_years = cfg.get('lookback_years', 3)
        score_range = tuple(cfg.get('score_range', [0, 100]))

        fund_registry = self.data['fund_registry']
        nav_dir = Path(self.data.get('nav_dir', ''))

        anchor = as_of_date if as_of_date is not None else pd.Timestamp.now()
        cutoff = anchor - pd.DateOffset(years=lookback_years)
        results = []

        for _, fund in fund_registry.iterrows():
            ts_code = fund['ts_code']
            try:
                nav = _load_fund_nav(ts_code, nav_dir, as_of_date=as_of_date)
                nav = nav[nav.index >= cutoff]
                if len(nav) < 2:
                    results.append({'ts_code': ts_code, 'raw': np.nan})
                    continue

                fund_monthly = nav.resample('ME').last().pct_change().iloc[1:].dropna()
                if len(fund_monthly) < 3:
                    results.append({'ts_code': ts_code, 'raw': np.nan})
                    continue

                raw = (fund_monthly > 0).sum() / len(fund_monthly)
                results.append({'ts_code': ts_code, 'raw': raw})
            except Exception as e:
                logger.warning(f"[D2b] {ts_code}: {e}")
                results.append({'ts_code': ts_code, 'raw': np.nan})

        df = pd.DataFrame(results).set_index('ts_code')
        ranked = df['raw'].rank(pct=True, ascending=True)
        lo, hi = score_range
        df['absolute_win_rate_score'] = lo + ranked * (hi - lo)
        df = df.rename(columns={'raw': 'absolute_win_rate_raw'})
        return df


class UlcerIndexScorer(BaseDimensionScorer):
    """D3: 煎熬控制 - Ulcer Index (回撤深度平方均方根)"""

    @property
    def name(self):
        return 'ulcer_index'

    def score(self, as_of_date: pd.Timestamp = None) -> pd.DataFrame:
        cfg = self.config.get('performance_dimensions', {})
        lookback_years = cfg.get('lookback_years', 3)
        score_range = tuple(cfg.get('score_range', [0, 100]))

        fund_registry = self.data['fund_registry']
        nav_dir = Path(self.data.get('nav_dir', ''))

        anchor = as_of_date if as_of_date is not None else pd.Timestamp.now()
        cutoff = anchor - pd.DateOffset(years=lookback_years)
        results = []

        for _, fund in fund_registry.iterrows():
            ts_code = fund['ts_code']
            try:
                nav = _load_fund_nav(ts_code, nav_dir, as_of_date=as_of_date)
                nav = nav[nav.index >= cutoff]
                if len(nav) < 2:
                    results.append({'ts_code': ts_code, 'raw': np.nan})
                    continue

                running_max = nav.cummax()
                drawdown = (nav - running_max) / running_max
                ulcer = np.sqrt((drawdown ** 2).mean())
                results.append({'ts_code': ts_code, 'raw': ulcer})
            except Exception as e:
                logger.warning(f"[D3] {ts_code}: {e}")
                results.append({'ts_code': ts_code, 'raw': np.nan})

        df = pd.DataFrame(results).set_index('ts_code')
        # 反向排序：Ulcer 越大代表回撤越惨，分数越低
        ranked = df['raw'].rank(pct=True, ascending=False)
        lo, hi = score_range
        df['ulcer_index_score'] = lo + ranked * (hi - lo)
        df = df.rename(columns={'raw': 'ulcer_index_raw'})
        return df


class DownsideCaptureScorer(BaseDimensionScorer):
    """D4: 逆风底线 - 下行捕获率 (算术平均版)"""

    @property
    def name(self):
        return 'downside_capture'

    def score(self, as_of_date: pd.Timestamp = None) -> pd.DataFrame:
        cfg = self.config.get('performance_dimensions', {})
        lookback_years = cfg.get('lookback_years', 3)
        score_range = tuple(cfg.get('score_range', [0, 100]))

        fund_registry = self.data['fund_registry']
        benchmark_returns = self.data.get('benchmark_returns')
        nav_dir = Path(self.data.get('nav_dir', ''))

        if benchmark_returns is None or benchmark_returns.empty:
            logger.error("[D4] benchmark_returns 缺失")
            return pd.DataFrame()

        anchor = as_of_date if as_of_date is not None else pd.Timestamp.now()
        cutoff = anchor - pd.DateOffset(years=lookback_years)
        results = []

        for _, fund in fund_registry.iterrows():
            ts_code = fund['ts_code']
            try:
                nav = _load_fund_nav(ts_code, nav_dir, as_of_date=as_of_date)
                nav = nav[nav.index >= cutoff]
                if len(nav) < 2:
                    results.append({'ts_code': ts_code, 'raw': np.nan})
                    continue

                fund_daily = nav.pct_change().iloc[1:].dropna()
                bm_daily = benchmark_returns[
                    (benchmark_returns.index >= cutoff) &
                    (benchmark_returns.index <= anchor)
                ].dropna()

                # 对齐到共同交易日
                common_idx = fund_daily.index.intersection(bm_daily.index)
                if len(common_idx) < 10:
                    results.append({'ts_code': ts_code, 'raw': np.nan})
                    continue

                f = fund_daily.loc[common_idx]
                b = bm_daily.loc[common_idx]

                # 过滤基准下跌日
                downside_mask = b < 0
                if downside_mask.sum() < 5:
                    results.append({'ts_code': ts_code, 'raw': np.nan})
                    continue

                fund_down = f[downside_mask].mean()
                bm_down = b[downside_mask].mean()
                raw = fund_down / bm_down if abs(bm_down) > 1e-12 else np.nan

                results.append({'ts_code': ts_code, 'raw': raw})
            except Exception as e:
                logger.warning(f"[D4] {ts_code}: {e}")
                results.append({'ts_code': ts_code, 'raw': np.nan})

        df = pd.DataFrame(results).set_index('ts_code')
        # 反向排序：Downside Capture 越小（越抗跌），分数越高
        ranked = df['raw'].rank(pct=True, ascending=False)
        lo, hi = score_range
        df['downside_capture_score'] = lo + ranked * (hi - lo)
        df = df.rename(columns={'raw': 'downside_capture_raw'})
        return df


# ============================================================
# 维度注册表
# ============================================================

DIMENSION_REGISTRY = {
    # --- 业绩四维度 (performance mode) ---
    'excess_return': ExcessReturnScorer,
    'absolute_return': AbsoluteReturnScorer,
    'win_rate': WinRateScorer,
    'absolute_win_rate': AbsoluteWinRateScorer,
    'ulcer_index': UlcerIndexScorer,
    'downside_capture': DownsideCaptureScorer,
}


# ============================================================
# 主函数
# ============================================================

def main(as_of_date: pd.Timestamp = None):
    """
    Parameters
    ----------
    as_of_date : pd.Timestamp, optional
        时序截断日期。若指定，所有 Performance 维度只使用截至该日期的数据，
        防止滚动回测中的前视偏差。
    """
    cfg = load_config()
    paths = cfg['paths']

    # 解析路径（config 中所有路径都相对于 stage1/）
    data_root = (STAGE1_DIR / Path(paths['data_root'])).resolve()
    diagnostics_dir = OUTPUT_DIR / 'diagnostics'
    diagnostics_dir.mkdir(exist_ok=True)

    # 辅助函数：解析 config 中的相对路径
    def _resolve(p: str) -> Path:
        rp = (STAGE1_DIR / Path(p)).resolve()
        if rp.exists():
            return rp
        return (data_root / Path(p)).resolve()

    # ---- 固定为 performance 模式 ----
    perf_cfg = cfg.get('performance_dimensions', {})
    enabled = list(perf_cfg.get('weights', {}).keys())
    print('=' * 60)
    print('Step 2: 业绩四维度打分卡 (Performance Mode)')
    print(f'  基准: {cfg["benchmark"]["index_name"]} ({cfg["benchmark"]["index_code"]})')
    print(f'  回溯: {perf_cfg.get("lookback_years", 3)} 年')
    print(f'  启用维度: {enabled}')
    if as_of_date is not None:
        print(f'  as_of_date: {as_of_date.date()} (启用时序截断)')
    print('=' * 60)

    # ---- 加载基础数据 ----
    print('\n[0] 加载数据...')
    reg_path = OUTPUT_DIR / 'fund_registry.csv'
    df_reg = pd.read_csv(reg_path, encoding='utf-8-sig')
    ready_funds = df_reg[df_reg['status'] == 'READY']
    print(f'  就绪基金: {len(ready_funds)} 只')

    # --- 基准指数收益 (可配置) ---
    bm_code = cfg.get('benchmark', {}).get('index_code', '000300_SH')
    idx_dir = _resolve(paths.get('index_daily_dir', '../Data/index_daily'))
    idx_path = idx_dir / f'{bm_code}.csv'
    if not idx_path.exists():
        idx_path = _resolve(paths.get('index_daily', '../Data/index_daily/000300_SH.csv'))

    if os.path.exists(idx_path):
        idx = pd.read_csv(idx_path, encoding='utf-8-sig')
        idx['trade_date'] = pd.to_datetime(idx['trade_date'], format='%Y%m%d', errors='coerce')
        idx = idx.dropna(subset=['trade_date']).sort_values('trade_date')
        idx['bm_ret'] = idx['pct_chg'] / 100 if 'pct_chg' in idx.columns else idx['close'].pct_change()
        benchmark_returns = idx.set_index('trade_date')['bm_ret']
        # 若指定 as_of_date，截断基准收益
        if as_of_date is not None:
            benchmark_returns = benchmark_returns[benchmark_returns.index <= as_of_date]
        print(f'  基准指数: {bm_code}, {len(benchmark_returns)} 天 ({benchmark_returns.index.min().date()} ~ {benchmark_returns.index.max().date()})')
    else:
        benchmark_returns = None
        print(f'  [WARN] 基准指数不存在: {idx_path}')

    # 基金净值目录 (performance mode 需要)
    nav_dir = _resolve(paths.get('fund_nav_dir', '../Data/fund_nav'))

    # ---- 构建 data_context ----
    data_context = {
        'fund_registry': ready_funds,
        'benchmark_returns': benchmark_returns,
        'nav_dir': str(nav_dir),
    }

    # ---- 运行各维度 ----
    all_scores = {}

    for dim_name in enabled:
        if dim_name not in DIMENSION_REGISTRY:
            print(f'\n[SKIP] {dim_name}: 未注册的维度')
            continue

        print(f'\n[计算] {dim_name}...')
        scorer_cls = DIMENSION_REGISTRY[dim_name]
        scorer = scorer_cls(cfg, data_context)

        try:
            df_score = scorer.score(as_of_date=as_of_date)
            if df_score is not None and len(df_score) > 0:
                all_scores[dim_name] = df_score
                score_col = f'{dim_name}_score'
                if score_col not in df_score.columns:
                    print(f'  [WARN] 缺少列 {score_col}, 实际列: {list(df_score.columns)}')
                else:
                    n_valid = df_score[score_col].notna().sum()
                    print(f'  完成: {n_valid}/{len(df_score)} 只有效得分')
                    if n_valid > 0:
                        print(f'  得分范围: [{df_score[score_col].min():.1f}, '
                              f'{df_score[score_col].max():.1f}]')
            else:
                has_len = hasattr(df_score, '__len__')
                df_len = len(df_score) if has_len else 'N/A'
                print(f'  [WARN] 无有效输出 (type={type(df_score)}, len={df_len})')
        except Exception as e:
            print(f'  [ERROR] {e}')
            import traceback
            traceback.print_exc()

    # ---- 合并保存 ----
    if all_scores:
        combined = pd.concat(all_scores.values(), axis=1)

        # 合成 composite_score
        weights = perf_cfg.get('weights', {})
        combined['composite_score'] = 0.0
        active_weight_sum = 0.0
        for dim_name, w in weights.items():
            score_col = f'{dim_name}_score'
            if score_col in combined.columns:
                # 不使用 fillna(50)，缺失维度不贡献分数
                combined['composite_score'] += combined[score_col] * w
                active_weight_sum += float(w)
        if active_weight_sum > 0:
            combined['composite_score'] = combined['composite_score'] / active_weight_sum
        print(f'\n[合成] composite_score (performance mode)')
        n_comp = combined['composite_score'].notna().sum()
        print(f'  有效: {n_comp}/{len(combined)}')
        if n_comp > 0:
            print(f'  范围: [{combined["composite_score"].min():.1f}, '
                  f'{combined["composite_score"].max():.1f}]')

        # 根据 as_of_date 选择输出文件名
        if as_of_date is not None:
            date_suffix = as_of_date.strftime("%Y%m%d")
            csv_path = OUTPUT_DIR / f'dimension_scores_{date_suffix}.csv'
            pkl_path = OUTPUT_DIR / f'dimension_scores_{date_suffix}.pkl'
        else:
            csv_path = OUTPUT_DIR / 'dimension_scores.csv'
            pkl_path = OUTPUT_DIR / 'dimension_scores.pkl'

        combined.to_csv(csv_path, encoding='utf-8-sig')
        with open(pkl_path, 'wb') as f:
            pickle.dump(all_scores, f)
        print(f'\n===== 保存 =====')
        print(f'维度: {list(all_scores.keys())}')
        for name, df_s in all_scores.items():
            print(f'  {name}: {len(df_s)} 只基金')
        print(f'合并文件: {csv_path}')
    else:
        print('\n[ERROR] 无任何维度产出有效得分')

    return all_scores


if __name__ == '__main__':
    main()
    print('\nDone.')
