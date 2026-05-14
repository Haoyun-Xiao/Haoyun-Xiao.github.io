# -*- coding: utf-8 -*-
# step0_fund_mapping.py — 加载基金池 → 名称匹配 ts_code → 验证数据文件
"""
Phase 0: 基金池加载与代码匹配
输入: 基金池CSV(GBK) + 基金列表.xlsx
输出: stage1/outputs/fund_registry.csv

关键处理:
- 基金池CSV是GBK编码，用glob查找避免终端中文路径问题
- fund_portfolio_v4 文件名不含 .OF 后缀（000001.csv 不是 000001.OF.csv）
- fund_nav 文件名含 .OF 后缀 (000001.OF.csv)
"""

import sys
import os
import glob
from pathlib import Path
import yaml

import pandas as pd
import numpy as np

from helpers import load_config, STAGE1_DIR, OUTPUT_DIR

# 确保输出目录存在
OUTPUT_DIR.mkdir(exist_ok=True)


def find_pool_csv(search_dir: str) -> str:
    """查找基金池CSV（支持中文文件名）"""
    import glob as _glob
    dr = Path(search_dir)
    # 直接在指定目录中搜索（调用者应传入项目根目录）
    base = str(dr) if dr.is_dir() else str(Path.cwd())
    for pattern in ['*配置池*', '*重点*', '*基金池*']:
        matches = _glob.glob(os.path.join(base, pattern))
        if matches:
            return matches[0]
    raise FileNotFoundError(f"No pool CSV found in {base}")


def main():
    cfg = load_config()
    paths = cfg['paths']
    encodings = cfg['encodings']

    # 数据根目录
    data_root = Path(paths['data_root'])
    if not data_root.is_absolute():
        data_root = (STAGE1_DIR / data_root).resolve()
    data_root_str = str(data_root)

    print('=' * 60)
    print('Step 0: 基金池加载与代码匹配')
    print(f'数据根目录: {data_root_str}')
    print('=' * 60)

    # ---- 1. 加载基金池 CSV (GBK) ----
    pool_path = find_pool_csv(str(data_root.parent))
    print(f'\n[1/4] 加载基金池: {os.path.basename(pool_path)}')
    df_pool = pd.read_csv(pool_path, encoding='gbk')

    # 清洗列名
    df_pool.columns = [c.replace('\n', '').replace('\r', '').strip() for c in df_pool.columns]

    # 识别关键列 — 从 config 读取列索引
    step0_cfg = cfg.get('step0', {}).get('pool_csv_columns', {})
    fund_name_idx = step0_cfg.get('fund_name_idx', 3)
    category_idx = step0_cfg.get('category_idx', 1)
    manager_idx = step0_cfg.get('manager_idx', 2)

    fund_names_pool = df_pool.iloc[:, fund_name_idx].str.strip()
    category_labels = df_pool.iloc[:, category_idx].str.strip()
    manager_names = df_pool.iloc[:, manager_idx].str.strip()
    print(f'  基金数量: {len(fund_names_pool)}')
    print(f'  标签列名: {df_pool.columns[category_idx]}')
    print(f'  标签去重: {sorted(category_labels.unique())}')
    print(f'  标签分布:')
    for label in category_labels.value_counts().index:
        print(f'    {label}: {category_labels.value_counts()[label]} 只')

    # ---- 2. 加载基金列表 xlsx 并匹配 ----
    print(f'\n[2/4] 匹配基金代码...')
    flist_path = str(data_root / paths.get('fund_list_xlsx', '基金列表.xlsx'))
    df_flist = pd.read_excel(flist_path)
    fund_name_col = df_flist.columns[1]  # 第二列是基金名称
    fund_code_col = df_flist.columns[0]  # 第一列是基金代码

    name_to_code = {}
    for _, row in df_flist.iterrows():
        name_to_code[str(row[fund_name_col]).strip()] = str(row[fund_code_col]).strip()

    # 匹配
    registry = []
    matched_count = 0
    for i, name in enumerate(fund_names_pool):
        code = name_to_code.get(name)
        if code is None:
            print(f'  [WARN] 未匹配到代码: {name}')
            registry.append({
                'fund_name': name,
                'ts_code': None,
                'category': category_labels.iloc[i],
                'manager': manager_names.iloc[i],
                'has_nav': False,
                'has_portfolio': False,
                'status': 'UNMATCHED',
            })
            continue

        # 检查数据文件
        # NAV: fund_nav/{code}.csv 或 fund_nav/{code去.OF}.csv
        nav_path = data_root / 'fund_nav' / f'{code}.csv'
        has_nav = nav_path.exists()
        if not has_nav:
            base_code = code.replace('.OF', '').replace('.of', '')
            nav_path2 = data_root / 'fund_nav' / f'{base_code}.csv'
            if nav_path2.exists():
                nav_path = nav_path2
                has_nav = True

        # Portfolio: fund_portfolio_v4/{code去掉.OF}.csv
        base_code = code.replace('.OF', '').replace('.of', '')
        pf_path = data_root / 'fund_portfolio_v4' / f'{base_code}.csv'
        has_pf = pf_path.exists()
        # 也尝试带.OF的
        if not has_pf:
            pf_path2 = data_root / 'fund_portfolio_v4' / f'{code}.csv'
            has_pf = pf_path2.exists()
            if has_pf:
                pf_path = pf_path2

        if has_nav and has_pf:
            status = 'READY'
        elif has_nav and not has_pf:
            status = 'NO_PORTFOLIO'
        elif not has_nav and has_pf:
            status = 'NO_NAV'
        else:
            status = 'NO_DATA'

        registry.append({
            'fund_name': name,
            'ts_code': code,
            'category': category_labels.iloc[i],
            'manager': manager_names.iloc[i],
            'nav_file': str(nav_path) if has_nav else None,
            'portfolio_file': str(pf_path) if has_pf else None,
            'has_nav': has_nav,
            'has_portfolio': has_pf,
            'status': status,
        })
        if status == 'READY':
            matched_count += 1

    # ---- 3. 汇总报告 ----
    df_reg = pd.DataFrame(registry)
    print(f'\n[3/4] 匹配结果:')
    print(f'  总基金数: {len(df_reg)}')
    print(f'  名称匹配: {df_reg["ts_code"].notna().sum()}/{len(df_reg)}')
    print(f'  完全就绪(NAV+持仓): {matched_count}/{len(df_reg)}')

    for st in ['READY', 'NO_PORTFOLIO', 'NO_NAV', 'NO_DATA', 'UNMATCHED']:
        cnt = (df_reg['status'] == st).sum()
        if cnt > 0:
            print(f'    {st}: {cnt} 只')

    # 按类别列出
    print(f'\n  各类别数据状况:')
    for cat in sorted(df_reg['category'].unique()):
        sub = df_reg[df_reg['category'] == cat]
        ready = (sub['status'] == 'READY').sum()
        print(f'    {cat}: {ready}/{len(sub)} READY')

    # ---- 4. 保存 ----
    out_path = OUTPUT_DIR / 'fund_registry.csv'
    df_reg.to_csv(out_path, index=False, encoding='utf-8-sig')
    print(f'\n[4/4] 保存到: {out_path}')

    # 同时输出需抓取清单
    need_fetch = df_reg[df_reg['status'].isin(['NO_PORTFOLIO', 'NO_NAV', 'NO_DATA'])]
    if len(need_fetch) > 0:
        fetch_path = OUTPUT_DIR / 'funds_to_fetch.csv'
        need_fetch[['fund_name', 'ts_code', 'category', 'status']].to_csv(
            fetch_path, index=False, encoding='utf-8-sig')
        print(f'  需从 Tushare 抓取: {len(need_fetch)} 只 → {fetch_path}')
        for _, row in need_fetch.iterrows():
            print(f'    [{row["status"]}] {row["fund_name"]} ({row["ts_code"]})')

    return df_reg


if __name__ == '__main__':
    df = main()
    print('\nDone.')
