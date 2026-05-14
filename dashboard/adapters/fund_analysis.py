from __future__ import annotations

from pathlib import Path

import pandas as pd

from dashboard.adapters.base import ModuleAdapter
from dashboard.adapters.io import (
    FACTOR_LABELS,
    clean_industry_name,
    dated_files,
    file_date,
    load_fund_nav,
    load_index_nav,
    read_csv,
    read_pickle,
    resolve_fund_nav_file,
)
from dashboard.schema import ModuleMetadata, ViewModel


FACTOR_COLS = list(FACTOR_LABELS)


class FundAnalysisAdapter(ModuleAdapter):
    metadata = ModuleMetadata(
        module_id="fund_analysis",
        display_name="单基金分析",
        version="1.1",
        provides_views=[
            "fund_list",
            "style_exposure",
            "style_history",
            "style_contribution",
            "industry_exposure",
            "industry_contribution",
            "alpha_exposure",
            "score_history",
            "nav",
        ],
        depends_on=["stage1"],
    )

    @property
    def output_dir(self) -> Path:
        return getattr(self, "_active_output_dir", self.project_root / "stage1" / "outputs")

    def load_views(self, run_result=None) -> dict[str, ViewModel]:
        self._active_output_dir = self.stage_output_dir("stage1", run_result)
        try:
            benchmark_code = _benchmark_code(run_result)
            style_history = self._style_history()
            industry_exposure = self._industry_exposure()
            return {
                "fund_list": ViewModel("fund_list", "基金列表", "table", self._fund_list(), "stage1/outputs/final_rankings.csv"),
                "style_exposure": ViewModel("style_exposure", "风格暴露截面", "table", self._latest_cross_section(style_history), "stage1/outputs/factor_portraits.pkl"),
                "style_history": ViewModel("style_history", "风格暴露历史", "line", style_history, "stage1/outputs/factor_portraits.pkl"),
                "style_contribution": ViewModel(
                    "style_contribution",
                    "风格收益贡献",
                    "table",
                    self._style_contribution(style_history),
                    "stage1/outputs/factor_portraits.pkl + Data/processed/cne5_factor_returns.parquet",
                    note="用截面暴露 × 截面后约 63 个交易日因子累计收益估算，仅用于解释收益来源。",
                ),
                "industry_exposure": ViewModel("industry_exposure", "行业暴露历史", "table", industry_exposure, "stage1/outputs/industry_portraits.pkl"),
                "industry_contribution": ViewModel(
                    "industry_contribution",
                    "行业收益贡献",
                    "table",
                    self._industry_contribution(industry_exposure),
                    "stage1/outputs/industry_portraits.pkl + Data/sw_daily",
                    note="用行业权重 × 截面后约 63 个交易日申万一级行业累计收益估算，仅用于解释收益来源。",
                ),
                "alpha_exposure": ViewModel("alpha_exposure", "Alpha 信号暴露", "table", self._alpha_exposure(), "stage1/outputs/fund_alpha_exposure_*.csv"),
                "score_history": ViewModel("score_history", "历史维度得分", "line", self._score_history(), "stage1/outputs/dimension_scores_*.csv"),
                "nav": ViewModel("nav", "基金业绩与回撤", "series", self._fund_nav_frame(benchmark_code), f"Data/fund_nav + Data/index_daily/{benchmark_code}.csv"),
            }
        finally:
            self.__dict__.pop("_active_output_dir", None)

    def _fund_list(self) -> pd.DataFrame:
        rankings = self._read_output_csv("final_rankings.csv")
        if rankings.empty:
            return self._read_output_csv("fund_registry.csv")
        cols = [c for c in ["ts_code", "fund_name", "category", "manager", "composite_score", "rank", "confidence"] if c in rankings.columns]
        return rankings[cols] if cols else rankings

    def _latest_cross_section(self, long_df: pd.DataFrame) -> pd.DataFrame:
        if long_df.empty or "date" not in long_df.columns:
            return pd.DataFrame()
        latest_date = long_df["date"].max()
        return long_df[long_df["date"] == latest_date].copy()

    def _style_history(self) -> pd.DataFrame:
        portraits = self._read_output_pickle("factor_portraits.pkl")
        if not isinstance(portraits, dict):
            return pd.DataFrame()
        rows = []
        for code, df in portraits.items():
            if not isinstance(df, pd.DataFrame) or df.empty:
                continue
            tmp = df.reset_index()
            if "end_date" not in tmp.columns:
                continue
            tmp["end_date"] = pd.to_datetime(tmp["end_date"], errors="coerce")
            for _, row in tmp.iterrows():
                for factor in FACTOR_COLS:
                    if factor in tmp.columns:
                        rows.append(
                            {
                                "ts_code": code,
                                "date": row.get("end_date"),
                                "report_type": row.get("report_type"),
                                "ann_date": row.get("ann_date"),
                                "factor_date": row.get("factor_date"),
                                "is_simulated": row.get("is_simulated"),
                                "factor": factor,
                                "factor_cn": FACTOR_LABELS.get(factor, factor),
                                "value": row.get(factor),
                            }
                        )
        result = pd.DataFrame(rows)
        if result.empty:
            return result
        result["value"] = pd.to_numeric(result["value"], errors="coerce")
        return result.dropna(subset=["date", "value"]).sort_values(["ts_code", "date", "factor"])

    def _industry_exposure(self) -> pd.DataFrame:
        portraits = self._read_output_pickle("industry_portraits.pkl")
        if not isinstance(portraits, dict):
            return pd.DataFrame()
        rows = []
        for code, df in portraits.items():
            if not isinstance(df, pd.DataFrame) or df.empty:
                continue
            tmp = df.reset_index()
            if "end_date" not in tmp.columns:
                continue
            tmp["end_date"] = pd.to_datetime(tmp["end_date"], errors="coerce")
            industry_cols = [c for c in tmp.columns if str(c).startswith("ind_")]
            for _, row in tmp.iterrows():
                for industry_col in industry_cols:
                    weight = row.get(industry_col)
                    if pd.isna(weight):
                        continue
                    rows.append(
                        {
                            "ts_code": code,
                            "date": row.get("end_date"),
                            "report_type": row.get("report_type"),
                            "ann_date": row.get("ann_date"),
                            "is_simulated": row.get("is_simulated"),
                            "industry": clean_industry_name(industry_col),
                            "weight": weight,
                        }
                    )
        result = pd.DataFrame(rows)
        if result.empty:
            return result
        result["weight"] = pd.to_numeric(result["weight"], errors="coerce")
        return result.dropna(subset=["date", "weight"]).sort_values(["ts_code", "date", "industry"])

    def _style_contribution(self, style_history: pd.DataFrame) -> pd.DataFrame:
        factor_returns = self._load_factor_returns()
        if style_history.empty or factor_returns.empty:
            return pd.DataFrame()
        contribution_base = _preferred_contribution_rows(style_history, ["ts_code", "date", "report_type", "factor"])
        return_table = _forward_return_table(factor_returns, contribution_base[["date", "factor"]].drop_duplicates(), "factor", "factor_return")
        if return_table.empty:
            return pd.DataFrame()
        result = contribution_base.merge(return_table, on=["date", "factor"], how="inner")
        result["estimated_contribution"] = pd.to_numeric(result["value"], errors="coerce") * pd.to_numeric(result["factor_return"], errors="coerce")
        return result[
            [
                "ts_code",
                "date",
                "report_type",
                "factor",
                "factor_cn",
                "value",
                "period_start",
                "period_end",
                "factor_return",
                "estimated_contribution",
            ]
        ]

    def _load_factor_returns(self) -> pd.DataFrame:
        parquet_file = self.project_root / "Data" / "processed" / "cne5_factor_returns.parquet"
        cache_file = self.project_root / "dashboard" / "cache" / "cne5_factor_returns.csv"
        factor_returns = pd.DataFrame()
        if parquet_file.exists():
            try:
                factor_returns = pd.read_parquet(parquet_file, columns=FACTOR_COLS)
            except Exception:
                factor_returns = pd.DataFrame()
        if factor_returns.empty and cache_file.exists():
            factor_returns = read_csv(cache_file)
            if "trade_date" in factor_returns.columns:
                factor_returns["trade_date"] = pd.to_datetime(factor_returns["trade_date"], errors="coerce")
                factor_returns = factor_returns.dropna(subset=["trade_date"]).set_index("trade_date")
        if factor_returns.empty:
            return factor_returns
        factor_returns.index = pd.to_datetime(factor_returns.index, errors="coerce")
        factor_returns = factor_returns[[col for col in FACTOR_COLS if col in factor_returns.columns]].sort_index()
        return factor_returns.apply(pd.to_numeric, errors="coerce")

    def _industry_contribution(self, industry_exposure: pd.DataFrame) -> pd.DataFrame:
        if industry_exposure.empty:
            return pd.DataFrame()
        industry_returns = self._load_industry_returns()
        if industry_returns.empty:
            return pd.DataFrame()
        contribution_base = _preferred_contribution_rows(industry_exposure, ["ts_code", "date", "report_type", "industry"])
        return_table = _forward_return_table(industry_returns, contribution_base[["date", "industry"]].drop_duplicates(), "industry", "industry_return")
        if return_table.empty:
            return pd.DataFrame()
        result = contribution_base.merge(return_table, on=["date", "industry"], how="inner")
        result["estimated_contribution"] = pd.to_numeric(result["weight"], errors="coerce") * pd.to_numeric(result["industry_return"], errors="coerce")
        return result[
            [
                "ts_code",
                "date",
                "report_type",
                "industry",
                "weight",
                "period_start",
                "period_end",
                "industry_return",
                "estimated_contribution",
            ]
        ]

    def _load_industry_returns(self) -> pd.DataFrame:
        rows = []
        for path in sorted((self.project_root / "Data" / "sw_daily").glob("*.csv")):
            df = read_csv(path)
            if df.empty or "trade_date" not in df.columns or "pct_change" not in df.columns or "name" not in df.columns:
                continue
            name = str(df["name"].dropna().iloc[0]) if not df["name"].dropna().empty else path.stem
            tmp = df[["trade_date", "pct_change"]].copy()
            tmp["trade_date"] = pd.to_datetime(tmp["trade_date"], format="%Y%m%d", errors="coerce")
            tmp[name] = pd.to_numeric(tmp["pct_change"], errors="coerce") / 100.0
            rows.append(tmp.dropna(subset=["trade_date"]).set_index("trade_date")[[name]])
        if not rows:
            return pd.DataFrame()
        return pd.concat(rows, axis=1).sort_index()

    def _alpha_exposure(self) -> pd.DataFrame:
        for name in ["fund_alpha_exposure_latest.csv", "fund_alpha_exposure_longterm.csv"]:
            df = self._read_output_csv(name)
            if not df.empty:
                return df
        return pd.DataFrame()

    def _read_output_csv(self, name: str) -> pd.DataFrame:
        df = read_csv(self.output_dir / name)
        if not df.empty or self.output_dir == self.project_root / "stage1" / "outputs":
            return df
        return read_csv(self.project_root / "stage1" / "outputs" / name)

    def _read_output_pickle(self, name: str):
        obj = read_pickle(self.output_dir / name)
        if obj is not None or self.output_dir == self.project_root / "stage1" / "outputs":
            return obj
        return read_pickle(self.project_root / "stage1" / "outputs" / name)

    def _score_history(self) -> pd.DataFrame:
        rows = []
        for path in dated_files(self.output_dir, "dimension_scores"):
            date = file_date(path)
            df = read_csv(path)
            if date is None or df.empty or "ts_code" not in df.columns:
                continue
            value_cols = [c for c in df.columns if c.endswith("_score") or c == "composite_score"]
            for _, row in df.iterrows():
                for col in value_cols:
                    rows.append({"date": date, "ts_code": row.get("ts_code"), "metric": col, "value": row.get(col)})
        return pd.DataFrame(rows)

    def _fund_nav_frame(self, benchmark_code: str) -> pd.DataFrame:
        fund_list = self._fund_list()
        if fund_list.empty or "ts_code" not in fund_list.columns:
            return pd.DataFrame()
        nav_dir = self.project_root / "Data" / "fund_nav"
        frames = []
        for code in fund_list["ts_code"].dropna().astype(str).tolist():
            nav = load_fund_nav(resolve_fund_nav_file(nav_dir, code))
            if nav.empty:
                continue
            frame = nav.rename("基金业绩").to_frame().reset_index().rename(columns={"nav_date": "date", "index": "date"})
            frame["ts_code"] = code
            frames.append(frame)
        if not frames:
            return pd.DataFrame()
        result = pd.concat(frames, ignore_index=True)
        benchmark = load_index_nav(self.project_root / "Data" / "index_daily" / f"{benchmark_code}.csv").rename("基准业绩")
        if benchmark.empty:
            return result
        merged = []
        for code, group in result.groupby("ts_code"):
            group = group.set_index("date").sort_index()
            bench = benchmark[(benchmark.index >= group.index.min()) & (benchmark.index <= group.index.max())]
            if not bench.empty:
                bench = bench / bench.iloc[0]
                group = group.join(bench, how="left").ffill()
            merged.append(group.reset_index().rename(columns={"index": "date"}).assign(ts_code=code))
        final = pd.concat(merged, ignore_index=True) if merged else result
        return final.rename(columns={"index": "date"})


def _benchmark_code(run_result) -> str:
    try:
        return run_result.params_snapshot.get("stage2", {}).get("benchmark", {}).get("index_code", "000300_SH")
    except AttributeError:
        return "000300_SH"


def _preferred_contribution_rows(df: pd.DataFrame, subset: list[str]) -> pd.DataFrame:
    if df.empty or "report_type" not in df.columns:
        return df
    priority = {"annual": 0, "semi_annual": 1, "q4_quarterly": 2, "q3_quarterly": 3, "q2_quarterly": 4, "q1_quarterly": 5}
    out = df.copy()
    out["_report_priority"] = out["report_type"].map(priority).fillna(9)
    out = out.sort_values(["ts_code", "date", "_report_priority"])
    return out.drop_duplicates(subset=subset, keep="first").drop(columns=["_report_priority"])


def _forward_return_table(returns: pd.DataFrame, pairs: pd.DataFrame, key_col: str, value_col: str, window_days: int = 63) -> pd.DataFrame:
    if returns.empty or pairs.empty:
        return pd.DataFrame()
    rows = []
    returns = returns.sort_index()
    for _, pair in pairs.iterrows():
        date = pd.Timestamp(pair["date"])
        column = pair[key_col]
        if column not in returns.columns:
            continue
        window = returns.loc[returns.index > date, column].dropna().head(window_days)
        if window.empty:
            continue
        rows.append(
            {
                "date": date,
                key_col: column,
                "period_start": window.index.min(),
                "period_end": window.index.max(),
                value_col: float((1.0 + window).prod() - 1.0),
            }
        )
    return pd.DataFrame(rows)
