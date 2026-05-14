# -*- coding: utf-8 -*-
# run_all.py — 一键运行 Stage 1 全流程
"""
用法: python run_all.py [--skip-step0] [--skip-step1] [--build-alpha]

按顺序执行:
  step0: 基金池加载与代码匹配
  step1: 穿透持仓 → 基金因子画像
  step2: 四大维度打分卡
  step3: 综合打分 + 分类排名

可选:
  --build-alpha: 构建 alpha 信号因子并穿透暴露 (在 step1 之后)

输出: stage1/outputs/final_rankings.csv
"""

import sys
import argparse
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import step0_fund_mapping
import step1_factor_portrait
import step2_dimension_scores
import step3_composite_ranking

# ===== [feat-alpha-signals] Alpha信号模块 =====
import alpha_signal_builder
import alpha_signal_exposure


def main():
    parser = argparse.ArgumentParser(description='FOF Stage 1: 基金选拔车间 一键运行')
    parser.add_argument('--skip-step0', action='store_true', help='跳过基金代码匹配')
    parser.add_argument('--skip-step1', action='store_true', help='跳过因子画像计算')
    parser.add_argument('--skip-step2', action='store_true', help='跳过维度打分')
    parser.add_argument('--skip-step3', action='store_true', help='跳过综合排名')
    parser.add_argument('--build-alpha', action='store_true',
                        help='[feat-alpha-signals] 构建alpha信号因子并穿透暴露')
    args = parser.parse_args()

    t_start = time.time()

    print('=' * 60)
    print('  FOF 基金选拔车间 — 全流程运行')
    print('=' * 60)

    steps = []

    if not args.skip_step0:
        steps.append(('Step 0: 基金代码匹配', step0_fund_mapping))

    if not args.skip_step1:
        steps.append(('Step 1: 穿透持仓因子画像', step1_factor_portrait))

    # ===== [feat-alpha-signals] Alpha信号步骤 =====
    if args.build_alpha:
        steps.append(('Alpha Signal Build: 构建因子', alpha_signal_builder))
        steps.append(('Alpha Signal Exposure: 穿透暴露', alpha_signal_exposure))

    if not args.skip_step2:
        steps.append(('Step 2: 四大维度打分卡', step2_dimension_scores))

    if not args.skip_step3:
        steps.append(('Step 3: 综合排名', step3_composite_ranking))

    for name, module in steps:
        print(f'\n{"=" * 60}')
        print(f'  {name}')
        print(f'{"=" * 60}')
        t0 = time.time()
        try:
            module.main()
            elapsed = time.time() - t0
            print(f'\n[{name}] 完成 ({elapsed:.1f}s)')
        except Exception as e:
            print(f'\n[{name}] 失败: {e}')
            import traceback
            traceback.print_exc()
            sys.exit(1)

    total = time.time() - t_start
    print(f'\n{"=" * 60}')
    print(f'  全流程完成! 总耗时: {total:.1f}s')
    print(f'  输出目录: {Path(__file__).resolve().parent.parent / "outputs"}')
    print(f'{"=" * 60}')


if __name__ == '__main__':
    main()
