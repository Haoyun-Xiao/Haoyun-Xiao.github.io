# FOF Portfolio Workbench

This directory is a local Streamlit visualization layer for the Stage 1-4 FOF
research pipeline. It is intentionally separate from the business calculation
code under `stage1/`, `stage2/`, `stage3/`, and `stage4/`.

## Design

- `app.py` is the Streamlit shell.
- `adapters/` converts existing outputs and public functions into dashboard
  `ViewModel` objects.
- `execution/` owns run orchestration. The current default backend is
  `FilePatchExecutionBackend`, which patches config files temporarily and then
  restores them.
- `pages/` renders portfolio and fund views only from adapter-provided data.
- `schema/` defines parameter and view contracts for future module additions.

## Current Scope

- Stage 1: rankings, dimension scores, score history, fund registry.
- Stage 2: portfolio weights, factor exposure, industry exposure, report.
- Stage 3: NAV, metrics, turnover, transaction log, weight history.
- Stage 4: alerts, rebalance triggers, high-frequency monitor logs.
- Fund center: fund list, style exposure, alpha exposure, score history.

## Run

```powershell
streamlit run dashboard/app.py
```

The dashboard supports two modes:

- Read existing results: loads current output artifacts only.
- Re-run full pipeline: runs Stage 1-4 through the dashboard execution backend.

## Limitations

- The current execution backend is intended for local, single-user research and
  demos.
- It is not a multi-user service and should not be deployed as a concurrent
  production platform without replacing the execution backend.
- New business modules should be added by writing a new adapter and registering
  it, not by wiring pages directly to Stage outputs.

