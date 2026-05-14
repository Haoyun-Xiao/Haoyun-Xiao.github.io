# -*- coding: utf-8 -*-
# alpha_signal_builder.py — 构建CNE5之外的Alpha信号因子
#
# 架构: 注册表模式 — 每个因子是一个独立的 build_xxx() 函数，
#       注册到 FACTOR_REGISTRY，由 config.yaml → alpha_signals.factors 控制启用。
#       增删因子只需: (1) 写函数 (2) 注册 (3) 改config
#
# 数据源: Data/tushare_raw/ 下的原始CSV（非processed parquet）
#
# 输出: {data_root}/processed/alpha_signals.parquet
#        列: ts_code, trade_date, {factor_1}, {factor_2}, ...

import sys
import os
import time
import warnings
warnings.filterwarnings('ignore')

import numpy as np
import pandas as pd
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import load_config, STAGE1_DIR, OUTPUT_DIR


# ============================================================
# 数据加载工具
# ============================================================

def load_raw_dir(dir_path: Path, desc: str = '') -> pd.DataFrame:
    """
    加载 Data/tushare_raw/ 下某个目录的所有CSV（每只股票一个文件），
    合并为单个 DataFrame。
    """
    if not dir_path.exists():
        print(f'  {desc or dir_path.name}: 目录不存在')
        return pd.DataFrame()

    files = sorted(dir_path.glob('*.csv'))
    if not files:
        print(f'  {desc or dir_path.name}: 无CSV文件')
        return pd.DataFrame()

    dfs = []
    for f in files:
        try:
            df = pd.read_csv(f, encoding='utf-8-sig')
            dfs.append(df)
        except Exception:
            try:
                df = pd.read_csv(f, encoding='gbk')
                dfs.append(df)
            except Exception:
                pass

    if not dfs:
        return pd.DataFrame()

    result = pd.concat(dfs, ignore_index=True)
    # 日期列转 datetime
    for col in ['ann_date', 'end_date', 'trade_date', 'report_date']:
        if col in result.columns:
            result[col] = pd.to_datetime(result[col], format='%Y%m%d', errors='coerce')
    print(f'  {desc or dir_path.name}: {result.shape}')
    return result


# ============================================================
# 因子构建函数
# 每个函数接收所需的 DataFrame，返回统一格式:
#   DataFrame[ts_code, ann_date, end_date, {factor_name}]
# ann_date = 数据公开日，用于前向填充避免未来函数
# ============================================================

def build_accruals(income: pd.DataFrame, cashflow: pd.DataFrame,
                   balancesheet: pd.DataFrame) -> pd.DataFrame:
    """
    F1: 应计利润 (Accruals) — Sloan 1996

    逻辑: 高应计利润 → 盈利是纸面的 → 未来均值回归
          低应计利润 → 盈利有现金流支撑 → 可持续
    公式: -(n_income - n_cashflow_act) / total_assets
    方向: 正值好（低应计 = 高质量盈利）

    数据依赖: income.parquet, cashflow.parquet, balancesheet.parquet
    """
    if income.empty or cashflow.empty or balancesheet.empty:
        print('    [跳过] 数据不完整')
        return pd.DataFrame()

    inc = income[['ts_code', 'ann_date', 'end_date', 'n_income']].copy()
    cf = cashflow[['ts_code', 'end_date', 'n_cashflow_act']].copy()
    bs = balancesheet[['ts_code', 'end_date', 'total_assets']].copy()

    # 合并，ann_date 取 income 的（income 通常最早公告）
    merged = inc.merge(cf, on=['ts_code', 'end_date'], how='inner')
    merged = merged.merge(bs, on=['ts_code', 'end_date'], how='inner')
    merged = merged.dropna(subset=['ann_date'])
    merged = merged[merged['total_assets'] > 0]
    merged = merged.sort_values(['ts_code', 'ann_date'])
    merged = merged.drop_duplicates(subset=['ts_code', 'ann_date'], keep='last')

    merged['accruals'] = -(merged['n_income'] - merged['n_cashflow_act']) / merged['total_assets']

    q = merged['accruals'].quantile([0.005, 0.995])
    merged['accruals'] = merged['accruals'].clip(q.iloc[0], q.iloc[1])

    print(f'    OK: {len(merged):,} 条, {merged["ts_code"].nunique()} 只股票')
    return merged[['ts_code', 'ann_date', 'end_date', 'accruals']]


def build_op_profitability(income: pd.DataFrame,
                           balancesheet: pd.DataFrame) -> pd.DataFrame:
    """
    F2: 营业利润率 (Operating Profitability) — Novy-Marx 2013

    逻辑: 高利润率 → 竞争优势/护城河 → 回报可持续
    公式: operate_profit / total_assets
    方向: 正值好（高OP = 强竞争优势）

    数据依赖: income.parquet, balancesheet.parquet
    """
    if income.empty or balancesheet.empty:
        print('    [跳过] 数据不完整')
        return pd.DataFrame()

    inc = income[['ts_code', 'ann_date', 'end_date', 'operate_profit']].copy()
    bs = balancesheet[['ts_code', 'end_date', 'total_assets']].copy()

    merged = inc.merge(bs, on=['ts_code', 'end_date'], how='inner')
    merged = merged.dropna(subset=['ann_date'])
    merged = merged[merged['total_assets'] > 0]
    merged = merged.sort_values(['ts_code', 'ann_date'])
    merged = merged.drop_duplicates(subset=['ts_code', 'ann_date'], keep='last')

    merged['op_profitability'] = merged['operate_profit'] / merged['total_assets']

    q = merged['op_profitability'].quantile([0.005, 0.995])
    merged['op_profitability'] = merged['op_profitability'].clip(q.iloc[0], q.iloc[1])

    print(f'    OK: {len(merged):,} 条, {merged["ts_code"].nunique()} 只股票')
    return merged[['ts_code', 'ann_date', 'end_date', 'op_profitability']]


def build_asset_growth(balancesheet: pd.DataFrame) -> pd.DataFrame:
    """
    F3: 资产增长率 (Asset Growth) — Cooper 2008

    逻辑: 低资产增长 → 管理层有纪律 → 资本配置高效 → 可持续
    公式: -(total_assets(t) / total_assets(t-4) - 1), 同比4个季度
    方向: 正值好（低增长 = 有纪律）

    数据依赖: balancesheet.parquet
    """
    if balancesheet.empty:
        print('    [跳过] 数据不完整')
        return pd.DataFrame()

    bs = balancesheet[['ts_code', 'ann_date', 'end_date', 'total_assets']].copy()
    bs = bs.dropna(subset=['ann_date', 'total_assets'])
    bs = bs[bs['total_assets'] > 0]
    bs = bs.sort_values(['ts_code', 'end_date', 'ann_date'])
    bs = bs.drop_duplicates(subset=['ts_code', 'end_date'], keep='last')

    bs['total_assets_lag4'] = bs.groupby('ts_code')['total_assets'].shift(4)
    bs['asset_growth'] = -(bs['total_assets'] / bs['total_assets_lag4'] - 1)

    bs = bs.dropna(subset=['asset_growth'])
    q = bs['asset_growth'].quantile([0.005, 0.995])
    bs['asset_growth'] = bs['asset_growth'].clip(q.iloc[0], q.iloc[1])

    print(f'    OK: {len(bs):,} 条, {bs["ts_code"].nunique()} 只股票')
    return bs[['ts_code', 'ann_date', 'end_date', 'asset_growth']]


def build_sue(fina_indicator: pd.DataFrame,
              analyst_consensus: pd.DataFrame) -> pd.DataFrame:
    """
    F4: 盈利惊喜 (SUE / PEAD) — Bernard & Thomas 1989

    逻辑: 超预期 → 盈余后漂移 → alpha有惯性 → 可持续
    公式: SUE = (actual_EPS - consensus_EPS) / std(过去4季度surprise)
    方向: 正值好（持续超预期 = 基本面改善）

    数据依赖: fina_indicator.parquet, analyst_consensus(需含eps预期)
    """
    if fina_indicator.empty:
        print('    [跳过] fina_indicator 为空')
        return pd.DataFrame()

    # 获取实际 EPS
    fi = fina_indicator[['ts_code', 'ann_date', 'end_date', 'eps']].copy()
    fi = fi.dropna(subset=['eps', 'ann_date'])
    fi = fi.sort_values(['ts_code', 'ann_date'])
    fi = fi.drop_duplicates(subset=['ts_code', 'ann_date'], keep='last')

    # 尝试从 analyst_consensus 构建一致预期 EPS
    if analyst_consensus.empty or 'eps' not in analyst_consensus.columns:
        print('    [跳过] analyst_consensus 无 eps 列')
        return pd.DataFrame()

    ac = analyst_consensus[['ts_code', 'report_date', 'eps']].copy()
    ac = ac.dropna(subset=['eps'])
    ac = ac.rename(columns={'eps': 'consensus_eps'})
    # 按 (ts_code, report_date) 汇总一致预期
    consensus = ac.groupby(['ts_code', 'report_date'])['consensus_eps'].mean().reset_index()
    consensus = consensus.sort_values(['ts_code', 'report_date'])

    # 对每只股票, merge_asof 找公告日前最近的一致预期
    surprises = []
    for ts_code, grp in fi.groupby('ts_code'):
        ce_stock = consensus[consensus['ts_code'] == ts_code].sort_values('report_date')
        if ce_stock.empty:
            continue
        merged = pd.merge_asof(
            grp[['ann_date', 'end_date', 'eps']].sort_values('ann_date'),
            ce_stock.rename(columns={'report_date': 'ann_date'}),
            on='ann_date', direction='backward'
        )
        merged['ts_code'] = ts_code
        surprises.append(merged)

    if not surprises:
        print('    [跳过] 无匹配数据')
        return pd.DataFrame()

    sue_df = pd.concat(surprises, ignore_index=True)
    sue_df['surprise'] = sue_df['eps'] - sue_df['consensus_eps']
    sue_df = sue_df.sort_values(['ts_code', 'ann_date'])
    sue_df['surprise_std'] = sue_df.groupby('ts_code')['surprise'].transform(
        lambda x: x.rolling(4, min_periods=2).std()
    )
    sue_df['sue'] = sue_df['surprise'] / sue_df['surprise_std']
    mask = (sue_df['surprise_std'].isna()) | (sue_df['surprise_std'] < 1e-10)
    sue_df.loc[mask, 'sue'] = sue_df.loc[mask, 'surprise']
    sue_df['sue'] = sue_df['sue'].clip(-10, 10)

    print(f'    OK: {len(sue_df):,} 条, {sue_df["ts_code"].nunique()} 只股票')
    return sue_df[['ts_code', 'ann_date', 'end_date', 'sue']]


def build_coverage(analyst_consensus: pd.DataFrame) -> pd.DataFrame:
    """
    F5: 分析师覆盖度 (Coverage Breadth) — Hong & Lim 2002

    逻辑: 低覆盖 → 被市场忽视 → 一旦被发现alpha持续久
    公式: -n_orgs (每季度覆盖的分析师机构数, 取负)
    方向: 正值好（低覆盖 = 被忽视 = 潜在re-rating）

    数据依赖: analyst_consensus.parquet (需含 org_name, quarter)
    """
    if analyst_consensus.empty:
        print('    [跳过] analyst_consensus 为空')
        return pd.DataFrame()

    ac = analyst_consensus.copy()

    # quarter → end_date
    def quarter_to_end(q):
        try:
            year, qnum = str(q)[:4], int(str(q)[-1])
            return pd.Timestamp(f'{year}-{qnum * 3:02d}-30')
        except:
            return pd.NaT

    if 'quarter' not in ac.columns:
        print('    [跳过] 无 quarter 列')
        return pd.DataFrame()

    ac['end_date'] = ac['quarter'].apply(quarter_to_end)
    ac = ac.dropna(subset=['end_date'])

    if 'org_name' not in ac.columns:
        print('    [跳过] 无 org_name 列')
        return pd.DataFrame()

    coverage = ac.groupby(['ts_code', 'end_date']).agg(
        n_orgs=('org_name', 'nunique'),
        report_date_max=('report_date', 'max')
    ).reset_index()
    coverage['ann_date'] = coverage['report_date_max']
    coverage['coverage'] = -coverage['n_orgs'].astype(float)

    print(f'    OK: {len(coverage):,} 条, {coverage["ts_code"].nunique()} 只股票')
    return coverage[['ts_code', 'ann_date', 'end_date', 'coverage']]


# ============================================================
# 因子注册表 — 增删因子改这里 + config.yaml
# ============================================================
# 格式: {name: {builder: func, deps: [data_key, ...], desc: str}}
# builder 接收 deps 对应的 DataFrame，返回 ts_code/ann_date/end_date/{name}
FACTOR_REGISTRY = {
    'accruals': {
        'builder': build_accruals,
        'deps': ['income', 'cashflow', 'balancesheet'],
        'desc': '应计利润 (Sloan 1996)',
    },
    'op_profitability': {
        'builder': build_op_profitability,
        'deps': ['income', 'balancesheet'],
        'desc': '营业利润率 (Novy-Marx 2013)',
    },
    'asset_growth': {
        'builder': build_asset_growth,
        'deps': ['balancesheet'],
        'desc': '资产增长率 (Cooper 2008)',
    },
    'sue': {
        'builder': build_sue,
        'deps': ['fina_indicator', 'analyst_consensus'],
        'desc': '盈利惊喜/PEAD (Bernard & Thomas 1989)',
    },
    'coverage': {
        'builder': build_coverage,
        'deps': ['analyst_consensus'],
        'desc': '分析师覆盖度 (Hong & Lim 2002)',
    },
}


# ============================================================
# 工具函数
# ============================================================

def cross_section_zscore(series: pd.Series, winsorize: float = 3.0) -> pd.Series:
    """截面 MAD-based z-score，比 mean/std 更鲁棒"""
    valid = series.dropna()
    if len(valid) < 30:
        return pd.Series(np.nan, index=series.index)
    med = valid.median()
    mad = (valid - med).abs().median() * 1.4826
    if mad < 1e-10:
        return pd.Series(0.0, index=series.index)
    z = (series - med) / mad
    return z.clip(-winsorize, winsorize)


def forward_fill_to_daily(quarterly_df: pd.DataFrame, trade_dates: list,
                          factor_col: str) -> pd.DataFrame:
    """
    将季度频率因子按 ann_date 前向填充到每日频率。
    使用 merge_asof(by=ts_code) 高效向量化。
    """
    if quarterly_df.empty:
        return pd.DataFrame()

    df = quarterly_df[['ts_code', 'ann_date', factor_col]].dropna(subset=['ann_date']).copy()
    df = df.sort_values(['ts_code', 'ann_date'])
    df = df.drop_duplicates(subset=['ts_code', 'ann_date'], keep='last')

    stocks = df['ts_code'].unique()
    grid = pd.MultiIndex.from_product(
        [sorted(trade_dates), stocks],
        names=['trade_date', 'ts_code']
    ).to_frame(index=False)

    source = df.rename(columns={'ann_date': 'trade_date'})
    grid = grid.sort_values('trade_date')
    source = source.sort_values('trade_date')

    merged = pd.merge_asof(
        grid, source,
        on='trade_date', by='ts_code', direction='backward'
    )
    return merged[['ts_code', 'trade_date', factor_col]]


def get_trade_dates(data_root: Path) -> pd.DatetimeIndex:
    """从 Data/stocks/stocks/ 获取交易日历"""
    stocks_dir = data_root / 'stocks' / 'stocks'
    if not stocks_dir.exists():
        return pd.DatetimeIndex([])

    # 采样一只股票获取日期序列
    sample_files = sorted(stocks_dir.glob('*.csv'))
    if not sample_files:
        return pd.DatetimeIndex([])

    df = pd.read_csv(sample_files[0], usecols=['trade_date'],
                     encoding='utf-8-sig')
    df['trade_date'] = pd.to_datetime(df['trade_date'], format='%Y%m%d', errors='coerce')
    dates = df['trade_date'].dropna().sort_values().unique()
    return pd.DatetimeIndex(dates)


# ============================================================
# 主函数
# ============================================================

def main():
    t0 = time.time()
    print('=' * 60)
    print('Alpha Signal Builder — CNE5之外的Alpha可持续性因子')
    print('=' * 60)

    cfg = load_config()
    paths = cfg['paths']
    data_root = (STAGE1_DIR / Path(paths['data_root'])).resolve()
    tushare_raw = data_root / 'tushare_raw'

    # 从 config 读取启用的因子列表
    alpha_cfg = cfg.get('alpha_signals', {})
    enabled_factors = alpha_cfg.get('factors', list(FACTOR_REGISTRY.keys()))

    print(f'\n启用因子: {enabled_factors}')
    print(f'数据目录: {tushare_raw}')

    # ---- Step 1: 加载原始数据 ----
    print('\n[1] 加载原始数据 (tushare_raw)...')
    raw_data = {
        'income':             load_raw_dir(tushare_raw / 'income', 'income'),
        'cashflow':           load_raw_dir(tushare_raw / 'cashflow', 'cashflow'),
        'balancesheet':       load_raw_dir(tushare_raw / 'balancesheet', 'balancesheet'),
        'fina_indicator':     load_raw_dir(tushare_raw / 'fina_indicator', 'fina_indicator'),
        'analyst_consensus':  load_raw_dir(tushare_raw / 'report_rc', 'report_rc(analyst)'),
    }

    # 交易日历
    trade_dates = get_trade_dates(data_root)
    if len(trade_dates) == 0:
        print('  ERROR: 无法获取交易日历 (Data/stocks/stocks/ 为空?)')
        return
    print(f'  交易日: {trade_dates[0].date()} ~ {trade_dates[-1].date()}, '
          f'{len(trade_dates)} 天')

    # ---- Step 2: 逐个构建因子 ----
    print('\n[2] 构建因子...')
    factor_dailies = {}  # {factor_name: daily_df}

    for name in enabled_factors:
        if name not in FACTOR_REGISTRY:
            print(f'  {name}: 未注册, 跳过')
            continue

        reg = FACTOR_REGISTRY[name]
        print(f'\n  [{name}] {reg["desc"]}')

        # 检查数据依赖
        deps = {d: raw_data.get(d, pd.DataFrame()) for d in reg['deps']}
        missing = [d for d, v in deps.items() if v.empty]
        if missing:
            print(f'    [跳过] 缺少数据: {missing}')
            continue

        # 构建
        quarterly = reg['builder'](**deps)
        if quarterly.empty:
            continue

        # 前向填充到每日
        daily = forward_fill_to_daily(quarterly, trade_dates, name)
        if not daily.empty:
            factor_dailies[name] = daily
            print(f'    日频: {daily.shape}')

    # ---- Step 3: 合并 + z-score ----
    if not factor_dailies:
        print('\n无有效因子, 退出')
        return

    print(f'\n[3] 合并 {len(factor_dailies)} 个因子...')
    all_factors = None
    for name, df in factor_dailies.items():
        if all_factors is None:
            all_factors = df
        else:
            all_factors = all_factors.merge(df, on=['ts_code', 'trade_date'], how='outer')

    factor_cols = list(factor_dailies.keys())
    print(f'  合并后: {all_factors.shape}')

    # 截面 z-score
    print('\n[4] 截面 z-score 标准化...')
    for col in factor_cols:
        all_factors[col] = all_factors.groupby('trade_date')[col].transform(
            cross_section_zscore
        )
        valid = all_factors[col].notna().sum()
        print(f'  {col}: 非空 {valid:,}')

    # ---- Step 4: 输出 ----
    processed_dir = data_root / 'processed'
    processed_dir.mkdir(exist_ok=True)
    output_path = processed_dir / 'alpha_signals.parquet'

    all_factors = all_factors.sort_values(['trade_date', 'ts_code']).reset_index(drop=True)
    all_factors.to_parquet(output_path, index=False)

    elapsed = time.time() - t0
    print(f'\n{"=" * 60}')
    print(f'完成! 输出: {output_path}')
    print(f'  行数: {len(all_factors):,}')
    print(f'  股票: {all_factors["ts_code"].nunique()}')
    print(f'  日期: {all_factors["trade_date"].min().date()} ~ '
          f'{all_factors["trade_date"].max().date()}')
    print(f'  耗时: {elapsed:.1f}s')

    print('\n因子统计 (z-scored):')
    for col in factor_cols:
        s = all_factors[col]
        print(f'  {col:20s}  mean={s.mean():+.3f}  std={s.std():.3f}  '
              f'覆盖={s.notna().mean():.1%}  非空={s.notna().sum():,}')


if __name__ == '__main__':
    main()
