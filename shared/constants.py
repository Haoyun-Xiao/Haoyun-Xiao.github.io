# -*- coding: utf-8 -*-
# shared/constants.py — 跨 Stage 共享常量
# 【组合配置2.0_第二阶段框架专属】
#
# 用途：Stage 1 / Stage 2 共用的文件名、列名映射等常量
# 修改文件名时只需改此处，两边同步生效

from pathlib import Path

# ====== 项目根目录 ======
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# ====== Stage 1 输出文件名 ======
STAGE1_OUTPUTS_DIR = PROJECT_ROOT / 'stage1' / 'outputs'

FINAL_RANKINGS_CSV = 'final_rankings.csv'
FUND_REGISTRY_CSV = 'fund_registry.csv'
FACTOR_PORTRAITS_PKL = 'factor_portraits.pkl'
INDUSTRY_PORTRAITS_PKL = 'industry_portraits.pkl'
DIMENSION_SCORES_PKL = 'dimension_scores.pkl'
DIMENSION_SCORES_CSV = 'dimension_scores.csv'

# ====== Stage 2 输出文件名 ======
STAGE2_OUTPUTS_DIR = PROJECT_ROOT / 'stage2' / 'outputs'

OPTIMIZATION_INPUTS_PKL = 'optimization_inputs.pkl'
PORTFOLIO_WEIGHTS_CSV = 'portfolio_weights.csv'
PORTFOLIO_REPORT_CSV = 'portfolio_report.csv'

# ====== CNE5 正版因子列名映射 ======
# CNE5/ 目录中的英文列名 → 项目统一使用的缩写
CNE5_TO_SHORT = {
    'beta': 'BETA',
    'momentum': 'RSTR',
    'size': 'LNCAP',
    'earnings_yield': 'EARNYILD',
    'growth': 'GROWTH',
    'leverage': 'LEVERAGE',
    'liquidity': 'LIQUIDITY',
    'residual_volatility': 'RESVOL',
    'book_to_price_ratio': 'BTOP',
    'non_linear_size': 'NLSIZE',
}

# 反向映射：缩写 → CNE5 英文列名
SHORT_TO_CNE5 = {v: k for k, v in CNE5_TO_SHORT.items()}

# CNE5 10 因子完整列表（缩写）
CNE5_FACTORS = list(CNE5_TO_SHORT.values())

# 英文缩写 → 中文名称（统一展示用）
SHORT_TO_CN = {
    'BETA': 'Beta系数',
    'RSTR': '动量',
    'LNCAP': '大盘',
    'EARNYILD': '盈利收益率',
    'GROWTH': '成长性',
    'LEVERAGE': '杠杆',
    'LIQUIDITY': '流动性',
    'RESVOL': '残差波动',
    'BTOP': '价值',
    'NLSIZE': '非线性市值',
}

# ====== 数据路径 ======
DATA_DIR = PROJECT_ROOT / 'Data'
CNE5_DIR = PROJECT_ROOT / 'CNE5'
INDEX_WEIGHT_DIR = DATA_DIR / 'index_weight'
FUND_NAV_DIR = DATA_DIR / 'fund_nav'
FUND_PORTFOLIO_DIR = DATA_DIR / 'fund_portfolio_v4'
SW_INDUSTRY_MEMBERS_DIR = DATA_DIR / 'sw_industry_members'
INDEX_DAILY_DIR = DATA_DIR / 'index_daily'
PROCESSED_DIR = DATA_DIR / 'processed'

# Fama-MacBeth 输出
CNE5_FACTOR_RETURNS_PARQUET = 'cne5_factor_returns.parquet'
