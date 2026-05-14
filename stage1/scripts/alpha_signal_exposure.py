# -*- coding: utf-8 -*-
# alpha_signal_exposure.py — 穿透基金持仓计算Alpha信号暴露
#
# 依赖:
#   - {data_root}/processed/alpha_signals.parquet (alpha_signal_builder.py 输出)
#   - stage1/outputs/fund_registry.csv (step0 输出)
#   - Data/fund_portfolio_v4/{code}.csv
#
# 输出:
#   - stage1/outputs/fund_alpha_exposure_latest.csv   最新一期暴露
#   - stage1/outputs/fund_alpha_exposure_longterm.csv  长期时间加权暴露
#   - stage1/outputs/alpha_signal_guide.txt            因子解读指南
#
# 因子列表由 alpha_signal_builder.FACTOR_REGISTRY 和 config.yaml 驱动，
# 增删因子时本文件无需修改。

import sys
import os
import time
import warnings
warnings.filterwarnings('ignore')

import pandas as pd
import numpy as np
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import (load_config, STAGE1_DIR, OUTPUT_DIR,
                     match_fund_code_from_portfolio, read_csv_robust)
from alpha_signal_builder import FACTOR_REGISTRY

FACTOR_NAMES_CN = {
    'accruals': '应计利润',
    'op_profitability': '营业利润率',
    'asset_growth': '资产增长率',
    'sue': '盈利惊喜(SUE)',
    'coverage': '分析师覆盖度',
}


def load_portfolio(filepath: str) -> pd.DataFrame:
    """加载单只基金持仓CSV"""
    df = read_csv_robust(filepath)
    df.columns = [c.strip() for c in df.columns]
    df['stk_mkv_ratio'] = pd.to_numeric(df.get('stk_mkv_ratio', 0), errors='coerce')
    df['end_date'] = pd.to_datetime(df.get('end_date', pd.NaT), format='%Y%m%d', errors='coerce')
    if 'ann_date' in df.columns:
        df['ann_date'] = pd.to_datetime(df['ann_date'], format='%Y%m%d', errors='coerce')
    df = df.dropna(subset=['symbol', 'stk_mkv_ratio', 'end_date'])
    df = df[df['stk_mkv_ratio'] > 0]
    return df


def get_complete_holdings(portfolio: pd.DataFrame) -> pd.DataFrame:
    """只保留完整持仓（半年报/年报，持股数>20），过滤季报"""
    grp = portfolio.groupby(['end_date', 'ann_date']).agg(
        n_stocks=('symbol', 'count'),
    ).reset_index()

    # 每个 end_date 只保留持股最多的那条（年报 > Q4季报，半年报 > Q2季报）
    idx = grp.groupby('end_date')['n_stocks'].idxmax()
    best = grp.loc[idx]
    complete_dates = best[best['n_stocks'] > 20]

    result = portfolio.merge(
        complete_dates[['end_date', 'ann_date']],
        on=['end_date', 'ann_date'], how='inner'
    )
    return result


def build_code_map(symbols: np.ndarray, alpha_signals: pd.DataFrame) -> dict:
    """将持仓 symbol 映射到 alpha_signals 的 ts_code。
    symbol 可能是 '300750.SZ' 或 '300750' 格式，统一处理。
    """
    all_codes = set(alpha_signals['ts_code'].unique())
    # 建立 6位纯数字 → 完整 ts_code 的映射
    prefix_map = {}
    for code in all_codes:
        prefix_map[code.split('.')[0]] = code

    code_map = {}
    for sym in symbols:
        sym_str = str(sym)
        # 直接匹配 (XXXXXX.SZ)
        if sym_str in all_codes:
            code_map[sym] = sym_str
        else:
            # 按6位前缀匹配 (XXXXXX)
            prefix = sym_str.split('.')[0] if '.' in sym_str else sym_str
            if prefix in prefix_map:
                code_map[sym] = prefix_map[prefix]
    return code_map


def compute_exposure_one_period(holdings: pd.DataFrame,
                                alpha_signals: pd.DataFrame,
                                factor_cols: list,
                                target_date: pd.Timestamp) -> dict:
    """对单期持仓计算 alpha signal 加权暴露"""
    code_map = build_code_map(holdings['symbol'].unique(), alpha_signals)

    holdings_mapped = holdings.copy()
    holdings_mapped['ts_code'] = holdings_mapped['symbol'].map(code_map)
    holdings_mapped = holdings_mapped.dropna(subset=['ts_code'])

    if holdings_mapped.empty:
        return {}

    # 找 target_date 或之前最近的 alpha signal 日期
    available_dates = np.sort(alpha_signals['trade_date'].unique())
    valid_dates = available_dates[available_dates <= target_date]
    if len(valid_dates) == 0:
        return {}
    nearest_date = valid_dates[-1]

    signal_slice = alpha_signals[alpha_signals['trade_date'] == nearest_date]
    signal_slice = signal_slice.set_index('ts_code')

    merged = holdings_mapped.merge(
        signal_slice[factor_cols].reset_index(),
        on='ts_code', how='left'
    )

    # 匹配率
    matched = merged.dropna(subset=[factor_cols[0]]) if factor_cols else merged
    matched_pct = matched['stk_mkv_ratio'].sum() / merged['stk_mkv_ratio'].sum() \
        if merged['stk_mkv_ratio'].sum() > 0 else 0

    # 加权平均
    result = {'matched_pct': round(matched_pct, 3)}
    total_weight = merged['stk_mkv_ratio'].sum()
    for col in factor_cols:
        if col in merged.columns and total_weight > 0:
            result[col] = (merged[col] * merged['stk_mkv_ratio']).sum() / total_weight
        else:
            result[col] = np.nan

    return result


def write_factor_guide(factor_cols: list):
    """输出因子解读指南（动态生成，基于注册表）"""
    guide_path = OUTPUT_DIR / 'alpha_signal_guide.txt'

    lines = [
        '=' * 60,
        'Alpha 信号因子解读指南',
        '=' * 60,
        '',
        f'本文件解读 {len(factor_cols)} 个 CNE5 之外的 Alpha 信号因子。',
        '这些因子用于评估基金持仓所反映的 alpha 可持续性。',
        '',
        '数值含义: z-score 标准化后的值',
        '  正值 → 基金持仓偏向该因子正向（好的一端）',
        '  负值 → 基金持仓偏向该因子负向（差的一端）',
        '  接近0 → 中性，无显著偏好',
        '',
    ]

    for i, name in enumerate(factor_cols, 1):
        reg = FACTOR_REGISTRY.get(name, {})
        desc = reg.get('desc', FACTOR_NAMES_CN.get(name, name))
        doc = reg.get('builder').__doc__ or ''

        lines.append('-' * 60)
        lines.append(f'{i}. {name} — {desc}')
        lines.append('-' * 60)
        # 提取 docstring 中的说明
        if doc:
            for docline in doc.strip().split('\n'):
                lines.append(f'  {docline.strip()}')
        lines.append('')

    lines.append('=' * 60)
    lines.append('组合解读参考')
    lines.append('=' * 60)
    lines.append('  理想"高质量可持续alpha"持仓: 所有因子正值')
    lines.append('  多个因子为负 → alpha可能来自风格/博弈而非基本面')

    guide_path.write_text('\n'.join(lines), encoding='utf-8')
    print(f'  {guide_path.name}')


def main():
    t0 = time.time()
    print('=' * 60)
    print('Alpha Signal Exposure — 穿透持仓计算Alpha信号暴露')
    print('=' * 60)

    cfg = load_config()
    paths = cfg['paths']
    data_root = (STAGE1_DIR / Path(paths['data_root'])).resolve()
    portfolio_dir = str((STAGE1_DIR / Path(paths['fund_portfolio_dir'])).resolve())
    processed_dir = data_root / 'processed'

    # 因子列表: 从 config 或注册表获取
    alpha_cfg = cfg.get('alpha_signals', {})
    factor_cols = alpha_cfg.get('factors', list(FACTOR_REGISTRY.keys()))
    print(f'因子: {factor_cols}')

    # ---- 先输出解读指南（不依赖数据） ----
    print('\n[0] 生成因子解读指南...')
    write_factor_guide(factor_cols)

    # ---- 加载 alpha signals ----
    alpha_path = processed_dir / 'alpha_signals.parquet'
    if not alpha_path.exists():
        print(f'\n[SKIP] {alpha_path} 不存在, 请先运行 alpha_signal_builder.py')
        print('  (解读指南已生成, 暴露计算等待 alpha_signals 数据)')
        return

    print('\n[1] 加载 alpha signals...')
    alpha_signals = pd.read_parquet(alpha_path)
    alpha_signals['trade_date'] = pd.to_datetime(alpha_signals['trade_date'])
    # 只保留 config 启用的因子列
    available_cols = [c for c in factor_cols if c in alpha_signals.columns]
    if not available_cols:
        print('  ERROR: alpha_signals 中无启用因子列')
        return
    alpha_signals = alpha_signals[['ts_code', 'trade_date'] + available_cols]
    print(f'  {alpha_signals.shape}, 日期: {alpha_signals["trade_date"].min().date()} ~ '
          f'{alpha_signals["trade_date"].max().date()}')

    # ---- 加载基金注册表 ----
    print('\n[2] 加载基金注册表...')
    reg_path = OUTPUT_DIR / 'fund_registry.csv'
    if not reg_path.exists():
        print(f'  ERROR: {reg_path} 不存在, 请先运行 step0')
        return
    registry = pd.read_csv(reg_path, encoding='utf-8-sig')
    ready = registry[registry['status'] == 'READY'].copy()
    print(f'  READY 基金: {len(ready)} 只')

    # ---- 穿透持仓 ----
    print('\n[3] 穿透持仓计算暴露...')
    all_exposures = []

    for idx, fund in ready.iterrows():
        ts_code = fund['ts_code']
        fund_name = fund.get('fund_name', ts_code)
        category = fund.get('category', '')
        manager = fund.get('manager', '')

        pf_path = match_fund_code_from_portfolio(ts_code, portfolio_dir)
        if pf_path is None:
            continue

        try:
            portfolio = load_portfolio(pf_path)
        except Exception:
            continue

        complete = get_complete_holdings(portfolio)
        if complete.empty:
            continue

        periods = complete.groupby(['end_date', 'ann_date']).agg(
            n_stocks=('symbol', 'count')
        ).reset_index()

        for _, period in periods.iterrows():
            holdings = complete[
                (complete['end_date'] == period['end_date']) &
                (complete['ann_date'] == period['ann_date'])
            ]

            exposure = compute_exposure_one_period(
                holdings, alpha_signals, available_cols, period['ann_date'])
            if not exposure:
                continue

            row = {
                '基金名称': fund_name,
                '基金代码': ts_code,
                '投资风格': category,
                '基金经理': manager,
                '报告期': period['end_date'].strftime('%Y-%m-%d'),
                '持股数': period['n_stocks'],
                '匹配度': exposure.get('matched_pct', np.nan),
            }
            for col in available_cols:
                row[col] = exposure.get(col, np.nan)
            all_exposures.append(row)

    if not all_exposures:
        print('  无有效暴露数据')
        return

    df_exposure = pd.DataFrame(all_exposures)
    print(f'  总计: {len(df_exposure)} 条 (基金×报告期)')

    # ---- 输出1: 最新一期暴露 ----
    print('\n[4] 输出最新一期暴露...')
    df_exposure['报告期_dt'] = pd.to_datetime(df_exposure['报告期'])
    latest_idx = df_exposure.groupby('基金代码')['报告期_dt'].idxmax()
    df_latest = df_exposure.loc[latest_idx].drop(columns=['报告期_dt'])
    df_latest = df_latest.sort_values('投资风格')

    latest_path = OUTPUT_DIR / 'fund_alpha_exposure_latest.csv'
    df_latest.to_csv(latest_path, index=False, encoding='utf-8-sig')
    print(f'  {latest_path.name}: {len(df_latest)} 只基金')

    # ---- 输出2: 长期时间加权暴露 ----
    print('\n[5] 计算长期时间加权暴露...')
    half_life_months = alpha_cfg.get('exposure', {}).get('time_weight_half_life', 12)
    max_years = alpha_cfg.get('exposure', {}).get('max_years', 2)

    cutoff = pd.Timestamp.now() - pd.DateOffset(years=max_years)
    df_recent = df_exposure[df_exposure['报告期_dt'] >= cutoff].copy()

    longterm_rows = []
    for ts_code, grp in df_recent.groupby('基金代码'):
        grp = grp.sort_values('报告期_dt')
        latest_date = grp['报告期_dt'].max()

        months_diff = (latest_date - grp['报告期_dt']).dt.days / 30.44
        weights = np.power(2, -months_diff / half_life_months)
        weights = weights / weights.sum()

        row = {
            '基金名称': grp['基金名称'].iloc[0],
            '基金代码': ts_code,
            '投资风格': grp['投资风格'].iloc[0],
            '基金经理': grp['基金经理'].iloc[0],
            '数据期数': len(grp),
        }
        for col in available_cols:
            if grp[col].isna().all():
                row[col] = np.nan
            else:
                # 剔除 NaN 后重新归一化权重
                valid = grp[col].notna().values
                valid_weights = weights[valid]
                valid_weights = valid_weights / valid_weights.sum()
                row[col] = np.nansum(grp[col].values[valid] * valid_weights)
        longterm_rows.append(row)

    df_longterm = pd.DataFrame(longterm_rows)
    df_longterm = df_longterm.sort_values('投资风格')

    longterm_path = OUTPUT_DIR / 'fund_alpha_exposure_longterm.csv'
    df_longterm.to_csv(longterm_path, index=False, encoding='utf-8-sig')
    print(f'  {longterm_path.name}: {len(df_longterm)} 只基金')

    elapsed = time.time() - t0
    print(f'\n{"=" * 60}')
    print(f'完成! 耗时: {elapsed:.1f}s')

    # 打印摘要
    print('\n最新暴露摘要 (按投资风格):')
    for style, grp in df_latest.groupby('投资风格'):
        print(f'\n  [{style}] ({len(grp)} 只)')
        for col in available_cols:
            vals = grp[col].dropna()
            if len(vals) > 0:
                print(f'    {col:20s}: '
                      f'均值={vals.mean():+.2f}  '
                      f'范围=[{vals.min():+.2f}, {vals.max():+.2f}]')


if __name__ == '__main__':
    main()
