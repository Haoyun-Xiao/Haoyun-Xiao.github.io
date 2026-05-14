# -*- coding: utf-8 -*-
# step5_portfolio_optimization.py — 组合优化（cvxpy + 可插拔约束架构）
# 【组合配置2.0_第二阶段框架】

"""
组合权重优化模块。

使用 cvxpy 求解最大化预期 alpha 的组合权重，配合可插拔约束架构。

输入:
    stage2/outputs/optimization_inputs.pkl
        E              : np.ndarray (N,) — 年化预期 alpha
        factor_exposure: pd.DataFrame (N, K) — 因子暴露矩阵
        industry_exposure: pd.DataFrame (N, J) — 行业暴露矩阵
        covariance     : pd.DataFrame (N, N) — 日频协方差矩阵
        benchmark_exposure: dict — 基准的因子/行业暴露
        fund_info      : pd.DataFrame — 基金基本信息

输出:
    stage2/outputs/portfolio_weights.csv
        ts_code, fund_name, weight
"""

import logging
import pickle
import sys
from abc import ABC, abstractmethod
from pathlib import Path

import cvxpy as cp
import numpy as np
import pandas as pd

# ---- 本地 helpers ----
from helpers import load_config, resolve_path, OUTPUT_DIR

logger = logging.getLogger(__name__)


# ======================================================================
# 可插拔约束架构
# ======================================================================

class BaseConstraint(ABC):
    """约束基类（类似 Stage 1 的 BaseDimensionScorer）。"""

    def __init__(self, config_section):
        self.config = config_section

    @abstractmethod
    def add_constraints(self, w, params, constraints_list):
        """
        将 cvxpy 约束追加到 constraints_list。

        Parameters
        ----------
        w : cp.Variable
            组合权重向量 (N,)。
        params : dict
            包含 fund_info, factor_exposure, industry_exposure,
            covariance, benchmark_exposure, E。
        constraints_list : list
            已有约束列表，本方法应向其中追加新约束。

        Returns
        -------
        list
            追加后的约束列表。
        """
        raise NotImplementedError

    def validate(self, weights, params):
        """
        优化后验证：检查实际权重是否满足约束。

        Parameters
        ----------
        weights : np.ndarray
            求解后的权重向量。
        params : dict

        Returns
        -------
        list[str]
            违规信息列表，无违规则返回空列表。
        """
        return []


# ---------- 1. 完全投资 ----------

class FullyInvestedConstraint(BaseConstraint):
    """权重之和等于 1。"""

    def add_constraints(self, w, params, constraints_list):
        constraints_list.append(cp.sum(w) == 1)
        return constraints_list

    def validate(self, weights, params):
        violations = []
        total = np.sum(weights)
        if not np.isclose(total, 1.0, atol=1e-6):
            violations.append(
                f"FullyInvested: sum(w) = {total:.6f}, expected 1.0"
            )
        return violations


# ---------- 2. 禁止卖空 ----------

class NoShortConstraint(BaseConstraint):
    """所有权重非负。"""

    def add_constraints(self, w, params, constraints_list):
        constraints_list.append(w >= 0)
        return constraints_list

    def validate(self, weights, params):
        violations = []
        min_w = np.min(weights)
        if min_w < -1e-6:
            violations.append(
                f"NoShort: min weight = {min_w:.6f} < 0"
            )
        return violations


# ---------- 3. 单资产上限 ----------

class MaxWeightConstraint(BaseConstraint):
    """单个资产权重上限。"""

    def _value(self) -> float:
        if isinstance(self.config, dict):
            return float(self.config.get('max_weight', 0.25))
        return float(self.config)

    def add_constraints(self, w, params, constraints_list):
        max_w = self._value()
        constraints_list.append(w <= max_w)
        return constraints_list

    def validate(self, weights, params):
        max_w = self._value()
        violations = []
        idx = np.argmax(weights)
        if weights[idx] > max_w + 1e-6:
            violations.append(
                f"MaxWeight: max weight = {weights[idx]:.6f} > {max_w}"
            )
        return violations


# ---------- 4. 单资产下限 ----------

class MinWeightConstraint(BaseConstraint):
    """单个资产权重下限（仅对非零权重生效）。"""

    def _value(self) -> float:
        if isinstance(self.config, dict):
            return float(self.config.get('min_weight', 0.08))
        return float(self.config)

    def add_constraints(self, w, params, constraints_list):
        min_w = self._value()
        constraints_list.append(w >= min_w)
        return constraints_list

    def validate(self, weights, params):
        min_w = self._value()
        violations = []
        for i, wi in enumerate(weights):
            if wi > 1e-6 and wi < min_w - 1e-6:
                violations.append(
                    f"MinWeight: fund {i} weight = {wi:.6f} < {min_w}"
                )
        return violations


# ---------- 5. 波动率上限 ----------

class MaxVolatilityConstraint(BaseConstraint):
    """
    年化波动率上限约束。

    cvxpy 表达式:
        cp.quad_form(w, Sigma) <= max_vol^2

    注意: Sigma 应为年化协方差矩阵（step4 已做 ×252 年化）。
    """

    def _value(self) -> float:
        if isinstance(self.config, dict):
            return float(self.config.get('max_volatility', 0.18))
        return float(self.config)

    def add_constraints(self, w, params, constraints_list):
        max_vol = self._value()
        Sigma = params['covariance']
        if isinstance(Sigma, pd.DataFrame):
            Sigma = Sigma.values
        Sigma = Sigma.astype(np.float64)
        # Sigma 已经是年化协方差，直接约束
        constraints_list.append(cp.quad_form(w, Sigma) <= max_vol ** 2)
        return constraints_list

    def validate(self, weights, params):
        max_vol = self._value()
        Sigma = params['covariance']
        if isinstance(Sigma, pd.DataFrame):
            Sigma = Sigma.values
        port_var = weights @ Sigma @ weights
        port_vol = np.sqrt(port_var)
        violations = []
        if port_vol > max_vol + 1e-6:
            violations.append(
                f"MaxVolatility: annual vol = {port_vol:.6f} > {max_vol}"
            )
        return violations


# ---------- 6. 因子偏离约束 ----------

class FactorDeviationConstraint(BaseConstraint):
    """
    因子暴露偏离约束。

    对每个因子 k:
        |w @ X[:, k] - benchmark_k| <= threshold * std_k

    其中 threshold 为截面标准差的倍数（如 0.3），std_k 为因子 k
    在基金池中的截面标准差。
    """

    def add_constraints(self, w, params, constraints_list):
        cfg = self.config
        threshold = float(cfg.get('threshold_sigma', 0.3))

        factor_exp = params['factor_exposure']
        if isinstance(factor_exp, pd.DataFrame):
            X = factor_exp.values.astype(np.float64)
        else:
            X = np.asarray(factor_exp, dtype=np.float64)

        bench_exp = params['benchmark_exposure']
        # benchmark 的因子暴露
        bench_factor = bench_exp.get('factor', {})
        if isinstance(bench_factor, pd.Series):
            bench_factor = bench_factor.values.astype(np.float64)
        elif isinstance(bench_factor, dict):
            # 按因子暴露矩阵的列顺序对齐
            if isinstance(factor_exp, pd.DataFrame):
                bench_vals = []
                for col in factor_exp.columns:
                    bench_vals.append(float(bench_factor.get(col, 0.0)))
                bench_factor = np.array(bench_vals, dtype=np.float64)
            else:
                bench_factor = np.array([float(v) for v in bench_factor.values()], dtype=np.float64)
        else:
            bench_factor = np.asarray(bench_factor, dtype=np.float64)

        # 截面标准差
        std_k = np.std(X, axis=0, ddof=1)
        std_k = np.where(std_k < 1e-10, 1e-10, std_k)  # 避免除零

        n_factors = X.shape[1]
        for k in range(n_factors):
            port_exposure = w @ X[:, k]
            deviation = threshold * std_k[k]
            constraints_list.append(port_exposure - bench_factor[k] <= deviation)
            constraints_list.append(bench_factor[k] - port_exposure <= deviation)

        return constraints_list

    def validate(self, weights, params):
        cfg = self.config
        threshold = float(cfg.get('threshold_sigma', 0.3))
        violations = []

        factor_exp = params['factor_exposure']
        if isinstance(factor_exp, pd.DataFrame):
            X = factor_exp.values.astype(np.float64)
            factor_names = list(factor_exp.columns)
        else:
            X = np.asarray(factor_exp, dtype=np.float64)
            factor_names = [f'factor_{i}' for i in range(X.shape[1])]

        bench_exp = params['benchmark_exposure']
        bench_factor = bench_exp.get('factor', {})
        if isinstance(bench_factor, dict):
            bench_vals = []
            for col in factor_exp.columns:
                bench_vals.append(float(bench_factor.get(col, 0.0)))
            bench_factor = np.array(bench_vals, dtype=np.float64)
        else:
            bench_factor = np.asarray(bench_factor, dtype=np.float64)

        std_k = np.std(X, axis=0, ddof=1)

        for k in range(X.shape[1]):
            port_exp = weights @ X[:, k]
            deviation = abs(port_exp - bench_factor[k])
            limit = threshold * std_k[k]
            if deviation > limit + 1e-6:
                violations.append(
                    f"FactorDeviation [{factor_names[k]}]: "
                    f"deviation={deviation:.4f}, limit={limit:.4f}"
                )
        return violations


# ---------- 7. 行业偏离约束 ----------

class IndustryDeviationConstraint(BaseConstraint):
    """
    行业暴露偏离约束。

    对每个行业 j:
        |w @ IND[:, j] - benchmark_ind_j| <= threshold_pct
    """

    def add_constraints(self, w, params, constraints_list):
        cfg = self.config
        threshold_pct = float(cfg.get('threshold_pct', 0.03))

        ind_exp = params['industry_exposure']
        if isinstance(ind_exp, pd.DataFrame):
            IND = ind_exp.values.astype(np.float64)
        else:
            IND = np.asarray(ind_exp, dtype=np.float64)

        bench_exp = params['benchmark_exposure']
        bench_ind = bench_exp.get('industry', {})
        # 统一按 industry_exposure 的列顺序对齐，缺省补0
        if isinstance(ind_exp, pd.DataFrame):
            bench_vals = []
            if isinstance(bench_ind, (pd.Series, dict)):
                for col in ind_exp.columns:
                    bench_vals.append(float(bench_ind.get(col, 0.0) if isinstance(bench_ind, dict) else bench_ind.get(col, 0.0)))
            else:
                for col in ind_exp.columns:
                    bench_vals.append(float(bench_ind.get(col, 0.0)))
            bench_ind = np.array(bench_vals, dtype=np.float64)
        else:
            bench_ind = np.asarray(bench_ind, dtype=np.float64)

        n_ind = IND.shape[1]
        for j in range(n_ind):
            port_ind = w @ IND[:, j]
            constraints_list.append(port_ind - bench_ind[j] <= threshold_pct)
            constraints_list.append(bench_ind[j] - port_ind <= threshold_pct)

        return constraints_list

    def validate(self, weights, params):
        cfg = self.config
        threshold_pct = float(cfg.get('threshold_pct', 0.03))
        violations = []

        ind_exp = params['industry_exposure']
        if isinstance(ind_exp, pd.DataFrame):
            IND = ind_exp.values.astype(np.float64)
            ind_names = list(ind_exp.columns)
        else:
            IND = np.asarray(ind_exp, dtype=np.float64)
            ind_names = [f'industry_{j}' for j in range(IND.shape[1])]

        bench_exp = params['benchmark_exposure']
        bench_ind = bench_exp.get('industry', {})
        # 统一按 industry_exposure 的列顺序对齐，缺省补0
        if isinstance(ind_exp, pd.DataFrame):
            bench_vals = []
            if isinstance(bench_ind, (pd.Series, dict)):
                for col in ind_exp.columns:
                    bench_vals.append(float(bench_ind.get(col, 0.0) if isinstance(bench_ind, dict) else bench_ind.get(col, 0.0)))
            else:
                for col in ind_exp.columns:
                    bench_vals.append(float(bench_ind.get(col, 0.0)))
            bench_ind = np.array(bench_vals, dtype=np.float64)
        else:
            bench_ind = np.asarray(bench_ind, dtype=np.float64)

        for j in range(IND.shape[1]):
            port_w = weights @ IND[:, j]
            deviation = abs(port_w - bench_ind[j])
            if deviation > threshold_pct + 1e-6:
                violations.append(
                    f"IndustryDeviation [{ind_names[j]}]: "
                    f"deviation={deviation:.4f}, limit={threshold_pct:.4f}"
                )
        return violations


# ---------- 8. 换手率上限 ----------

class AbsoluteFactorExposureConstraint(BaseConstraint):
    """
    Absolute style exposure constraint. It uses fund look-through factor
    exposures, but anchors to an absolute target instead of a benchmark.
    """

    def add_constraints(self, w, params, constraints_list):
        factor_exp = params['factor_exposure']
        if factor_exp is None:
            return constraints_list
        if isinstance(factor_exp, pd.DataFrame):
            selected = self.config.get('factors') or list(factor_exp.columns)
            cols = [col for col in selected if col in factor_exp.columns]
            if not cols:
                return constraints_list
            X = factor_exp[cols].values.astype(np.float64)
        else:
            cols = []
            X = np.asarray(factor_exp, dtype=np.float64)
        if X.size == 0:
            return constraints_list

        max_abs = float(self.config.get('max_abs_exposure', 1.5))
        targets_cfg = self.config.get('target_exposure', {})
        for k in range(X.shape[1]):
            col = cols[k] if cols else k
            target = float(targets_cfg.get(col, 0.0)) if isinstance(targets_cfg, dict) else 0.0
            port_exp = w @ X[:, k]
            constraints_list.append(port_exp - target <= max_abs)
            constraints_list.append(target - port_exp <= max_abs)
        return constraints_list

    def validate(self, weights, params):
        violations = []
        factor_exp = params['factor_exposure']
        if factor_exp is None:
            return violations
        if isinstance(factor_exp, pd.DataFrame):
            selected = self.config.get('factors') or list(factor_exp.columns)
            cols = [col for col in selected if col in factor_exp.columns]
            if not cols:
                return violations
            X = factor_exp[cols].values.astype(np.float64)
            factor_names = cols
        else:
            X = np.asarray(factor_exp, dtype=np.float64)
            factor_names = [f'factor_{i}' for i in range(X.shape[1])]
        if X.size == 0:
            return violations

        max_abs = float(self.config.get('max_abs_exposure', 1.5))
        targets_cfg = self.config.get('target_exposure', {})
        for k in range(X.shape[1]):
            name = factor_names[k]
            target = float(targets_cfg.get(name, 0.0)) if isinstance(targets_cfg, dict) else 0.0
            port_exp = weights @ X[:, k]
            deviation = abs(port_exp - target)
            if deviation > max_abs + 1e-6:
                violations.append(
                    f"AbsoluteFactorExposure [{name}]: abs({port_exp:.4f} - {target:.4f}) = {deviation:.4f} > {max_abs:.4f}"
                )
        return violations


class IndustryConcentrationConstraint(BaseConstraint):
    """Absolute industry concentration limits."""

    def add_constraints(self, w, params, constraints_list):
        ind_exp = params.get('industry_exposure')
        if ind_exp is None:
            return constraints_list
        if isinstance(ind_exp, pd.DataFrame):
            IND = ind_exp.values.astype(np.float64)
        else:
            IND = np.asarray(ind_exp, dtype=np.float64)
        if IND.size == 0:
            return constraints_list

        port_ind = w @ IND
        if 'max_industry_weight' in self.config:
            constraints_list.append(port_ind <= float(self.config.get('max_industry_weight', 0.35)))
        if 'max_hhi' in self.config:
            constraints_list.append(cp.sum_squares(port_ind) <= float(self.config.get('max_hhi', 0.25)))
        if 'max_top3_weight' in self.config:
            max_top3 = float(self.config.get('max_top3_weight', 0.70))
            n_ind = IND.shape[1]
            top_n = min(3, n_ind)
            if top_n > 0:
                constraints_list.append(cp.sum_largest(port_ind, top_n) <= max_top3)
        return constraints_list

    def validate(self, weights, params):
        violations = []
        ind_exp = params.get('industry_exposure')
        if ind_exp is None:
            return violations
        if isinstance(ind_exp, pd.DataFrame):
            IND = ind_exp.values.astype(np.float64)
            ind_names = list(ind_exp.columns)
        else:
            IND = np.asarray(ind_exp, dtype=np.float64)
            ind_names = [f'industry_{j}' for j in range(IND.shape[1])]
        if IND.size == 0:
            return violations

        port_ind = weights @ IND
        max_ind = self.config.get('max_industry_weight')
        if max_ind is not None:
            idx = int(np.argmax(port_ind))
            if port_ind[idx] > float(max_ind) + 1e-6:
                violations.append(
                    f"IndustryConcentration [{ind_names[idx]}]: weight={port_ind[idx]:.4f} > {float(max_ind):.4f}"
                )

        max_top3 = self.config.get('max_top3_weight')
        if max_top3 is not None and len(port_ind) > 0:
            top3 = float(np.sort(port_ind)[-min(3, len(port_ind)):].sum())
            if top3 > float(max_top3) + 1e-6:
                violations.append(
                    f"IndustryConcentration [top3]: weight={top3:.4f} > {float(max_top3):.4f}"
                )

        max_hhi = self.config.get('max_hhi')
        if max_hhi is not None:
            hhi = float(np.sum(port_ind ** 2))
            if hhi > float(max_hhi) + 1e-6:
                violations.append(
                    f"IndustryConcentration [HHI]: hhi={hhi:.4f} > {float(max_hhi):.4f}"
                )
        return violations


class TurnoverConstraint(BaseConstraint):
    """
    换手率约束：|w - w_prev|_1 / 2 <= max_turnover

    将上一期权重 w_prev 传入 params，控制单边最大换手率。
    """

    def add_constraints(self, w, params, constraints_list):
        w_prev = params.get('w_prev')
        max_turnover = float(self.config.get('max_turnover', 0.30)) if isinstance(self.config, dict) else 0.30
        if w_prev is not None:
            w_prev_vec = np.asarray(w_prev, dtype=np.float64).flatten()
            # 确保维度一致
            if len(w_prev_vec) == w.shape[0]:
                constraints_list.append(
                    cp.sum(cp.abs(w - w_prev_vec)) / 2 <= max_turnover
                )
        return constraints_list

    def validate(self, weights, params):
        violations = []
        w_prev = params.get('w_prev')
        max_turnover = float(self.config.get('max_turnover', 0.30)) if isinstance(self.config, dict) else 0.30
        if w_prev is not None:
            w_prev_vec = np.asarray(w_prev, dtype=np.float64).flatten()
            if len(w_prev_vec) == len(weights):
                turnover = np.sum(np.abs(weights - w_prev_vec)) / 2
                if turnover > max_turnover + 1e-6:
                    violations.append(
                        f"Turnover: {turnover:.4f} > {max_turnover}"
                    )
        return violations


# ======================================================================
# 约束注册表
# ======================================================================

CONSTRAINT_REGISTRY = {
    'fully_invested': FullyInvestedConstraint,
    'no_short': NoShortConstraint,
    'max_weight': MaxWeightConstraint,
    'min_weight': MinWeightConstraint,
    'max_volatility': MaxVolatilityConstraint,
    'factor_deviation': FactorDeviationConstraint,
    'industry_deviation': IndustryDeviationConstraint,
    'absolute_factor_exposure': AbsoluteFactorExposureConstraint,
    'industry_concentration': IndustryConcentrationConstraint,
    'turnover': TurnoverConstraint,
}


def _pick_solver():
    """根据已安装的 solver 选择最优求解器"""
    installed = cp.installed_solvers()
    for s in ['CLARABEL', 'ECOS', 'SCS', 'OSQP']:
        if s in installed:
            return getattr(cp, s)
    return getattr(cp, installed[0]) if installed else cp.SCS


# ======================================================================
# 约束工厂
# ======================================================================

def build_constraints(config_constraints):
    """
    根据 config 中的 constraints 段构建约束对象列表。

    Parameters
    ----------
    config_constraints : dict
        config['constraints'] 段。

    Returns
    -------
    list[BaseConstraint]
        激活的约束对象列表。
    """
    instances = []

    # 布尔型简单约束
    simple_keys = ['fully_invested', 'no_short']
    for key in simple_keys:
        if config_constraints.get(key, False):
            cls = CONSTRAINT_REGISTRY[key]
            instances.append(cls(config_constraints[key]))

    # 标量型约束（max_weight, min_weight, max_volatility）
    scalar_keys = ['max_weight', 'min_weight', 'max_volatility']
    for key in scalar_keys:
        section = config_constraints.get(key)
        if isinstance(section, dict):
            if not section.get('enabled', False):
                continue
            cls = CONSTRAINT_REGISTRY[key]
            instances.append(cls(section))
        elif section is not None:
            cls = CONSTRAINT_REGISTRY[key]
            instances.append(cls(section))

    # Dict constraints.
    dict_keys = ['factor_deviation', 'industry_deviation', 'absolute_factor_exposure', 'industry_concentration', 'turnover']
    for key in dict_keys:
        section = config_constraints.get(key, {})
        if isinstance(section, dict) and section.get('enabled', False):
            cls = CONSTRAINT_REGISTRY[key]
            instances.append(cls(section))

    return instances


HARD_CONSTRAINT_TYPES = (
    FullyInvestedConstraint,
    NoShortConstraint,
    MaxWeightConstraint,
    MinWeightConstraint,
    MaxVolatilityConstraint,
)


def _constraint_enabled(config_constraints, key: str) -> bool:
    section = config_constraints.get(key)
    if isinstance(section, dict):
        return bool(section.get("enabled", False))
    return bool(section)


def _constraint_value(config_constraints, key: str, value_key: str, default: float) -> float:
    section = config_constraints.get(key)
    if isinstance(section, dict):
        return float(section.get(value_key, default))
    return float(section if section is not None else default)


def _validate_hard_constraint_feasibility(config_constraints, n_funds: int, as_of_date=None) -> None:
    if n_funds <= 0:
        raise ValueError(f"No eligible funds for optimization at {as_of_date}.")

    if _constraint_enabled(config_constraints, "max_weight"):
        max_weight = _constraint_value(config_constraints, "max_weight", "max_weight", 0.25)
        min_required = int(np.ceil((1.0 - 1e-12) / max_weight))
        if n_funds < min_required:
            raise ValueError(
                f"Hard constraint infeasible at {as_of_date}: max_weight={max_weight:.4f} "
                f"requires at least {min_required} eligible funds, got {n_funds}."
            )

    if _constraint_enabled(config_constraints, "min_weight"):
        min_weight = _constraint_value(config_constraints, "min_weight", "min_weight", 0.08)
        if min_weight * n_funds > 1.0 + 1e-12:
            raise ValueError(
                f"Hard constraint infeasible at {as_of_date}: min_weight={min_weight:.4f} "
                f"across {n_funds} eligible funds requires total minimum weight {min_weight * n_funds:.4f} > 1."
            )


# ======================================================================
# 不可行性诊断
# ======================================================================

def diagnose_infeasibility(constraint_instances, params, N):
    """
    当优化不可行时，逐个尝试放松约束来定位紧张约束。

    Parameters
    ----------
    constraint_instances : list[BaseConstraint]
    params : dict
    N : int
        基金数量。

    Returns
    -------
    dict
        每个约束类名的松弛尝试结果。
    """
    diagnosis = {}

    for i, constraint_obj in enumerate(constraint_instances):
        w_test = cp.Variable(N)
        test_constraints = []
        has_sum = False
        has_nonneg = False

        for j, other_obj in enumerate(constraint_instances):
            if j != i:
                other_obj.add_constraints(w_test, params, test_constraints)
                if isinstance(other_obj, FullyInvestedConstraint):
                    has_sum = True
                if isinstance(other_obj, NoShortConstraint):
                    has_nonneg = True

        # 确保基本可行性约束始终存在（避免重复添加）
        if not has_sum:
            test_constraints.append(cp.sum(w_test) == 1)
        if not has_nonneg:
            test_constraints.append(w_test >= 0)

        prob = cp.Problem(cp.Maximize(0), test_constraints)
        try:
            prob.solve(solver=_pick_solver(), verbose=False)
        except (cp.SolverError, Exception):
            pass

        name = constraint_obj.__class__.__name__
        if prob.status in ('optimal', 'optimal_inaccurate'):
            diagnosis[name] = 'relaxed_ok (problem feasible without this constraint)'
        else:
            diagnosis[name] = f'still_infeasible (status={prob.status})'

    return diagnosis


def _build_objective(w, params):
    """
    构建马科维茨效用函数目标:
        maximize w^T E - lambda * w^T Sigma w - c * sum(|w - w_prev|)

    若 params 中包含 w_prev 与 turnover_penalty_lambda，则在目标函数中
    扣除换手惩罚项。真实交易成本由回测引擎扣除，不混入优化目标。
    """
    E = params["E"]
    Sigma = params["covariance"]
    risk_aversion = float(params.get("risk_aversion", 1.0))

    utility = w @ E
    if risk_aversion > 0:
        utility -= risk_aversion * cp.quad_form(w, Sigma)

    # 换手惩罚项（软性约束），与回测真实交易成本分开。
    w_prev = params.get("w_prev")
    turnover_penalty = float(params.get("turnover_penalty_lambda", 0.0))
    if w_prev is not None and turnover_penalty > 0:
        w_prev_vec = np.asarray(w_prev, dtype=np.float64).flatten()
        if len(w_prev_vec) == w.shape[0]:
            utility -= turnover_penalty * cp.sum(cp.abs(w - w_prev_vec))

    soft_penalties = params.get("soft_penalties", {}) or {}

    factor_penalty = soft_penalties.get("factor_exposure", {})
    factor_exp = params.get("factor_exposure")
    if isinstance(factor_penalty, dict) and factor_penalty.get("enabled", False) and factor_exp is not None:
        lam = float(factor_penalty.get("lambda", 0.0))
        if lam > 0:
            if isinstance(factor_exp, pd.DataFrame):
                selected = factor_penalty.get("factors") or list(factor_exp.columns)
                cols = [col for col in selected if col in factor_exp.columns]
                X = factor_exp[cols].values.astype(np.float64) if cols else None
            else:
                X = np.asarray(factor_exp, dtype=np.float64)
                cols = []
            if X is not None and X.size > 0:
                target_cfg = factor_penalty.get("target", 0.0)
                if isinstance(target_cfg, dict) and cols:
                    target = np.array([float(target_cfg.get(col, 0.0)) for col in cols], dtype=np.float64)
                else:
                    target = np.full(X.shape[1], float(target_cfg), dtype=np.float64)
                utility -= lam * cp.sum_squares((w @ X) - target)

    industry_exp = params.get("industry_exposure")
    if industry_exp is not None:
        if isinstance(industry_exp, pd.DataFrame):
            IND = industry_exp.values.astype(np.float64)
        else:
            IND = np.asarray(industry_exp, dtype=np.float64)
        if IND.size > 0:
            port_ind = w @ IND
            hhi_penalty = soft_penalties.get("industry_hhi", {})
            if isinstance(hhi_penalty, dict) and hhi_penalty.get("enabled", False):
                lam = float(hhi_penalty.get("lambda", 0.0))
                if lam > 0:
                    utility -= lam * cp.sum_squares(port_ind)

            max_ind_penalty = soft_penalties.get("max_industry", {})
            if isinstance(max_ind_penalty, dict) and max_ind_penalty.get("enabled", False):
                lam = float(max_ind_penalty.get("lambda", 0.0))
                target = float(max_ind_penalty.get("target", 0.25))
                if lam > 0:
                    utility -= lam * cp.sum_squares(cp.pos(port_ind - target))

    return cp.Maximize(utility)


def _align_previous_weights(w_prev, all_codes, eligible_codes):
    if w_prev is None:
        return None
    if isinstance(w_prev, pd.Series):
        return w_prev.reindex(eligible_codes).fillna(0.0).to_numpy(dtype=np.float64)
    if isinstance(w_prev, dict):
        return np.array([float(w_prev.get(code, 0.0)) for code in eligible_codes], dtype=np.float64)

    w_prev_vec = np.asarray(w_prev, dtype=np.float64).flatten()
    if len(w_prev_vec) == len(eligible_codes):
        return w_prev_vec
    if len(w_prev_vec) == len(all_codes):
        idx = [all_codes.index(code) for code in eligible_codes if code in all_codes]
        return w_prev_vec[idx]

    logger.warning(
        "w_prev length mismatch: got %d, all_codes=%d, eligible_codes=%d; ignore previous weights for this solve",
        len(w_prev_vec), len(all_codes), len(eligible_codes),
    )
    return None


def threshold_relaxation_solve(params, N, config_constraints):
    """
    自动放宽 factor / industry deviation 的 threshold 后重新求解。

    每次将 threshold_sigma 与 threshold_pct 乘以 relax_factor（默认 1.5），
    最多尝试 max_steps 步。若某步成功，立即返回。

    Returns
    -------
    np.ndarray or None
        可行权重，否则 None。
    list[str]
        降级操作日志。
    """
    relax_cfg = config_constraints.get("threshold_relaxation", {})
    if not relax_cfg.get("enabled", True):
        return None, []

    relax_factor = float(relax_cfg.get("relax_factor", 1.5))
    max_steps = int(relax_cfg.get("max_steps", 3))

    import copy

    relaxed_constraints = copy.deepcopy(config_constraints)
    log = []

    for step in range(1, max_steps + 1):
        modified = False

        fd = relaxed_constraints.get("factor_deviation", {})
        if isinstance(fd, dict) and fd.get("enabled", False):
            old_th = float(fd.get("threshold_sigma", 0.3))
            new_th = old_th * relax_factor
            fd["threshold_sigma"] = round(new_th, 4)
            modified = True
            logger.warning(
                "Threshold relaxation step %d: factor_deviation σ %.3f → %.3f",
                step, old_th, new_th,
            )
            log.append(f"factor_deviation_sigma_{old_th:.3f}_to_{new_th:.3f}")

        id_ = relaxed_constraints.get("industry_deviation", {})
        if isinstance(id_, dict) and id_.get("enabled", False):
            old_th = float(id_.get("threshold_pct", 0.03))
            new_th = old_th * relax_factor
            id_["threshold_pct"] = round(new_th, 4)
            modified = True
            logger.warning(
                "Threshold relaxation step %d: industry_deviation pct %.3f → %.3f",
                step, old_th, new_th,
            )
            log.append(f"industry_deviation_pct_{old_th:.3f}_to_{new_th:.3f}")

        afe = relaxed_constraints.get("absolute_factor_exposure", {})
        if isinstance(afe, dict) and afe.get("enabled", False):
            old_th = float(afe.get("max_abs_exposure", 1.5))
            new_th = old_th * relax_factor
            afe["max_abs_exposure"] = round(new_th, 4)
            modified = True
            logger.warning(
                "Threshold relaxation step %d: absolute_factor_exposure %.3f -> %.3f",
                step, old_th, new_th,
            )
            log.append(f"absolute_factor_exposure_{old_th:.3f}_to_{new_th:.3f}")

        ic = relaxed_constraints.get("industry_concentration", {})
        if isinstance(ic, dict) and ic.get("enabled", False):
            for key in ["max_industry_weight", "max_top3_weight", "max_hhi"]:
                if key not in ic:
                    continue
                old_th = float(ic[key])
                new_th = min(1.0, old_th * relax_factor)
                ic[key] = round(new_th, 4)
                modified = True
                logger.warning(
                    "Threshold relaxation step %d: industry_concentration.%s %.3f -> %.3f",
                    step, key, old_th, new_th,
                )
                log.append(f"industry_concentration_{key}_{old_th:.3f}_to_{new_th:.3f}")

        if not modified:
            break

        constraint_instances = build_constraints(relaxed_constraints)
        w = cp.Variable(N)
        constraints = []
        for obj in constraint_instances:
            obj.add_constraints(w, params, constraints)

        objective = _build_objective(w, params)
        prob = cp.Problem(objective, constraints)
        try:
            prob.solve(solver=_pick_solver(), verbose=False)
        except (cp.SolverError, Exception):
            pass

        if prob.status in ("optimal", "optimal_inaccurate"):
            logger.warning(
                "Threshold relaxation succeeded at step %d (status=%s)",
                step, prob.status,
            )
            return w.value, log

    return None, log


def _equal_weight_fallback(params, N, fund_info):
    """
    等权重兜底：按 Stage 1 综合得分取前 N 名等权配置。
    保证实盘不中断。
    """
    E = params['E']
    # 按预期 alpha 降序取前 N 名（默认全部等权，若 N <= len(E)）
    n_funds = len(E)
    w = np.ones(n_funds) / n_funds
    logger.error(
        "等权重兜底触发: %d 只基金各 %.4f%%",
        n_funds, 100.0 / n_funds,
    )
    return w


def relaxed_solve(params, N, config_constraints, fund_info):
    """
    渐进松弛求解：依次移除约束直到可行。
    若全部移除仍不可行，返回等权重兜底结果。

    Parameters
    ----------
    params : dict
    N : int
    config_constraints : dict
    fund_info : pd.DataFrame

    Returns
    -------
    np.ndarray
        可行权重（或等权重兜底）。
    list[str]
        被移除的约束名称（空列表表示未移除即成功或触发兜底）。
    bool
        是否为兜底结果。
    """
    _validate_hard_constraint_feasibility(config_constraints, N)
    constraint_instances = build_constraints(config_constraints)
    removed = []

    while True:
        w = cp.Variable(N)
        constraints = []
        for j, obj in enumerate(constraint_instances):
            obj.add_constraints(w, params, constraints)

        objective = _build_objective(w, params)
        prob = cp.Problem(objective, constraints)
        try:
            prob.solve(solver=_pick_solver(), verbose=False)
        except (cp.SolverError, Exception):
            pass

        if prob.status in ('optimal', 'optimal_inaccurate'):
            return w.value, removed, False

        removable_idx = next(
            (
                idx
                for idx in range(len(constraint_instances) - 1, -1, -1)
                if not isinstance(constraint_instances[idx], HARD_CONSTRAINT_TYPES)
            ),
            None,
        )
        if removable_idx is None:
            break

        removed_obj = constraint_instances.pop(removable_idx)
        removed_name = removed_obj.__class__.__name__
        removed.append(removed_name)
        logger.warning("Relaxed: removed %s", removed_name)

    raise ValueError(
        "Optimization infeasible after relaxing non-hard constraints. "
        f"Hard constraints are preserved; removed={removed}."
    )


# ======================================================================
# 主函数
# ======================================================================

def main(w_prev=None, as_of_date=None, save_output: bool = True, input_data: dict = None):
    """
    组合优化主流程。

    Parameters
    ----------
    w_prev : np.ndarray, optional
        上一期权重向量。若传入，目标函数中加入交易成本惩罚，
        且可启用 turnover 硬约束。
    as_of_date : pd.Timestamp, optional
        时序截断日期，仅用于日志与输出命名。
    save_output : bool
        是否保存 portfolio_weights.csv。回测模式下设为 False。
    input_data : dict, optional
        直接传入 Step 4 的输出字典，避免从文件读取。若提供，
        优先使用此参数，忽略文件路径。
    """
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s [%(name)s] %(levelname)s: %(message)s',
    )

    # ---- 1. 加载配置 ----
    config = load_config()
    config_constraints = config.get('constraints', {})
    logger.info("Config loaded. Constraints config: %s", config_constraints)

    # ---- 2. 加载优化输入 ----
    if input_data is not None:
        data = input_data
        logger.info("使用传入的 input_data (跳过文件读取)")
    else:
        if as_of_date is not None:
            date_suffix = as_of_date.strftime("%Y%m%d")
            input_path = OUTPUT_DIR / f'optimization_inputs_{date_suffix}.pkl'
            if not input_path.exists():
                logger.warning("历史输入不存在: %s，回退到默认", input_path)
                input_path = OUTPUT_DIR / 'optimization_inputs.pkl'
        else:
            input_path = OUTPUT_DIR / 'optimization_inputs.pkl'

        if not input_path.exists():
            logger.error("Optimization inputs not found: %s", input_path)
            sys.exit(1)

        with open(input_path, 'rb') as f:
            data = pickle.load(f)

    # 兼容 step4 的不同 key 命名
    E = data.get('E')
    if E is None:
        E = data.get('alpha_vector')
    factor_exposure = data.get('factor_exposure')
    industry_exposure = data.get('industry_exposure')
    covariance = data.get('covariance')
    if covariance is None:
        covariance = data.get('cov_matrix')
    benchmark_data = data.get('benchmark_exposure')
    if benchmark_data is None:
        benchmark_data = data.get('benchmark', {})
    fund_info = data.get('fund_info')

    if E is None or factor_exposure is None or covariance is None:
        logger.error("Missing required keys. Available: %s", list(data.keys()))
        sys.exit(1)

    # ---- 拆分可优化/不可优化基金 ----
    eligible_codes = data.get('eligible_codes')
    if eligible_codes is None:
        # 兼容旧版 step4 输出：从 factor_exposure 推断
        if isinstance(factor_exposure, pd.DataFrame) and not factor_exposure.empty:
            eligible_codes = factor_exposure.dropna(how="all").index.tolist()
        else:
            eligible_codes = fund_info["ts_code"].tolist()

    all_codes = fund_info["ts_code"].tolist()
    ineligible_codes = [c for c in all_codes if c not in eligible_codes]

    if ineligible_codes:
        ineligible_names = fund_info[fund_info["ts_code"].isin(ineligible_codes)]["fund_name"].tolist()
        logger.info(
            "可优化基金: %d 只, 无因子暴露(不参与优化): %d 只 — %s",
            len(eligible_codes), len(ineligible_codes), ineligible_names,
        )
        # 裁剪到可优化基金子集
        eligible_idx = [all_codes.index(c) for c in eligible_codes if c in all_codes]
        fund_info = fund_info[fund_info["ts_code"].isin(eligible_codes)].copy()
        if isinstance(E, pd.Series):
            E = E.reindex(eligible_codes).dropna()
        else:
            E = np.asarray(E)[eligible_idx]
        if isinstance(factor_exposure, pd.DataFrame):
            factor_exposure = factor_exposure.reindex(eligible_codes).dropna(how="all")
        if isinstance(industry_exposure, pd.DataFrame):
            industry_exposure = industry_exposure.reindex(eligible_codes).dropna(how="all")
        if isinstance(covariance, pd.DataFrame):
            covariance = covariance.reindex(index=eligible_codes, columns=eligible_codes)
        elif isinstance(covariance, np.ndarray):
            covariance = covariance[np.ix_(eligible_idx, eligible_idx)]
        if w_prev is not None:
            w_prev = _align_previous_weights(w_prev, all_codes, eligible_codes)

    # 提取基准暴露
    benchmark_factor = benchmark_data.get('factor_exposure', pd.Series()) if isinstance(benchmark_data, dict) else pd.Series()
    benchmark_industry = benchmark_data.get('industry_exposure', pd.Series()) if isinstance(benchmark_data, dict) else pd.Series()
    benchmark_exposure = {
        'factor': benchmark_factor,
        'industry': benchmark_industry,
    }

    N = len(fund_info)
    logger.info(
        "Inputs loaded: %d funds (eligible), E shape=%s, cov shape=%s",
        N, E.shape, covariance.shape,
    )
    _validate_hard_constraint_feasibility(config_constraints, N, as_of_date=as_of_date)

    # step4 产出的是年化 alpha，协方差矩阵也是年化协方差（×252）
    # 优化目标统一在年化尺度上求解，避免量纲错配
    E_annual = np.asarray(E, dtype=np.float64)
    E_daily = E_annual / 252.0  # 仅用于报告展示
    logger.info(
        "Alpha scaling: annual mean=%.6f, daily mean=%.6f",
        np.mean(E_annual), np.mean(E_daily),
    )

    # 确保 covariance 为 numpy array
    cov_values = covariance.values if isinstance(covariance, pd.DataFrame) else np.asarray(covariance)
    cov_values = cov_values.astype(np.float64)

    # ---- 构建 params 字典 ----
    risk_aversion = float(config.get("optimization", {}).get("risk_aversion", 1.0))
    turnover_penalty_lambda = float(config.get("optimization", {}).get("turnover_penalty_lambda", 0.0))
    params = {
        'fund_info': fund_info,
        'factor_exposure': factor_exposure,
        'industry_exposure': industry_exposure,
        'covariance': cov_values,
        'benchmark_exposure': benchmark_exposure,
        'E': E_annual,
        'risk_aversion': risk_aversion,
        'w_prev': w_prev,
        'turnover_penalty_lambda': turnover_penalty_lambda,
        'soft_penalties': config.get("optimization", {}).get("soft_penalties", {}),
    }

    # ---- 3. 构建约束 ----
    constraint_instances = build_constraints(config_constraints)
    logger.info("Built %d constraints:", len(constraint_instances))
    for obj in constraint_instances:
        logger.info("  - %s", obj.__class__.__name__)

    # ---- 4. 构建并求解 cvxpy 问题 ----
    w = cp.Variable(N)
    cvx_constraints = []
    for constraint_obj in constraint_instances:
        constraint_obj.add_constraints(w, params, cvx_constraints)

    objective = _build_objective(w, params)
    prob = cp.Problem(objective, cvx_constraints)

    # 选择可用的 solver
    chosen_solver = _pick_solver()
    solver_name = chosen_solver.__name__ if hasattr(chosen_solver, '__name__') else str(chosen_solver)

    logger.info("Solving with %s (N=%d, constraints=%d)...", solver_name, N, len(cvx_constraints))
    try:
        prob.solve(solver=chosen_solver, verbose=False)
    except (cp.SolverError, Exception) as e:
        logger.error("%s solver error: %s", solver_name, e)
        # fallback to any available solver
        for s in cp.installed_solvers():
            try:
                prob.solve(solver=getattr(cp, s), verbose=False)
                logger.info("Fallback solver %s succeeded", s)
                break
            except Exception:
                continue

    # ---- 5. 不可行处理（降级安全网）----
    is_fallback = False
    if prob.status not in ('optimal', 'optimal_inaccurate'):
        logger.warning(
            "Problem status: %s. Running infeasibility diagnosis...",
            prob.status,
        )
        diagnosis = diagnose_infeasibility(constraint_instances, params, N)
        for name, result in diagnosis.items():
            logger.warning("  Diagnosis — %s: %s", name, result)

        # 5a. 先自动放宽 threshold（不删约束）
        logger.warning("Attempting threshold relaxation...")
        weights, relax_log = threshold_relaxation_solve(params, N, config_constraints)

        if weights is not None:
            logger.warning(
                "Threshold-relaxed solution found. Relaxations: %s",
                relax_log,
            )
        else:
            # 5b. threshold 放宽失败，再尝试移除约束
            logger.warning(
                "Threshold relaxation exhausted. "
                "Attempting progressive constraint removal..."
            )
            weights, removed, is_fallback = relaxed_solve(
                params, N, config_constraints, fund_info
            )

            if is_fallback:
                logger.warning(
                    "降级至等权重兜底 (%d 只基金各 %.4f%%). Removed: %s",
                    N, 100.0 / N, removed,
                )
            else:
                logger.warning(
                    "Constraint-relaxed solution found. Removed: %s", removed
                )
    else:
        weights = w.value

    # 清理微小数值
    weights = np.array(weights).flatten()
    weights[np.abs(weights) < 1e-8] = 0.0
    # 重新归一化（保证 sum = 1）
    weights = weights / np.sum(weights)

    # ---- 6. 优化后验证 ----
    logger.info("Post-optimization constraint validation:")
    all_valid = True
    for constraint_obj in constraint_instances:
        violations = constraint_obj.validate(weights, params)
        name = constraint_obj.__class__.__name__
        if violations:
            all_valid = False
            for v in violations:
                logger.warning("  VIOLATION [%s]: %s", name, v)
        else:
            logger.info("  PASS [%s]", name)

    if all_valid:
        logger.info("All constraints satisfied.")

    # ---- 7. 诊断: binding constraints ----
    logger.info("Binding constraint diagnostics:")
    for i, c in enumerate(cvx_constraints):
        try:
            dual_val = c.dual_value
            if dual_val is not None:
                if np.isscalar(dual_val):
                    if abs(dual_val) > 1e-4:
                        logger.info("  Constraint %d: dual=%.6f (binding)", i, dual_val)
                elif hasattr(dual_val, '__len__'):
                    n_active = np.sum(np.abs(np.asarray(dual_val).flatten()) > 1e-4)
                    if n_active > 0:
                        logger.info(
                            "  Constraint %d: %d/%d active dual values (binding)",
                            i, n_active, len(dual_val),
                        )
        except Exception:
            pass

    # ---- 8. 组装结果（含不可优化基金，权重=0）----
    ts_codes = fund_info['ts_code'].values if 'ts_code' in fund_info.columns else fund_info.iloc[:, 0].values
    fund_names = fund_info['fund_name'].values if 'fund_name' in fund_info.columns else fund_info.iloc[:, 1].values

    result_df = pd.DataFrame({
        'ts_code': ts_codes,
        'fund_name': fund_names,
        'weight': weights,
    })

    # 把不可优化的基金追加回来（权重=0）
    if ineligible_codes:
        full_fund_info = data.get('fund_info', fund_info)
        inelig_rows = full_fund_info[full_fund_info["ts_code"].isin(ineligible_codes)]
        for _, row in inelig_rows.iterrows():
            result_df = pd.concat([result_df, pd.DataFrame({
                'ts_code': [row['ts_code']],
                'fund_name': [row['fund_name']],
                'weight': [0.0],
            })], ignore_index=True)
        logger.info(
            "结果含 %d 只可优化基金 + %d 只未参与优化基金(权重=0)",
            len(ts_codes), len(ineligible_codes),
        )

    result_df = result_df.sort_values('weight', ascending=False).reset_index(drop=True)

    if save_output:
        if as_of_date is not None:
            date_suffix = as_of_date.strftime("%Y%m%d")
            output_path = OUTPUT_DIR / f'portfolio_weights_{date_suffix}.csv'
        else:
            output_path = OUTPUT_DIR / 'portfolio_weights.csv'
        result_df.to_csv(output_path, index=False, encoding='utf-8-sig')
        logger.info("Portfolio weights saved to %s", output_path)
    else:
        logger.info("Step 5 完成 (不保存中间文件)")

    # 记录 w_prev 用于下期
    result_df['as_of_date'] = as_of_date.strftime("%Y%m%d") if as_of_date else ''

    # ---- 9. 打印摘要 ----
    print("\n" + "=" * 70)
    print("  组合优化结果摘要")
    if is_fallback:
        print("  [等权重兜底模式 — 优化器不可行]")
    print("=" * 70)

    print("\n  权重分配:")
    print("  " + "-" * 50)
    for _, row in result_df.iterrows():
        print(f"  {row['fund_name']:<30s}  {row['weight']:>8.4%}")
    print("  " + "-" * 50)
    print(f"  {'合计':<30s}  {result_df['weight'].sum():>8.4%}")

    # 预期 alpha
    port_alpha_annual = weights @ E_annual
    port_alpha_daily = weights @ E_daily
    print(f"\n  预期年化 Alpha:    {port_alpha_annual:>10.4%}")
    print(f"  预期日频 Alpha:    {port_alpha_daily:>10.6f}")

    # 预期波动率 (cov_values 已是年化协方差)
    port_var_annual = weights @ cov_values @ weights
    port_vol_annual = np.sqrt(port_var_annual)
    print(f"  预期年化波动率:    {port_vol_annual:>10.4%}")
    print(f"  预期日频波动率:    {np.sqrt(port_var_annual / 252):>10.6f}")

    # 信息比率
    if port_vol_annual > 1e-10:
        ir = port_alpha_annual / port_vol_annual
        print(f"  信息比率 (IR):     {ir:>10.4f}")

    # 约束检查
    status_str = '全部通过' if all_valid else '存在违规'
    if is_fallback:
        status_str = '等权重兜底 (优化器不可行)'
    print(f"\n  约束检查: {status_str}")

    # 因子暴露对比
    if isinstance(factor_exposure, pd.DataFrame):
        from shared.constants import SHORT_TO_CN
        X = factor_exposure.values
        bench_factor = benchmark_exposure.get('factor', {})
        print("\n  因子暴露对比:")
        print("  " + "-" * 50)
        for k, col in enumerate(factor_exposure.columns):
            port_exp = weights @ X[:, k]
            if isinstance(bench_factor, dict):
                bench_val = bench_factor.get(col, 0.0)
            elif hasattr(bench_factor, 'get'):
                bench_val = bench_factor.get(col, 0.0)
            else:
                bench_val = 0.0
            diff = port_exp - bench_val
            col_cn = SHORT_TO_CN.get(col, col)
            print(f"  {col_cn:<30s}  组合={port_exp:>+8.4f}  基准={bench_val:>+8.4f}  偏离={diff:>+8.4f}")

    print("\n" + "=" * 70)

    return result_df


if __name__ == '__main__':
    main()
