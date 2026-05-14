# -*- coding: utf-8 -*-
"""
auto_fund_selector.py — 自动基金池选择器

基于 Stage 1 的 final_rankings 截面，动态生成每期优化用的基金池。
支持两种模式：
  - by_tag:    按标签分组，每组取 composite_score Top N
  - global_top: 全局取 Top N，不考虑标签

关键设计：
  - 输入 rankings 必须是 as_of_date 对应的历史截面，调用方负责保证无回看偏差
  - 输出 fund_name 列表，直接替代 config["fund_pool"] 供 step4 使用
"""

from __future__ import annotations

import logging
from typing import Literal

import pandas as pd

logger = logging.getLogger(__name__)


def select_funds(
    rankings: pd.DataFrame,
    mode: Literal["by_tag", "global_top"] = "by_tag",
    top_n_per_tag: int = 2,
    min_composite_score: float | None = 30.0,
    max_total_funds: int | None = None,
) -> list[str]:
    """
    从 rankings 中动态选择基金池。

    Parameters
    ----------
    rankings : pd.DataFrame
        必须包含列: fund_name, category, composite_score
    mode : str
        "by_tag"      — 按 category 分组，每组取 composite_score 最高的 top_n_per_tag 只
        "global_top"  — 全局取 composite_score 最高的 top_n_per_tag 只（此时 top_n_per_tag 理解为全局 N）
    top_n_per_tag : int
        每组（或全局）选取的数量。
    min_composite_score : float | None
        最低综合得分门槛，低于此值的基金不入选（无论排名）。None 表示不限制。
    max_total_funds : int | None
        最终入选基金总数上限。None 表示不限制。
        仅当 mode="by_tag" 且多组入选总数超过上限时，按 score 全局截取。

    Returns
    -------
    list[str]
        入选基金的 fund_name 列表。
    """
    if rankings.empty:
        raise ValueError("rankings 为空，无法自动选基")

    required = {"fund_name", "category", "composite_score"}
    missing = required - set(rankings.columns)
    if missing:
        raise ValueError(f"rankings 缺少必要列: {missing}")

    df = rankings.copy()
    df["composite_score"] = pd.to_numeric(df["composite_score"], errors="coerce")
    df = df.dropna(subset=["composite_score", "fund_name", "category"])

    if df.empty:
        raise ValueError("rankings 中无有效 composite_score，无法自动选基")

    # 先应用最低得分门槛
    if min_composite_score is not None:
        n_before = len(df)
        df = df[df["composite_score"] >= min_composite_score]
        n_after = len(df)
        logger.info(
            "最低得分门槛 %.1f: %d → %d 只",
            min_composite_score, n_before, n_after,
        )
        if df.empty:
            logger.warning("最低得分门槛过滤后无基金，放宽条件或检查数据")
            # 如果门槛过滤后为空，退而取最高分的前几个，避免优化器崩溃
            df = rankings.copy()
            df["composite_score"] = pd.to_numeric(df["composite_score"], errors="coerce")
            df = df.dropna(subset=["composite_score", "fund_name", "category"])

    selected: pd.DataFrame

    if mode == "by_tag":
        selected_rows = []
        for tag, grp in df.groupby("category"):
            grp_sorted = grp.sort_values("composite_score", ascending=False)
            n_pick = min(top_n_per_tag, len(grp_sorted))
            picked = grp_sorted.head(n_pick)
            selected_rows.append(picked)
            logger.info(
                "  标签 [%s]: 候选 %d 只, 入选 %d 只, Top score=%.1f",
                tag,
                len(grp_sorted),
                len(picked),
                picked["composite_score"].iloc[0] if not picked.empty else 0,
            )
        selected = pd.concat(selected_rows, ignore_index=True)

        # 若总数超上限，按 composite_score 全局截取
        if max_total_funds is not None and len(selected) > max_total_funds:
            selected = selected.sort_values("composite_score", ascending=False).head(max_total_funds)
            logger.info("总数超上限 %d，按全局 score 截取为 %d 只", max_total_funds, len(selected))

    elif mode == "global_top":
        n_pick = top_n_per_tag  # 参数语义：全局取 N 只
        selected = df.sort_values("composite_score", ascending=False).head(n_pick)
        logger.info(
            "全局 Top %d: 候选 %d 只, 入选 %d 只, Top score=%.1f",
            n_pick,
            len(df),
            len(selected),
            selected["composite_score"].iloc[0] if not selected.empty else 0,
        )
    else:
        raise ValueError(f"不支持的 mode: {mode}")

    fund_names = selected["fund_name"].tolist()
    logger.info("自动选基完成: 共 %d 只", len(fund_names))
    for name, score in zip(fund_names, selected["composite_score"]):
        logger.info("  %-20s  score=%.1f", name, score)

    return fund_names
