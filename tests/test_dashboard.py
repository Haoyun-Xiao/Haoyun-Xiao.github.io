from __future__ import annotations

from pathlib import Path

import pandas as pd
import pickle

from dashboard.adapters import build_default_registry
from dashboard.adapters.attribution import AttributionAdapter
from dashboard.adapters.fund_analysis import FundAnalysisAdapter
from dashboard.adapters.io import display_dataframe, read_csv, rename_fund_code_columns, replace_code_only_fund_columns, resolve_fund_nav_file
from dashboard.components.charts import _year_start_ticks
from dashboard.adapters.stage2 import Stage2Adapter
from dashboard.adapters.stage3 import Stage3Adapter
from dashboard.execution.artifacts import ArtifactStore
from dashboard.execution import DashboardOrchestrator
from dashboard.schema import DashboardRunResult, ViewModel
from dashboard.schema.parameters import build_stage_params, default_parameter_schema
from dashboard.views.fund_center import _cross_section_choices, _filter_cross_section
from dashboard.views.attribution_center import _daily_contribution_table
from dashboard.views.portfolio_center import _stage2_exposure_table
from dashboard.views.backtest_control import _defaults_from_snapshot
from dashboard.views.fund_research import _dimension_score_display, _score_snapshot_choices
from dashboard.views.portfolio_construction import _construction_view_keys
from dashboard.views.post_system import build_data_health_table
from dashboard.views.return_attribution import SINGLE_FUND_CONTRIBUTION_KEYS
from dashboard.views.risk_exposure import SINGLE_FUND_EXPOSURE_KEYS


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_dashboard_registry_loads_default_modules():
    registry = build_default_registry(PROJECT_ROOT)
    module_ids = {adapter.metadata.module_id for adapter in registry.all()}
    assert {"stage1", "stage2", "stage3", "stage4", "fund_analysis"}.issubset(module_ids)


def test_dashboard_adapters_return_view_models():
    registry = build_default_registry(PROJECT_ROOT)
    result = DashboardRunResult(run_id="test", status="success", started_at=__import__("datetime").datetime.now())
    for adapter in registry.all():
        views = adapter.load_views(result)
        assert views
        assert all(isinstance(view, ViewModel) for view in views.values())


def test_dashboard_parameter_schema_maps_only_whitelisted_values():
    schema = default_parameter_schema(["Fund A", "Fund B"])
    values = {item.key: item.default for item in schema}
    params = build_stage_params(values, schema)
    assert set(params) == {"stage1", "stage2", "stage3", "stage4"}
    assert params["stage2"]["fund_pool"] == ["Fund A", "Fund B"]
    assert params["stage3"]["transaction_cost"] == 0.003
    assert params["stage2"]["optimization"]["turnover_penalty_lambda"] == 0.003
    assert "transaction_cost" not in params["stage2"]["optimization"]
    assert params["stage4"]["monitoring"]["max_consecutive_nav_gap_days"] == 5


def test_dashboard_orchestrator_loads_existing_results():
    registry = build_default_registry(PROJECT_ROOT)
    orchestrator = DashboardOrchestrator(PROJECT_ROOT, registry)
    result = orchestrator.load_existing({})
    assert result.status == "success"
    assert "stage1" in result.views
    assert "fund_analysis" in result.views


def test_dashboard_orchestrator_marks_missing_outputs_as_idle(tmp_path):
    registry = build_default_registry(tmp_path)
    orchestrator = DashboardOrchestrator(tmp_path, registry)

    result = orchestrator.load_existing({})

    assert result.status == "idle"
    assert "No complete existing output artifacts" in result.raw_logs


def test_fund_nav_resolves_codes_with_and_without_of_suffix(tmp_path):
    nav_dir = tmp_path / "fund_nav"
    nav_dir.mkdir()
    (nav_dir / "001564.csv").write_text("nav_date,adj_nav\n20250101,1.0\n", encoding="utf-8")

    resolved = resolve_fund_nav_file(nav_dir, "001564.OF")

    assert resolved == nav_dir / "001564.csv"


def test_read_csv_returns_empty_dataframe_for_empty_file(tmp_path):
    empty_file = tmp_path / "empty.csv"
    empty_file.write_text("", encoding="utf-8")

    df = read_csv(empty_file)

    assert isinstance(df, pd.DataFrame)
    assert df.empty


def test_fund_analysis_nav_uses_selected_benchmark_and_chinese_columns():
    adapter = FundAnalysisAdapter(PROJECT_ROOT)
    result = DashboardRunResult(
        run_id="test",
        status="success",
        started_at=__import__("datetime").datetime.now(),
        params_snapshot={"stage2": {"benchmark": {"index_code": "000905_SH"}}},
    )

    nav = adapter.load_views(result)["nav"].data

    assert isinstance(nav, pd.DataFrame)
    assert {"date", "ts_code", "基金业绩", "基准业绩"}.issubset(nav.columns)
    assert not nav.empty


def test_fund_analysis_exposures_keep_cross_section_dates_and_contributions():
    adapter = FundAnalysisAdapter(PROJECT_ROOT)
    views = adapter.load_views(DashboardRunResult(run_id="test", status="success", started_at=__import__("datetime").datetime.now()))

    style_history = views["style_history"].data
    industry_exposure = views["industry_exposure"].data
    style_contribution = views["style_contribution"].data
    industry_contribution = views["industry_contribution"].data

    assert {"ts_code", "date", "report_type", "factor", "value"}.issubset(style_history.columns)
    assert style_history["date"].nunique() > 1
    assert {"ts_code", "date", "report_type", "industry", "weight"}.issubset(industry_exposure.columns)
    assert industry_exposure["date"].nunique() > 1
    assert {"factor_return", "estimated_contribution"}.issubset(style_contribution.columns)
    assert {"industry_return", "estimated_contribution"}.issubset(industry_contribution.columns)


def test_stage3_nav_uses_selected_benchmark_with_chinese_columns():
    adapter = Stage3Adapter(PROJECT_ROOT)
    result = DashboardRunResult(
        run_id="test",
        status="success",
        started_at=__import__("datetime").datetime.now(),
        params_snapshot={"stage2": {"benchmark": {"index_code": "000905_SH"}}},
    )

    nav = adapter.load_views(result)["nav"].data

    if not nav.empty:
        assert {"组合业绩", "基准业绩"}.issubset(nav.columns)


def test_stage2_adapter_rebuilds_report_views_from_current_inputs_when_csvs_missing(tmp_path):
    stage2_dir = tmp_path / "artifacts" / "stage2"
    stage2_dir.mkdir(parents=True)
    pd.DataFrame(
        {
            "ts_code": ["000001.OF", "000002.OF"],
            "fund_name": ["Fund A", "Fund B"],
            "weight": [0.6, 0.4],
        }
    ).to_csv(stage2_dir / "portfolio_weights.csv", index=False, encoding="utf-8-sig")
    inputs = {
        "alpha_vector": pd.Series({"000001.OF": 0.10, "000002.OF": 0.04}),
        "cov_matrix": pd.DataFrame(
            [[0.04, 0.01], [0.01, 0.09]],
            index=["000001.OF", "000002.OF"],
            columns=["000001.OF", "000002.OF"],
        ),
        "factor_exposure": pd.DataFrame(
            {"BETA": [0.8, 1.2], "RSTR": [0.1, -0.2]},
            index=["000001.OF", "000002.OF"],
        ),
        "industry_exposure": pd.DataFrame(
            {"ind_银行": [0.3, 0.1], "ind_电子": [0.2, 0.5]},
            index=["000001.OF", "000002.OF"],
        ),
        "benchmark": {
            "factor_exposure": pd.Series({"BETA": 1.0, "RSTR": 0.0}),
            "industry_exposure": pd.Series({"ind_银行": 0.2, "ind_电子": 0.3}),
        },
    }
    with (stage2_dir / "optimization_inputs.pkl").open("wb") as file:
        pickle.dump(inputs, file)

    result = DashboardRunResult(
        run_id="test",
        status="success",
        started_at=__import__("datetime").datetime.now(),
        artifacts={"stage2": stage2_dir},
    )

    views = Stage2Adapter(tmp_path).load_views(result)

    assert not views["report"].empty
    assert views["factor_exposure"].data["portfolio"].round(6).tolist() == [0.96, -0.02]
    assert views["industry_exposure"].data["portfolio"].round(6).tolist() == [0.22, 0.32]


def test_stage2_exposure_table_keeps_only_dimension_and_portfolio_exposure():
    df = pd.DataFrame(
        {
            "factor": ["BETA", "RSTR"],
            "portfolio": [0.8, -0.2],
            "benchmark": [1.0, 0.0],
            "deviation": [-0.2, -0.2],
        }
    )

    table = _stage2_exposure_table(df, "factor")

    assert table.columns.tolist() == ["factor", "portfolio"]
    assert table["portfolio"].tolist() == [0.8, -0.2]


def test_stage3_adapter_returns_empty_attribution_views_when_files_missing(tmp_path):
    project_root = tmp_path
    (project_root / "stage3" / "outputs").mkdir(parents=True)
    adapter = Stage3Adapter(project_root)

    views = adapter.load_views(DashboardRunResult(run_id="test", status="success", started_at=__import__("datetime").datetime.now()))

    assert "attribution_daily_fund" not in views
    assert "attribution_period_fund" not in views


def test_fund_analysis_uses_base_portraits_when_run_artifact_omits_static_files(tmp_path):
    base_output = tmp_path / "stage1" / "outputs"
    artifact_output = tmp_path / "artifacts" / "stage1"
    base_output.mkdir(parents=True)
    artifact_output.mkdir(parents=True)
    pd.DataFrame({"ts_code": ["000001.OF"], "fund_name": ["Fund A"]}).to_csv(
        artifact_output / "final_rankings.csv",
        index=False,
        encoding="utf-8-sig",
    )
    factor_portraits = {
        "000001.OF": pd.DataFrame(
            {"report_type": ["annual"], "ann_date": ["2025-03-31"], "BETA": [0.8]},
            index=pd.Index([pd.Timestamp("2024-12-31")], name="end_date"),
        )
    }
    industry_portraits = {
        "000001.OF": pd.DataFrame(
            {"report_type": ["annual"], "ann_date": ["2025-03-31"], "ind_银行": [0.3]},
            index=pd.Index([pd.Timestamp("2024-12-31")], name="end_date"),
        )
    }
    with (base_output / "factor_portraits.pkl").open("wb") as file:
        pickle.dump(factor_portraits, file)
    with (base_output / "industry_portraits.pkl").open("wb") as file:
        pickle.dump(industry_portraits, file)
    result = DashboardRunResult(
        run_id="test",
        status="success",
        started_at=__import__("datetime").datetime.now(),
        artifacts={"stage1": artifact_output},
    )

    views = FundAnalysisAdapter(tmp_path).load_views(result)

    assert not views["style_history"].empty
    assert not views["industry_exposure"].empty


def test_attribution_adapter_returns_empty_views_when_files_missing(tmp_path):
    project_root = tmp_path
    (project_root / "stage3" / "outputs").mkdir(parents=True)
    adapter = AttributionAdapter(project_root)

    views = adapter.load_views(DashboardRunResult(run_id="test", status="success", started_at=__import__("datetime").datetime.now()))

    expected = {"daily_fund", "period_fund", "category", "weight_return", "rebalance", "style", "industry", "checks"}
    assert expected.issubset(views)
    assert all(isinstance(views[key], ViewModel) for key in expected)
    assert all(views[key].empty for key in expected)


def test_artifact_capture_excludes_stale_output_files(tmp_path):
    project_root = tmp_path
    outputs = project_root / "stage3" / "outputs"
    outputs.mkdir(parents=True)
    stale = outputs / "optimization_failures.csv"
    fresh = outputs / "weights_history.csv"
    stale.write_text("date,stage,message\n2021-02-01,stage2_step5,old failure\n", encoding="utf-8")
    since_ts = stale.stat().st_mtime + 5
    fresh.write_text("date,A\n2021-02-01,1.0\n", encoding="utf-8")
    import os

    os.utime(fresh, (since_ts + 1, since_ts + 1))

    result = DashboardRunResult(
        run_id="run_a",
        status="success",
        started_at=__import__("datetime").datetime.now(),
        finished_at=__import__("datetime").datetime.now(),
        project_root=project_root,
    )
    store = ArtifactStore(project_root)

    artifact_dir = store.capture(result, since_ts)

    assert not (artifact_dir / "stage3" / "optimization_failures.csv").exists()
    assert (artifact_dir / "stage3" / "weights_history.csv").exists()
    latest = store.load_latest()
    assert latest is not None
    assert latest.artifacts["stage3"] == artifact_dir / "stage3"


def test_artifact_store_lists_and_orchestrator_loads_specific_run(tmp_path):
    registry = build_default_registry(tmp_path)
    orchestrator = DashboardOrchestrator(tmp_path, registry)
    store = orchestrator.artifact_store
    for run_id, status in [("run_a", "success"), ("run_b", "failed")]:
        run_dir = store.root / run_id
        run_dir.mkdir(parents=True)
        (run_dir / "manifest.json").write_text(
            __import__("json").dumps(
                {
                    "run_id": run_id,
                    "status": status,
                    "started_at": "2026-05-13T10:00:00",
                    "finished_at": f"2026-05-13T10:00:0{1 if run_id == 'run_a' else 2}",
                    "params_snapshot": {"stage2": {"constraints": {"max_weight": {"max_weight": 0.35}}}},
                    "artifacts": {},
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    runs = orchestrator.list_runs()
    loaded = orchestrator.load_run("run_a")

    assert [run["run_id"] for run in runs] == ["run_b", "run_a"]
    assert loaded is not None
    assert loaded.run_id == "run_a"
    assert "stage1" in loaded.views


def test_backtest_control_defaults_prefer_params_snapshot():
    schema = default_parameter_schema(["Fund A", "Fund B"])
    snapshot = {
        "stage2": {
            "fund_pool": ["Fund B"],
            "constraints": {"max_weight": {"enabled": True, "max_weight": 0.35}},
        },
        "stage1": {"performance_dimensions": {"weights": {"absolute_return": 0.7}}},
    }

    defaults = _defaults_from_snapshot(schema, snapshot)

    assert defaults["fund_pool"] == ["Fund B"]
    assert defaults["constraints"]["max_weight"]["max_weight"] == 0.35
    assert defaults["performance_dimensions.weights"]["absolute_return"] == 0.7


def test_dimension_score_display_keeps_scorecard_rows():
    view = ViewModel(
        "dimension_scores",
        "维度打分卡",
        "table",
        pd.DataFrame(
            {
                "ts_code": ["000001.OF"],
                "fund_name": ["Fund A"],
                "excess_return_score": [80.0],
                "absolute_return_score": [70.0],
                "composite_score": [75.0],
            }
        ),
    )

    display = _dimension_score_display(view)

    assert ["ts_code", "fund_name", "excess_return_score", "absolute_return_score", "composite_score"] == display.columns.tolist()
    assert display.iloc[0]["fund_name"] == "Fund A"


def test_score_snapshot_choices_fall_back_to_base_history_when_artifact_is_partial(tmp_path):
    base_output = tmp_path / "stage1" / "outputs"
    artifact_output = tmp_path / "artifacts" / "stage1"
    base_output.mkdir(parents=True)
    artifact_output.mkdir(parents=True)
    pd.DataFrame({"ts_code": ["000001.OF"], "composite_score": [80.0]}).to_csv(
        base_output / "dimension_scores_20250131.csv",
        index=False,
        encoding="utf-8-sig",
    )
    result = DashboardRunResult(
        run_id="test",
        status="success",
        started_at=__import__("datetime").datetime.now(),
        artifacts={"stage1": artifact_output},
        project_root=tmp_path,
    )

    choices = _score_snapshot_choices(result)

    assert [choice["label"] for choice in choices] == ["2025-01-31"]


def test_portfolio_construction_includes_transactions_view():
    assert "transactions" in _construction_view_keys()


def test_data_health_table_marks_available_inputs():
    result = DashboardRunResult(
        run_id="test",
        status="success",
        started_at=__import__("datetime").datetime.now(),
        views={
            "fund_analysis": {
                "fund_list": ViewModel("fund_list", "基金列表", "table", pd.DataFrame({"ts_code": ["000001.OF"], "fund_name": ["Fund A"]})),
                "nav": ViewModel("nav", "净值", "table", pd.DataFrame({"ts_code": ["000001.OF"]})),
                "style_history": ViewModel("style_history", "风格", "table", pd.DataFrame({"ts_code": ["000001.OF"]})),
            },
            "stage1": {
                "dimension_scores": ViewModel("dimension_scores", "打分", "table", pd.DataFrame({"ts_code": ["000001.OF"]})),
            },
        },
    )

    health = build_data_health_table(result)

    assert health.loc[0, "fund_name"] == "Fund A"
    assert health.loc[0, "has_nav"] is True
    assert health.loc[0, "has_score"] is True
    assert health.loc[0, "has_style"] is True
    assert health.loc[0, "has_industry"] is False


def test_risk_and_attribution_keep_exposure_and_contribution_separate():
    assert "style_contribution" not in SINGLE_FUND_EXPOSURE_KEYS
    assert "industry_contribution" not in SINGLE_FUND_EXPOSURE_KEYS
    assert {"style_contribution", "industry_contribution"}.issubset(SINGLE_FUND_CONTRIBUTION_KEYS)


def test_cross_section_helpers_tolerate_missing_report_type():
    df = pd.DataFrame(
        {
            "date": ["2025-12-31", "2025-06-30"],
            "factor": ["BETA", "RSTR"],
            "value": [0.1, 0.2],
        }
    )

    choices = _cross_section_choices(df)
    selected_date = choices.iloc[0]["date"]
    selected_report = choices.iloc[0]["report_type"]
    filtered = _filter_cross_section(df, selected_date, selected_report)

    assert "report_type" in choices.columns
    assert selected_report == "未标注"
    assert not filtered.empty


def test_display_dataframe_returns_unique_columns_after_chinese_mapping():
    df = pd.DataFrame(
        {
            "ts_code": ["000001.OF"],
            "date": ["2025-12-31"],
            "report_type": ["annual"],
            "factor": ["BETA"],
            "factor_cn": ["市场贝塔"],
            "value": [0.1],
        }
    )

    displayed = display_dataframe(df)

    assert displayed.columns.is_unique


def test_display_dataframe_translates_stage4_string_labels():
    df = pd.DataFrame(
        {
            "alert_type": pd.Series(["max_weight_breach", "factor_deviation_breach"], dtype="string"),
            "severity": pd.Series(["red", "yellow"], dtype="string"),
            "scope": pd.Series(["fund", "portfolio"], dtype="string"),
            "record_type": pd.Series(["alert", "trigger"], dtype="string"),
            "trigger_type": pd.Series(["constraint_breach", "style_drift"], dtype="string"),
            "action": pd.Series(["emergency_rebuild", "record_only"], dtype="string"),
            "level": pd.Series(["critical", "low"], dtype="string"),
        }
    )

    displayed = display_dataframe(df)

    values = set(displayed.astype(str).stack().tolist())
    assert "max_weight_breach" not in values
    assert "factor_deviation_breach" not in values
    assert "red" not in values
    assert "alert" not in values
    assert {"单基权重超限", "因子偏离突破", "红灯", "告警", "触发", "应急重建", "严重", "低"}.issubset(values)


def test_display_dataframe_maps_mixed_entity_ids_to_fund_names(monkeypatch):
    monkeypatch.setattr(
        "dashboard.adapters.io.load_fund_name_map",
        lambda: {"000001.OF": "Fund A", "000001": "Fund A"},
    )
    df = pd.DataFrame({"entity_id": ["000001.OF", "portfolio"], "alert_type": ["max_weight_breach", "daily_weight_drift"]})

    displayed = display_dataframe(df)

    assert displayed["对象"].tolist() == ["Fund A", "组合"]


def test_replace_code_only_fund_column_uses_fund_name():
    df = pd.DataFrame({"ts_code": ["000001.OF", "000002.OF"], "weight": [0.6, 0.4]})

    displayed = replace_code_only_fund_columns(df, {"000001.OF": "Fund A", "000002.OF": "Fund B"})

    assert "fund_name" in displayed.columns
    assert "ts_code" not in displayed.columns
    assert displayed["fund_name"].tolist() == ["Fund A", "Fund B"]


def test_replace_code_only_fund_column_keeps_code_when_name_already_exists():
    df = pd.DataFrame({"ts_code": ["000001.OF"], "fund_name": ["Fund A"], "weight": [1.0]})

    displayed = replace_code_only_fund_columns(df, {"000001.OF": "Different Name"})

    assert displayed["ts_code"].tolist() == ["000001.OF"]
    assert displayed["fund_name"].tolist() == ["Fund A"]


def test_rename_fund_code_columns_uses_fund_names_for_wide_chart_data():
    df = pd.DataFrame({"date": ["2025-01-01"], "000001.OF": [0.6], "000002.OF": [0.4]})

    displayed = rename_fund_code_columns(df, {"000001.OF": "Fund A", "000002.OF": "Fund B"})

    assert ["date", "Fund A", "Fund B"] == displayed.columns.tolist()


def test_year_start_ticks_use_numeric_year_month_labels():
    ticks, labels = _year_start_ticks(pd.date_range("2021-03-01", "2023-08-31", freq="90D"))

    assert labels == ["2021-03", "2022-02", "2023-02"]
    assert [tick.year for tick in ticks] == [2021, 2022, 2023]


def test_daily_contribution_table_filters_selected_date_and_sorts_by_contribution():
    daily = pd.DataFrame(
        {
            "date": ["2025-01-02", "2025-01-03", "2025-01-03"],
            "ts_code": ["000001.OF", "000001.OF", "000002.OF"],
            "weight_begin": [0.2, 0.3, 0.4],
            "fund_return": [0.01, -0.02, 0.03],
            "gross_contribution": [0.002, -0.006, 0.012],
        }
    )

    table = _daily_contribution_table(
        daily,
        pd.Timestamp("2025-01-03"),
        {"000001.OF": "基金一", "000002.OF": "基金二"},
    )

    assert table["ts_code"].tolist() == ["000002.OF", "000001.OF"]
    assert table["fund_name"].tolist() == ["基金二", "基金一"]
    assert table["gross_contribution"].tolist() == [0.012, -0.006]
