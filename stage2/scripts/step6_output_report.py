# -*- coding: utf-8 -*-
# step6_output_report.py — 输出组合报告与可视化
# 【组合配置2.0_第二阶段框架专属】

import os
import sys
import pickle
import warnings
warnings.filterwarnings('ignore')

import numpy as np
import pandas as pd
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
STAGE2_DIR = SCRIPT_DIR.parent
OUTPUT_DIR = STAGE2_DIR / 'outputs'
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(STAGE2_DIR.parent))

from stage2.scripts.helpers import load_config, resolve_path, OUTPUT_DIR as _OD
from shared.constants import STAGE2_OUTPUTS_DIR


def load_results():
    """加载优化结果"""
    weights_path = OUTPUT_DIR / 'portfolio_weights.csv'
    inputs_path = OUTPUT_DIR / 'optimization_inputs.pkl'

    if not weights_path.exists():
        raise FileNotFoundError(f"请先运行 step5: {weights_path}")

    weights_df = pd.read_csv(weights_path, encoding='utf-8-sig')

    with open(inputs_path, 'rb') as f:
        inputs = pickle.load(f)

    return weights_df, inputs


def generate_report(weights_df, inputs):
    """生成组合报告"""
    fund_info = inputs.get('fund_info')
    E = inputs.get('E') or inputs.get('alpha_vector')
    cov = inputs.get('covariance') or inputs.get('cov_matrix')
    factor_exp = inputs.get('factor_exposure')
    industry_exp = inputs.get('industry_exposure')
    bench_data = inputs.get('benchmark_exposure') or inputs.get('benchmark', {})
    if isinstance(bench_data, dict):
        bench_factor = bench_data.get('factor_exposure', bench_data.get('factor', pd.Series()))
        bench_industry = bench_data.get('industry_exposure', bench_data.get('industry', pd.Series()))
    else:
        bench_factor = inputs.get('benchmark_factor', pd.Series())
        bench_industry = inputs.get('benchmark_industry', pd.Series())

    # 按权重排序
    w = weights_df.set_index('ts_code')['weight']

    # ---- 组合级指标 ----
    # 组合预期 Alpha
    port_alpha = (w * E.reindex(w.index)).sum()

    # 组合年化波动率
    cov_aligned = cov.reindex(index=w.index, columns=w.index)
    port_var = w.values @ cov_aligned.values @ w.values
    port_vol = np.sqrt(port_var) if port_var > 0 else 0  # cov 已年化

    # 跟踪误差（vs 等权基准）
    equal_w = pd.Series(1.0 / len(w), index=w.index)
    diff_w = w - equal_w
    te_var = diff_w.values @ cov_aligned.values @ diff_w.values
    tracking_error = np.sqrt(te_var) if te_var > 0 else 0  # cov 已年化

    # IR
    port_ir = port_alpha / tracking_error if tracking_error > 0 else 0

    # 组合因子暴露
    port_factor = {}
    if not factor_exp.empty:
        for col in factor_exp.columns:
            fe_col = factor_exp[col].reindex(w.index)
            port_factor[col] = (w * fe_col).sum()

    # 组合行业暴露
    port_industry = {}
    if not industry_exp.empty:
        for col in industry_exp.columns:
            ie_col = industry_exp[col].reindex(w.index)
            port_industry[col] = (w * ie_col).sum()

    report = {
        'portfolio_summary': {
            'n_funds': len(w),
            'expected_alpha_annual': round(float(port_alpha), 4),
            'expected_volatility_annual': round(float(port_vol), 4),
            'tracking_error_annual': round(float(tracking_error), 4),
            'information_ratio': round(float(port_ir), 4),
        },
        'weights': weights_df.to_dict('records'),
        'portfolio_factor_exposure': port_factor,
        'benchmark_factor_exposure': bench_factor.to_dict() if not bench_factor.empty else {},
        'portfolio_industry_exposure': port_industry,
        'benchmark_industry_exposure': bench_industry.to_dict() if not bench_industry.empty else {},
    }

    return report


def print_report(report):
    """打印报告到终端"""
    summary = report['portfolio_summary']

    print('\n' + '=' * 60)
    print('  组合优化报告')
    print('=' * 60)

    # 权重
    print('\n【权重配置】')
    for rec in report['weights']:
        print(f"  {rec.get('fund_name', rec['ts_code']):30s}  "
              f"{rec['weight']*100:6.2f}%")

    # 组合指标
    print('\n【组合指标】')
    print(f"  预期年化 Alpha:    {summary['expected_alpha_annual']*100:.2f}%")
    print(f"  预期年化波动率:    {summary['expected_volatility_annual']*100:.2f}%")
    print(f"  年化跟踪误差:      {summary['tracking_error_annual']*100:.2f}%")
    print(f"  信息比率 (IR):     {summary['information_ratio']:.3f}")

    # 因子暴露对比
    port_fe = report['portfolio_factor_exposure']
    bench_fe = report['benchmark_factor_exposure']
    if port_fe and bench_fe:
        print('\n【因子暴露 — 组合 vs 基准】')
        print(f"  {'因子':12s}  {'组合':>8s}  {'基准':>8s}  {'偏离':>8s}")
        print(f"  {'-'*12}  {'-'*8}  {'-'*8}  {'-'*8}")
        for f in port_fe:
            pv = port_fe[f]
            bv = bench_fe.get(f, 0)
            dev = pv - bv
            print(f"  {f:12s}  {pv:8.3f}  {bv:8.3f}  {dev:+8.3f}")

    # 行业暴露对比
    port_ie = report['portfolio_industry_exposure']
    bench_ie = report['benchmark_industry_exposure']
    if port_ie and bench_ie:
        print('\n【行业暴露 — 组合 vs 基准】(仅显示偏离>1%的行业)')
        print(f"  {'行业':12s}  {'组合':>8s}  {'基准':>8s}  {'偏离':>8s}")
        print(f"  {'-'*12}  {'-'*8}  {'-'*8}  {'-'*8}")
        for ind in sorted(port_ie.keys()):
            pv = port_ie[ind]
            bv = bench_ie.get(ind, 0)
            dev = pv - bv
            if abs(dev) > 0.01:
                print(f"  {ind:12s}  {pv:8.3f}  {bv:8.3f}  {dev:+8.3f}")

    print('\n' + '=' * 60)


def save_report_csv(report, output_dir):
    """保存 CSV 报告"""
    # 权重表
    weights_df = pd.DataFrame(report['weights'])
    weights_path = output_dir / 'portfolio_weights.csv'
    weights_df.to_csv(weights_path, index=False, encoding='utf-8-sig')

    # 组合报告
    summary_rows = []
    for k, v in report['portfolio_summary'].items():
        summary_rows.append({'metric': k, 'value': v})
    summary_df = pd.DataFrame(summary_rows)
    report_path = output_dir / 'portfolio_report.csv'
    summary_df.to_csv(report_path, index=False, encoding='utf-8-sig')

    # 因子暴露对比
    if report['portfolio_factor_exposure'] and report['benchmark_factor_exposure']:
        fe_rows = []
        for f in report['portfolio_factor_exposure']:
            pv = report['portfolio_factor_exposure'][f]
            bv = report['benchmark_factor_exposure'].get(f, 0)
            fe_rows.append({'factor': f, 'portfolio': pv, 'benchmark': bv, 'deviation': pv - bv})
        fe_df = pd.DataFrame(fe_rows)
        fe_df.to_csv(output_dir / 'factor_exposure_comparison.csv',
                     index=False, encoding='utf-8-sig')

    # 行业暴露对比
    if report['portfolio_industry_exposure'] and report['benchmark_industry_exposure']:
        ie_rows = []
        for ind in report['portfolio_industry_exposure']:
            pv = report['portfolio_industry_exposure'][ind]
            bv = report['benchmark_industry_exposure'].get(ind, 0)
            ie_rows.append({'industry': ind, 'portfolio': pv, 'benchmark': bv, 'deviation': pv - bv})
        ie_df = pd.DataFrame(ie_rows)
        ie_df.to_csv(output_dir / 'industry_exposure_comparison.csv',
                     index=False, encoding='utf-8-sig')

    print(f'\n保存:')
    print(f'  {weights_path}')
    print(f'  {report_path}')
    print(f'  {output_dir / "factor_exposure_comparison.csv"}')
    print(f'  {output_dir / "industry_exposure_comparison.csv"}')


def generate_charts(output_dir):
    """生成静态图表"""
    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei', 'Arial']
        plt.rcParams['axes.unicode_minus'] = False
    except ImportError:
        print('[WARN] matplotlib 不可用，跳过图表生成')
        return

    weights_df = pd.read_csv(output_dir / 'portfolio_weights.csv', encoding='utf-8-sig')

    # 1. 权重饼图
    fig, ax = plt.subplots(1, 1, figsize=(8, 6))
    names = weights_df['fund_name'].values if 'fund_name' in weights_df.columns else weights_df['ts_code'].values
    weights = weights_df['weight'].values * 100
    ax.pie(weights, labels=names, autopct='%1.1f%%', startangle=90)
    ax.set_title('组合权重配置')
    plt.tight_layout()
    plt.savefig(output_dir / 'weights_pie.png', dpi=150, bbox_inches='tight')
    plt.close()

    # 2. 因子暴露对比
    fe_path = output_dir / 'factor_exposure_comparison.csv'
    if fe_path.exists():
        fe_df = pd.read_csv(fe_path, encoding='utf-8-sig')
        fig, ax = plt.subplots(1, 1, figsize=(12, 5))
        x = range(len(fe_df))
        width = 0.35
        ax.bar([i - width/2 for i in x], fe_df['portfolio'], width, label='组合', alpha=0.8)
        ax.bar([i + width/2 for i in x], fe_df['benchmark'], width, label='基准', alpha=0.8)
        ax.set_xticks(x)
        ax.set_xticklabels(fe_df['factor'], rotation=45)
        ax.set_ylabel('因子暴露')
        ax.set_title('因子暴露: 组合 vs 基准')
        ax.legend()
        ax.axhline(y=0, color='gray', linestyle='--', linewidth=0.5)
        plt.tight_layout()
        plt.savefig(output_dir / 'factor_exposure_comparison.png', dpi=150, bbox_inches='tight')
        plt.close()

    print(f'  图表已保存到: {output_dir}/')


def main():
    cfg = load_config()

    print('=' * 60)
    print('Step 6: 输出组合报告')
    print('=' * 60)

    weights_df, inputs = load_results()

    report = generate_report(weights_df, inputs)
    print_report(report)
    save_report_csv(report, OUTPUT_DIR)
    generate_charts(OUTPUT_DIR)

    return report


if __name__ == '__main__':
    main()
    print('\nDone.')
