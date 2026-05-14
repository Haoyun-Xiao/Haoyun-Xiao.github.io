# -*- coding: utf-8 -*-
# step3_composite_ranking.py — 综合打分与分类排名
"""
Phase 3: 加权综合打分 + 类别内排名
输入: dimension_scores.pkl + fund_registry.csv
输出: final_rankings.csv
"""

import sys
import os
from pathlib import Path
import pickle
import warnings
warnings.filterwarnings('ignore')

import pandas as pd
import numpy as np

from helpers import load_config, STAGE1_DIR, OUTPUT_DIR


def main(as_of_date=None):
    cfg = load_config()
    ranking_cfg = cfg['ranking']

    perf_cfg = cfg.get('performance_dimensions', {})
    weights = perf_cfg.get('weights', {})
    enabled = list(weights.keys())
    print('=' * 60)
    print('Step 3: 业绩四维度综合排名 (Performance Mode)')
    print(f'维度权重: {weights}')
    if as_of_date is not None:
        print(f'as_of_date: {as_of_date.date()}')
    print('=' * 60)

    # ---- 加载 ----
    reg_path = OUTPUT_DIR / 'fund_registry.csv'
    df_reg = pd.read_csv(reg_path, encoding='utf-8-sig')

    # 根据 as_of_date 选择截面文件
    if as_of_date is not None:
        date_suffix = as_of_date.strftime("%Y%m%d")
        scores_path = OUTPUT_DIR / f'dimension_scores_{date_suffix}.pkl'
    else:
        scores_path = OUTPUT_DIR / 'dimension_scores.pkl'

    if not scores_path.exists():
        raise FileNotFoundError(f"请先运行 step2: {scores_path}")
    with open(scores_path, 'rb') as f:
        all_scores = pickle.load(f)

    # ---- 合并所有维度得分 ----
    # 从 fund_registry 开始
    df_out = df_reg[df_reg['status'] == 'READY'][['ts_code', 'fund_name', 'category', 'manager']].copy()
    df_out = df_out.set_index('ts_code')

    valid_dims = []
    for dim_name in enabled:
        if dim_name not in all_scores:
            print(f'  [WARN] 维度 {dim_name} 无数据，跳过')
            continue
        df_dim = all_scores[dim_name]
        score_col = f'{dim_name}_score'
        raw_col = f'{dim_name}_raw'

        if score_col in df_dim.columns:
            df_out[score_col] = df_dim[score_col]
            if raw_col in df_dim.columns:
                df_out[raw_col] = df_dim[raw_col]
            valid_dims.append(dim_name)
        else:
            print(f'  [WARN] 维度 {dim_name} 缺少 {score_col} 列')

    print(f'\n有效维度: {valid_dims}')
    print(f'共有基金: {len(df_out)} 只')

    # ---- 加权综合 ----
    # 归一化权重
    active_weights = {d: w for d, w in weights.items() if d in valid_dims}
    w_sum = sum(active_weights.values())
    if w_sum > 0:
        active_weights = {d: w / w_sum for d, w in active_weights.items()}

    df_out['composite_score'] = 0.0
    for dim_name, w in active_weights.items():
        score_col = f'{dim_name}_score'
        if score_col in df_out.columns:
            # 缺失维度不默认填充50，而是不贡献分数（保持NaN传播）
            df_out['composite_score'] += w * df_out[score_col]

    # ---- 类别内排名 ----
    df_out['rank'] = np.nan
    df_out['confidence'] = 'normal'

    if ranking_cfg['within_category']:
        for cat, grp in df_out.groupby('category'):
            n_peers = len(grp)
            ranks = grp['composite_score'].rank(ascending=False, method='min')
            df_out.loc[grp.index, 'rank'] = ranks
            if n_peers < ranking_cfg.get('low_confidence_threshold', 5):
                df_out.loc[grp.index, 'confidence'] = 'low_peer_count'
            print(f'\n--- {cat} ({n_peers} 只) ---')
            cat_sorted = grp.sort_values('composite_score', ascending=False)
            for i, (idx, row) in enumerate(cat_sorted.iterrows()):
                # 跳过 composite_score 为 NaN 的基金（数据不足）
                if pd.isna(row['composite_score']):
                    continue
                flag = ' ★' if i == 0 else ''
                dim_detail = ' | '.join(
                    f'{d}={row.get(f"{d}_score", np.nan):.1f}' for d in valid_dims
                )
                rank_val = int(ranks.loc[idx]) if pd.notna(ranks.loc[idx]) else 'N/A'
                print(f'  #{rank_val} {row["fund_name"]} ({row["manager"]}) '
                      f'综合={row["composite_score"]:.1f}{flag}')
                if i == 0:
                    print(f'     {dim_detail}')
    else:
        ranks = df_out['composite_score'].rank(ascending=False, method='min')
        df_out['rank'] = ranks
        print('\n--- 全量排名 ---')
        for idx, row in df_out.sort_values('composite_score', ascending=False).iterrows():
            if pd.isna(row['composite_score']):
                continue
            rank_val = int(row['rank']) if pd.notna(row['rank']) else 'N/A'
            print(f'  #{rank_val} [{row["category"]}] {row["fund_name"]} '
                  f'综合={row["composite_score"]:.1f}')

    # ---- 保存 ----
    df_out = df_out.reset_index()
    # 排序
    df_out = df_out.sort_values(['category', 'rank'])

    # 根据 as_of_date 选择输出文件名
    if as_of_date is not None:
        date_suffix = as_of_date.strftime("%Y%m%d")
        out_path = OUTPUT_DIR / f'final_rankings_{date_suffix}.csv'
    else:
        out_path = OUTPUT_DIR / 'final_rankings.csv'
    df_out.to_csv(out_path, index=False, encoding='utf-8-sig')
    print(f'\n保存: {out_path}')
    print(f'列: {list(df_out.columns)}')

    # 简要统计
    print(f'\n===== 统计摘要 =====')
    for dim_name in valid_dims:
        score_col = f'{dim_name}_score'
        if score_col in df_out.columns:
            vals = df_out[score_col].dropna()
            print(f'  {dim_name}: mean={vals.mean():.1f}, std={vals.std():.1f}, '
                  f'range=[{vals.min():.1f}, {vals.max():.1f}]')
    comp = df_out['composite_score'].dropna()
    print(f'  综合: mean={comp.mean():.1f}, std={comp.std():.1f}, '
          f'range=[{comp.min():.1f}, {comp.max():.1f}]')

    return df_out


if __name__ == '__main__':
    main()
    print('\nDone.')
