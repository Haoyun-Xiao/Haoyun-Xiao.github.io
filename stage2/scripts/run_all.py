# -*- coding: utf-8 -*-
# run_all.py — Stage 2 一键运行
# 【组合配置2.0_第二阶段框架专属】

import sys
import argparse
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(SCRIPT_DIR.parent.parent))  # project root for shared/

import step4_optimization_inputs
import step5_portfolio_optimization
import step6_output_report


def main():
    parser = argparse.ArgumentParser(description='FOF Stage 2: 组合构建车间')
    parser.add_argument('--skip-step4', action='store_true', help='跳过三件套准备')
    parser.add_argument('--skip-step5', action='store_true', help='跳过优化求解')
    parser.add_argument('--skip-step6', action='store_true', help='跳过报告输出')
    args = parser.parse_args()

    t_start = time.time()

    print('=' * 60)
    print('  FOF 组合构建车间 — 全流程运行')
    print('=' * 60)

    steps = []

    if not args.skip_step4:
        steps.append(('Step 4: 准备优化输入', step4_optimization_inputs))

    if not args.skip_step5:
        steps.append(('Step 5: 组合优化求解', step5_portfolio_optimization))

    if not args.skip_step6:
        steps.append(('Step 6: 输出报告', step6_output_report))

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
    print(f'  输出目录: {SCRIPT_DIR.parent / "outputs"}')
    print(f'{"=" * 60}')


if __name__ == '__main__':
    main()
