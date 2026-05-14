from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from dashboard.adapters.base import ModuleAdapter
from dashboard.adapters.io import clean_industry_name, read_csv, read_pickle
from dashboard.schema import ModuleMetadata, ViewModel


class Stage2Adapter(ModuleAdapter):
    metadata = ModuleMetadata(
        module_id="stage2",
        display_name="Stage 2 组合构建",
        version="1.1",
        provides_views=["weights", "factor_exposure", "industry_exposure", "report"],
        depends_on=["stage1"],
    )

    @property
    def output_dir(self) -> Path:
        return self.project_root / "stage2" / "outputs"

    def load_views(self, run_result=None) -> dict[str, ViewModel]:
        output_dir = self.stage_output_dir("stage2", run_result)
        weights = read_csv(output_dir / "portfolio_weights.csv")
        factor = read_csv(output_dir / "factor_exposure_comparison.csv")
        industry = read_csv(output_dir / "industry_exposure_comparison.csv")
        report = read_csv(output_dir / "portfolio_report.csv")
        generated = _generated_report_views(weights, read_pickle(output_dir / "optimization_inputs.pkl"))
        if factor.empty:
            factor = generated["factor"]
        if industry.empty:
            industry = generated["industry"]
        if report.empty:
            report = generated["report"]
        if not industry.empty and "industry" in industry.columns:
            industry["industry"] = industry["industry"].map(clean_industry_name)
        return {
            "weights": ViewModel("weights", "目标权重", "table", weights, "stage2/outputs/portfolio_weights.csv"),
            "factor_exposure": ViewModel("factor_exposure", "因子暴露对比", "bar", factor, "stage2/outputs/factor_exposure_comparison.csv"),
            "industry_exposure": ViewModel("industry_exposure", "行业暴露对比", "bar", industry, "stage2/outputs/industry_exposure_comparison.csv"),
            "report": ViewModel("report", "组合报告", "table", report, "stage2/outputs/portfolio_report.csv"),
        }


def _generated_report_views(weights: pd.DataFrame, inputs) -> dict[str, pd.DataFrame]:
    empty = {"report": pd.DataFrame(), "factor": pd.DataFrame(), "industry": pd.DataFrame()}
    if weights.empty or not isinstance(inputs, dict) or "ts_code" not in weights.columns or "weight" not in weights.columns:
        return empty

    w = weights.set_index("ts_code")["weight"].astype(float)
    alpha = _to_series(_input_value(inputs, "E", "alpha_vector")).reindex(w.index)
    cov = _to_frame(_input_value(inputs, "covariance", "cov_matrix"), w.index, w.index)
    factor_exp = _to_frame(inputs.get("factor_exposure"))
    industry_exp = _to_frame(inputs.get("industry_exposure"))
    bench_factor, bench_industry = _benchmark_exposures(inputs)

    return {
        "report": _summary_report(w, alpha, cov),
        "factor": _exposure_comparison(w, factor_exp, bench_factor, "factor"),
        "industry": _exposure_comparison(w, industry_exp, bench_industry, "industry"),
    }


def _input_value(inputs: dict, *keys: str):
    for key in keys:
        if key in inputs and inputs[key] is not None:
            return inputs[key]
    return None


def _to_series(value) -> pd.Series:
    if isinstance(value, pd.Series):
        return pd.to_numeric(value, errors="coerce")
    if isinstance(value, pd.DataFrame) and value.shape[1] == 1:
        return pd.to_numeric(value.iloc[:, 0], errors="coerce")
    return pd.Series(dtype=float)


def _to_frame(value, index=None, columns=None) -> pd.DataFrame:
    if isinstance(value, pd.DataFrame):
        return value.apply(pd.to_numeric, errors="coerce")
    if isinstance(value, np.ndarray) and index is not None and columns is not None:
        return pd.DataFrame(value, index=index, columns=columns).apply(pd.to_numeric, errors="coerce")
    return pd.DataFrame()


def _benchmark_exposures(inputs: dict) -> tuple[pd.Series, pd.Series]:
    bench = inputs.get("benchmark_exposure") or inputs.get("benchmark") or {}
    if isinstance(bench, dict):
        factor = _to_series(bench.get("factor_exposure", bench.get("factor")))
        industry = _to_series(bench.get("industry_exposure", bench.get("industry")))
        return factor, industry
    return _to_series(inputs.get("benchmark_factor")), _to_series(inputs.get("benchmark_industry"))


def _summary_report(w: pd.Series, alpha: pd.Series, cov: pd.DataFrame) -> pd.DataFrame:
    rows = [{"metric": "n_funds", "value": len(w)}]
    port_alpha = float((w * alpha).sum()) if not alpha.dropna().empty else None
    if port_alpha is not None:
        rows.append({"metric": "expected_alpha_annual", "value": port_alpha})
    if not cov.empty:
        cov_aligned = cov.reindex(index=w.index, columns=w.index).fillna(0.0)
        port_var = float(w.values @ cov_aligned.values @ w.values)
        port_vol = float(np.sqrt(port_var)) if port_var > 0 else 0.0
        equal_w = pd.Series(1.0 / len(w), index=w.index)
        diff = w - equal_w
        te_var = float(diff.values @ cov_aligned.values @ diff.values)
        tracking_error = float(np.sqrt(te_var)) if te_var > 0 else 0.0
        rows.extend(
            [
                {"metric": "expected_volatility_annual", "value": port_vol},
                {"metric": "tracking_error_annual", "value": tracking_error},
                {"metric": "information_ratio", "value": port_alpha / tracking_error if tracking_error > 0 and port_alpha is not None else 0.0},
            ]
        )
    return pd.DataFrame(rows)


def _exposure_comparison(w: pd.Series, exposure: pd.DataFrame, benchmark: pd.Series, key_col: str) -> pd.DataFrame:
    if exposure.empty or benchmark.empty:
        return pd.DataFrame()
    aligned = exposure.reindex(w.index).fillna(0.0)
    portfolio = aligned.mul(w, axis=0).sum(axis=0)
    rows = []
    for key, value in portfolio.items():
        bench_value = float(benchmark.get(key, 0.0))
        rows.append({key_col: key, "portfolio": float(value), "benchmark": bench_value, "deviation": float(value) - bench_value})
    return pd.DataFrame(rows)
