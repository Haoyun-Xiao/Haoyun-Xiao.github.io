# -*- coding: utf-8 -*-
# step1_factor_portrait.py — 穿透持仓计算基金因子画像
"""
Phase 1: 对每只基金，穿透持仓（年报/半年报完整 + 季报前十大模拟补全），计算加权平均因子暴露和行业分布

输入:
  - fund_registry.csv (来自 step0)
  - fund_portfolio_v4/{code}.csv (不含 .OF 后缀)
  - factor_exposure.parquet (个股日频因子暴露 + SW_IND)

输出:
  - stage1/outputs/factor_portraits.pkl  (dict: ts_code → DataFrame)
  - stage1/outputs/industry_portraits.pkl (dict: ts_code → DataFrame)

算法:
  完整持仓: F_{f,k,t} = SUM_i (w_{i,t} * factor_{i,k,t}) / SUM_i (w_{i,t})
  季报补全: top10 固定权重 + 先验完整持仓按比例缩放补全剩余

六期报告独立开关 (config.yaml → step1.enabled_reports):
  q1_quarterly  (3/31,  前十大 → 模拟)
  q2_quarterly  (6/30,  前十大 → 模拟, ann_date在7月)
  semi_annual   (6/30,  完整持仓, ann_date在8月底)
  q3_quarterly  (9/30,  前十大 → 模拟)
  q4_quarterly  (12/31, 前十大 → 模拟, ann_date在1月)
  annual        (12/31, 完整持仓, ann_date在3月底)
"""

import sys
import os
from pathlib import Path
import pickle
import warnings
warnings.filterwarnings('ignore')

import pandas as pd
import numpy as np
from tqdm import tqdm

from helpers import load_config, STAGE1_DIR, OUTPUT_DIR

# 【组合配置2.0_第二阶段框架专属】新增 CNE5 适配器支持
import sys
_project_root = STAGE1_DIR.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))


def load_portfolio(filepath: str) -> pd.DataFrame:
    """加载单只基金的持仓CSV，返回清洗后的持仓表"""
    try:
        df = pd.read_csv(filepath, encoding='utf-8-sig')
    except Exception:
        df = pd.read_csv(filepath, encoding='gbk')

    df.columns = [c.strip() for c in df.columns]
    # 关键列: symbol, stk_mkv_ratio, end_date
    required = ['symbol', 'stk_mkv_ratio', 'end_date']
    for c in required:
        if c not in df.columns:
            raise ValueError(f"Column {c} not found in {filepath}, available: {list(df.columns)}")

    # 确保类型
    df['stk_mkv_ratio'] = pd.to_numeric(df['stk_mkv_ratio'], errors='coerce')
    df['end_date'] = pd.to_datetime(df['end_date'], format='%Y%m%d', errors='coerce')

    # 过滤无效行
    df = df.dropna(subset=['symbol', 'stk_mkv_ratio', 'end_date'])
    df = df[df['stk_mkv_ratio'] > 0]

    return df


def get_enabled_report_dates(portfolio: pd.DataFrame, enabled_reports: dict,
                             top10_threshold: int = 20) -> list:
    """
    根据 config 的 enabled_reports 过滤，返回
    (end_date, ann_date, report_type, needs_simulation) 列表。

    6/30 和 12/31 在数据中有两条记录（ann_date 不同）:
      - ann_date 在 7月 → Q2季报（前十大）→ 需模拟
      - ann_date 在 8月底 → 半年报（完整持仓但缺前十大）→ 补回前十大后直接用
      - ann_date 在 1月 → Q4季报（前十大）→ 需模拟
      - ann_date 在 3月底 → 年报（完整持仓但缺前十大）→ 补回前十大后直接用

    注意：半年报/年报数据中前十大重仓股已被移除，不能按持股数量区分。
    改用 ann_date 月份区分报告类型。
    """
    results = []
    # 按 (end_date, ann_date) 分组，处理同一 end_date 的多条记录
    for (ed, ad), grp in portfolio.groupby(['end_date', 'ann_date']):
        month = ed.month
        ann_month = ad.month

        if month == 3:
            if not enabled_reports.get('q1_quarterly', False):
                continue
            results.append((ed, ad, 'q1_quarterly', True))

        elif month == 9:
            if not enabled_reports.get('q3_quarterly', False):
                continue
            results.append((ed, ad, 'q3_quarterly', True))

        elif month == 6:
            # 区分 Q2季报 vs 半年报：按 ann_date 月份
            if ann_month <= 7:
                if not enabled_reports.get('q2_quarterly', False):
                    continue
                results.append((ed, ad, 'q2_quarterly', True))
            else:
                if not enabled_reports.get('semi_annual', False):
                    continue
                results.append((ed, ad, 'semi_annual', False))

        elif month == 12:
            # 区分 Q4季报 vs 年报：按 ann_date 月份
            if ann_month <= 2:
                if not enabled_reports.get('q4_quarterly', False):
                    continue
                results.append((ed, ad, 'q4_quarterly', True))
            else:
                if not enabled_reports.get('annual', False):
                    continue
                results.append((ed, ad, 'annual', False))

    results.sort(key=lambda x: (x[0], x[1]))  # 按 end_date, ann_date 排序
    return results


def simulate_quarterly_holdings(quarterly_top10: pd.DataFrame,
                                prior_full: pd.DataFrame) -> pd.DataFrame:
    """
    用前十大持仓 + 先验完整持仓模拟补全。

    算法:
      1. top10 权重保持不变
      2. 剩余权重 = 100% - top10合计
      3. 先验中非top10的股票按原始比例缩放到剩余权重

    Args:
        quarterly_top10: DataFrame with [symbol, stk_mkv_ratio]
        prior_full: DataFrame with [symbol, stk_mkv_ratio] (完整持仓)

    Returns:
        DataFrame with [symbol, stk_mkv_ratio] (模拟完整持仓)
    """
    top10_symbols = set(quarterly_top10['symbol'])
    top10_total = quarterly_top10['stk_mkv_ratio'].sum()
    remaining_weight = max(0, 100.0 - top10_total)

    # 先验中非top10部分
    prior_non_top10 = prior_full[~prior_full['symbol'].isin(top10_symbols)].copy()
    prior_sum = prior_non_top10['stk_mkv_ratio'].sum()

    if prior_sum > 0 and remaining_weight > 0:
        scale = remaining_weight / prior_sum
        prior_non_top10['stk_mkv_ratio'] = prior_non_top10['stk_mkv_ratio'] * scale
    else:
        prior_non_top10 = prior_non_top10[['symbol', 'stk_mkv_ratio']].head(0)

    simulated = pd.concat([
        quarterly_top10[['symbol', 'stk_mkv_ratio']],
        prior_non_top10[['symbol', 'stk_mkv_ratio']]
    ], ignore_index=True)
    return simulated


def supplement_full_with_top10(full_holdings: pd.DataFrame,
                                portfolio: pd.DataFrame,
                                end_date, full_ann_date) -> pd.DataFrame:
    """
    半年报/年报持仓缺失前十大重仓股，从对应季报中补回。

    6/30 半年报 (ann_date在8月底) ← 从 Q2季报 (ann_date在7月) 取前十大
    12/31 年报 (ann_date在3月底) ← 从 Q4季报 (ann_date在1月) 取前十大
    """
    same_date = portfolio[portfolio['end_date'] == end_date]
    other_ann = same_date[same_date['ann_date'] != full_ann_date]
    if len(other_ann) == 0:
        return full_holdings

    # 季报的 ann_date 更早
    q_ann = other_ann['ann_date'].min()
    q_holdings = other_ann[
        (other_ann['ann_date'] == q_ann) &
        (other_ann['stk_mkv_ratio'] > 0)
    ]

    if len(q_holdings) == 0:
        return full_holdings

    existing_symbols = set(full_holdings['symbol'])
    new_stocks = q_holdings[~q_holdings['symbol'].isin(existing_symbols)]

    if len(new_stocks) > 0:
        return pd.concat([full_holdings, new_stocks], ignore_index=True)
    return full_holdings


def find_nearest_factor_date(target_date, factor_dates: pd.DatetimeIndex, tolerance_days: int = 3):
    """在因子数据日期中找最近交易日"""
    if target_date in factor_dates:
        return target_date

    # 向前找 (<= target)
    before = factor_dates[factor_dates <= target_date]
    if len(before) > 0:
        nearest = before[-1]
        if (target_date - nearest).days <= tolerance_days:
            return nearest

    # 向后找 (> target)
    after = factor_dates[factor_dates > target_date]
    if len(after) > 0:
        nearest = after[0]
        if (nearest - target_date).days <= tolerance_days:
            return nearest

    return None


def compute_fund_portrait_one_report(holdings: pd.DataFrame,
                                     factor_exposure: pd.DataFrame,
                                     cne5_factors: list,
                                     date_tolerance: int,
                                     target_date=None) -> dict:
    """
    对单一报告期，计算基金的因子暴露和行业分布
    holdings: 该报告日的持仓 (columns: symbol, stk_mkv_ratio)
    target_date: 报告期截止日（模拟持仓时 holdings 可能没有 end_date 列）
    """
    if target_date is None:
        target_date = holdings['end_date'].iloc[0]

    factor_dates = pd.to_datetime(factor_exposure['trade_date'].unique())
    nearest_date = find_nearest_factor_date(target_date, factor_dates, date_tolerance)

    if nearest_date is None:
        # 放宽容差到7天
        nearest_date = find_nearest_factor_date(target_date, factor_dates, 7)
    if nearest_date is None:
        return {'end_date': target_date, 'matched_pct': 0, 'error': 'no_factor_date'}

    # 获取该日期的因子数据
    fe_day = factor_exposure[factor_exposure['trade_date'] == nearest_date].copy()
    fe_day = fe_day.set_index('ts_code')

    # 匹配持仓股票
    weights = []
    weight_pcts = []
    factor_vals = {f: [] for f in cne5_factors}
    industries = []

    total_weight = holdings['stk_mkv_ratio'].sum()
    if total_weight == 0:
        return {'end_date': target_date, 'matched_pct': 0, 'error': 'zero_weight'}

    for _, row in holdings.iterrows():
        sym = row['symbol']
        weight_pct = row['stk_mkv_ratio']
        weight = weight_pct / total_weight

        if sym in fe_day.index:
            weights.append(weight)
            weight_pcts.append(weight_pct)
            stock_fe = fe_day.loc[sym]
            for f in cne5_factors:
                val = stock_fe[f]
                factor_vals[f].append((weight, float(val) if pd.notna(val) else None))
            ind = stock_fe.get('SW_IND', '未知')
            industries.append({'weight': weight, 'industry': ind})

    if len(weights) == 0:
        return {'end_date': target_date, 'matched_pct': 0, 'error': 'no_stock_matched'}

    matched_total = sum(weights)
    result = {
        'end_date': target_date,
        'factor_date': nearest_date,
        'matched_pct': matched_total,
        'n_stocks_held': len(holdings),
        'n_stocks_matched': len(weights),
    }
    for f in cne5_factors:
        entries = factor_vals[f]
        valid_entries = [(w, v) for w, v in entries if v is not None]
        if valid_entries:
            sum_wv = sum(w * v for w, v in valid_entries)
            sum_w = sum(w for w, v in valid_entries)
            result[f] = sum_wv / sum_w if sum_w > 0 else np.nan
            result[f'{f}_coverage'] = sum_w / matched_total
        else:
            result[f] = np.nan
            result[f'{f}_coverage'] = 0.0

    # 行业分布
    ind_weights = {}
    for entry in industries:
        ind = entry['industry']
        ind_weights[ind] = ind_weights.get(ind, 0) + entry['weight'] / matched_total
    result.update({f'ind_{k}': v for k, v in ind_weights.items()})

    return result


def main():
    cfg = load_config()
    paths = cfg['paths']
    step1_cfg = cfg['step1']
    cne5_factors = step1_cfg['cne5_factors']
    date_tolerance = step1_cfg['date_tolerance_days']
    max_lookback = step1_cfg['max_lookback_years']

    # 新增配置段
    enabled_reports = step1_cfg.get('enabled_reports', {
        'q1_quarterly': True, 'q2_quarterly': True, 'semi_annual': True,
        'q3_quarterly': True, 'q4_quarterly': True, 'annual': True,
    })
    sim_cfg = step1_cfg.get('quarterly_simulation', {})
    min_top10_cov = sim_cfg.get('min_top10_weight_pct', 15.0)

    # 解析数据路径
    data_root = Path(paths['data_root'])
    if not data_root.is_absolute():
        data_root = (STAGE1_DIR / data_root).resolve()

    # 统计启用的报告类型
    enabled_types = [k for k, v in enabled_reports.items() if v]

    print('=' * 60)
    print('Step 1: 穿透持仓 → 基金因子画像')
    print(f'因子列表: {cne5_factors}')
    print(f'日期容差: ±{date_tolerance} 天')
    print(f'启用报告: {enabled_types}')
    print(f'季报模拟: method={sim_cfg.get("method", "prior_scale")}, '
          f'min_top10={min_top10_cov}%')
    print('=' * 60)

    # ---- 加载 fund_registry ----
    reg_path = OUTPUT_DIR / 'fund_registry.csv'
    if not reg_path.exists():
        raise FileNotFoundError(f"请先运行 step0: {reg_path}")
    df_reg = pd.read_csv(reg_path, encoding='utf-8-sig')
    ready_funds = df_reg[df_reg['status'] == 'READY']
    print(f'\n就绪基金: {len(ready_funds)}/{len(df_reg)} 只')

    # ---- 加载因子暴露数据 ----
    # 【组合配置2.0_第二阶段框架专属】支持 CNE5 正版数据源
    use_cne5 = paths.get('use_cne5', False)
    if use_cne5:
        from Data.cne5_adapter import load_cne5_exposure
        cne5_dir = paths.get('cne5_dir', '../CNE5')
        print(f'加载 CNE5 正版因子暴露: {cne5_dir}')
        cutoff = pd.Timestamp.now() - pd.DateOffset(years=max_lookback + 1)
        factor_exposure = load_cne5_exposure(
            start_date=cutoff.strftime('%Y%m%d'),
            end_date=pd.Timestamp.now().strftime('%Y%m%d'),
            factors=cne5_factors,
            include_industry=True,
        )
        print(f'  shape: {factor_exposure.shape}')
        if not factor_exposure.empty:
            print(f'  date range: {factor_exposure["trade_date"].min().date()} ~ {factor_exposure["trade_date"].max().date()}')
            print(f'  stocks: {factor_exposure["ts_code"].nunique()}')
    else:
        fe_path = data_root / paths['factor_exposure']
        print(f'加载因子暴露数据: {fe_path}')
        factor_exposure = pd.read_parquet(fe_path)
        factor_exposure['trade_date'] = pd.to_datetime(factor_exposure['trade_date'])
        print(f'  shape: {factor_exposure.shape}')
        print(f'  date range: {factor_exposure["trade_date"].min().date()} ~ {factor_exposure["trade_date"].max().date()}')
        print(f'  stocks: {factor_exposure["ts_code"].nunique()}')

    # 验证因子列存在
    missing_factors = [f for f in cne5_factors if f not in factor_exposure.columns]
    if missing_factors:
        raise ValueError(f"Missing factors in factor_exposure: {missing_factors}")
    if 'SW_IND' not in factor_exposure.columns:
        print('  [WARN] SW_IND 列不存在，跳过行业分类')
    print()

    # ---- 遍历每只基金 ----
    portfolio_dir = data_root / paths['fund_portfolio_dir']
    factor_portraits = {}
    industry_portraits = {}
    all_errors = []
    sim_stats = {'total_simulated': 0, 'total_full': 0, 'skipped_low_cov': 0}

    cutoff = pd.Timestamp.now() - pd.DateOffset(years=max_lookback)

    for _, fund_row in tqdm(ready_funds.iterrows(), total=len(ready_funds),
                            desc='穿透持仓'):
        ts_code = fund_row['ts_code']
        pf_file = fund_row['portfolio_file']

        # 加载持仓
        portfolio = load_portfolio(pf_file)
        # 解析 ann_date 用于区分同一 end_date 的不同报告
        portfolio['ann_date'] = pd.to_datetime(
            portfolio['ann_date'], format='%Y%m%d', errors='coerce')

        # 获取启用的报告日期
        report_info = get_enabled_report_dates(portfolio, enabled_reports)
        if not report_info:
            all_errors.append({'ts_code': ts_code, 'error': 'no_enabled_reports'})
            continue

        # 过滤到 max_lookback 年内
        report_info = [r for r in report_info if r[0] >= cutoff]
        if not report_info:
            all_errors.append({'ts_code': ts_code, 'error': 'no_reports_in_lookback'})
            continue

        # 收集所有完整持仓报告 (end_date, ann_date) 用于模拟先验查找
        full_report_keys = [(ed, ad) for ed, ad, rtype, sim in report_info if not sim]

        # 对每个报告期计算因子暴露
        portrait_rows = []
        industry_rows = []

        for end_date, ann_date, report_type, needs_simulation in report_info:
            # 用 (end_date, ann_date) 精确选择该条报告的持仓
            holdings = portfolio[
                (portfolio['end_date'] == end_date) &
                (portfolio['ann_date'] == ann_date)
            ].copy()

            if needs_simulation:
                # 季报: 前十大 → 模拟补全
                if holdings['stk_mkv_ratio'].sum() < min_top10_cov:
                    sim_stats['skipped_low_cov'] += 1
                    continue

                # 找最近的完整持仓报告作为先验
                prior_key = None
                for fk in reversed(full_report_keys):
                    if fk[0] < end_date or (fk[0] == end_date and fk[1] < ann_date):
                        prior_key = fk
                        break

                if prior_key is None:
                    # 尝试从 portfolio 中找更早的完整持仓（按持股数量判断）
                    older = portfolio[portfolio['end_date'] < end_date]
                    for od in sorted(older['end_date'].unique(), reverse=True):
                        sub_od = older[older['end_date'] == od]
                        # 取持股最多的那条 ann_date（完整持仓）
                        for oad in sorted(sub_od['ann_date'].unique(), reverse=True):
                            sub_ad = sub_od[sub_od['ann_date'] == oad]
                            if len(sub_ad[sub_ad['stk_mkv_ratio'] > 0]) > 20:
                                prior_key = (od, oad)
                                break
                        if prior_key:
                            break

                if prior_key is None:
                    # 无先验完整持仓 → 直接用原始持仓计算（不做模拟）
                    # 适用于持仓极度集中的基金
                    needs_simulation = False
                    sim_stats['total_full'] += 1
                else:
                    prior = portfolio[
                        (portfolio['end_date'] == prior_key[0]) &
                        (portfolio['ann_date'] == prior_key[1])
                    ]
                    prior = prior[prior['stk_mkv_ratio'] > 0]
                    # 先验完整持仓也需补回前十大
                    prior = supplement_full_with_top10(
                        prior, portfolio, prior_key[0], prior_key[1])
                    holdings = simulate_quarterly_holdings(holdings, prior)
                    sim_stats['total_simulated'] += 1
            else:
                sim_stats['total_full'] += 1
                # 半年报/年报缺失前十大 → 从对应季报补回
                if report_type in ('semi_annual', 'annual'):
                    n_before = len(holdings)
                    holdings = supplement_full_with_top10(
                        holdings, portfolio, end_date, ann_date)
                    if len(holdings) > n_before:
                        sim_stats['supplemented'] = sim_stats.get('supplemented', 0) + 1

            # 计算因子画像
            result = compute_fund_portrait_one_report(
                holdings, factor_exposure, cne5_factors, date_tolerance,
                target_date=end_date
            )

            if 'error' in result:
                all_errors.append({'ts_code': ts_code, 'end_date': end_date,
                                   'error': result['error']})
                continue

            # 因子暴露行 — 用 end_date + report_type 做唯一标识
            portrait_row = {
                'end_date': end_date,
                'ann_date': ann_date,
                'factor_date': result['factor_date'],
                'matched_pct': result['matched_pct'],
                'report_type': report_type,
                'is_simulated': needs_simulation,
            }
            for f in cne5_factors:
                portrait_row[f] = result[f]
            portrait_rows.append(portrait_row)

            # 行业分布行
            ind_row = {
                'end_date': end_date,
                'ann_date': ann_date,
                'report_type': report_type,
                'is_simulated': needs_simulation,
            }
            for k, v in result.items():
                if k.startswith('ind_'):
                    ind_row[k] = v
            industry_rows.append(ind_row)

        if portrait_rows:
            df_portrait = pd.DataFrame(portrait_rows)
            # 对同一 end_date 的多条记录，用 report_type 区分
            df_portrait = df_portrait.set_index(
                ['end_date', 'report_type']).sort_index()
            factor_portraits[ts_code] = df_portrait

        if industry_rows:
            df_industry = pd.DataFrame(industry_rows)
            df_industry = df_industry.set_index(
                ['end_date', 'report_type']).sort_index()
            industry_portraits[ts_code] = df_industry

    # ---- 汇总 ----
    print(f'\n===== 汇总 =====')
    print(f'成功计算因子画像: {len(factor_portraits)}/{len(ready_funds)} 只基金')
    print(f'  完整持仓报告: {sim_stats["total_full"]} 期')
    print(f'  补回前十大: {sim_stats.get("supplemented", 0)} 期')
    print(f'  模拟补全季报: {sim_stats["total_simulated"]} 期')
    print(f'  跳过(覆盖率过低): {sim_stats["skipped_low_cov"]} 期')

    if all_errors:
        print(f'警告/错误: {len(all_errors)} 条')
        for e in all_errors[:10]:
            print(f'  {e}')

    # 展示样本
    if factor_portraits:
        sample_code = list(factor_portraits.keys())[0]
        print(f'\n样本因子画像 [{sample_code}]:')
        print(factor_portraits[sample_code].round(3).to_string())

    # ---- 保存 ----
    with open(OUTPUT_DIR / 'factor_portraits.pkl', 'wb') as f:
        pickle.dump(factor_portraits, f)
    with open(OUTPUT_DIR / 'industry_portraits.pkl', 'wb') as f:
        pickle.dump(industry_portraits, f)
    print(f'\n保存: factor_portraits.pkl ({len(factor_portraits)} 只)')
    print(f'保存: industry_portraits.pkl ({len(industry_portraits)} 只)')

    return factor_portraits, industry_portraits


if __name__ == '__main__':
    fp, ip = main()
    print('\nDone.')
