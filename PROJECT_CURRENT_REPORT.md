# FOF 组合配置项目现状报告

生成时间：2026-05-13  
项目路径：`D:\红筹\组合配置2.0`  
用途：给其他 AI 或开发者快速理解当前系统框架、工作流程、模块内容、可视化现状与后续改造方向。

## 1. 项目定位

本项目是一个本地化的 FOF 组合研究、组合优化、动态回测、收益归因和投后监控工作台。

系统目标不是只做一次组合优化，而是形成一个完整流程：

1. 从基金净值、基金持仓、股票因子、行业数据中构建基金画像。
2. 对基金做打分、排名和筛选。
3. 根据基金池、预期收益、协方差、风格/行业画像和约束条件生成组合。
4. 在历史区间中按调仓日动态回测组合表现。
5. 对组合收益进行基金层、风格层、行业层归因。
6. 对组合进行投后监控，输出告警和再平衡触发信号。
7. 通过 Streamlit Dashboard 展示参数、结果、图表、日志和运行产物。

目前项目已经具备从 Stage 1 到 Stage 4 的端到端运行能力，并已接入 Dashboard 可视化。

## 2. 顶层目录结构

核心目录如下：

```text
stage1/       基金画像、打分卡、基金排名
stage2/       组合构建、优化输入、组合优化、组合报告
stage3/       动态回测、回测指标、收益归因
stage4/       投后监控、告警、再平衡触发
dashboard/    Streamlit 可视化工作台、适配器、运行器、artifact 管理
shared/       公共常量或共享工具
tests/        单元测试和回归测试
Data/         原始或处理后的净值、指数、行业等数据
CNE5/         股票 CNE5 因子日截面文件
fund_portfolio/ 基金持仓穿透相关数据
```

运行产物主要位于：

```text
stage1/outputs/
stage2/outputs/
stage3/outputs/
stage4/outputs/
dashboard/run_artifacts/
```

`dashboard/run_artifacts/` 是后续新增的运行快照目录，用于隔离每次 Dashboard run 的结果，减少旧输出污染新结果。

## 3. 总体工作流程

Dashboard 运行时的主链路如下：

```text
用户在 Dashboard 配置参数
  ↓
DashboardOrchestrator.run_pipeline()
  ↓
FilePatchExecutionBackend 临时 patch stage1/stage2/stage4 config.yaml
  ↓
Stage 1:
  step2_dimension_scores.py
  step3_composite_ranking.py
  并按每个调仓日预计算历史截面打分
  ↓
Stage 2:
  step4_optimization_inputs.py
  step5_portfolio_optimization.py
  step6_output_report.py
  ↓
Stage 3:
  simulation_engine.run_full_simulation()
  backtest_engine.backtest_with_dynamic_weights()
  attribution_engine 生成归因结果
  ↓
Stage 4:
  risk_monitor / constraint_checker / event_detector / high_frequency_monitor
  rebalance_trigger
  ↓
ArtifactStore 捕获本次运行产物
  ↓
Dashboard adapters 读取 CSV / pickle / parquet 等结果
  ↓
Streamlit views 渲染图表和表格
```

当前 Dashboard 有两种运行模式：

1. 读取现有结果。
2. 重新运行全流程。

## 4. Stage 1：基金研究与打分

### 4.1 主要脚本

```text
stage1/scripts/step0_fund_mapping.py
stage1/scripts/step1_factor_portrait.py
stage1/scripts/step2_dimension_scores.py
stage1/scripts/step3_composite_ranking.py
stage1/scripts/alpha_signal_builder.py
stage1/scripts/alpha_signal_exposure.py
```

### 4.2 当前能力

Stage 1 负责基金基础数据、基金画像、打分卡和排名。

已实现能力包括：

- 基金注册表和基金池基础信息。
- 基金净值数据读取。
- 基金持仓穿透后的风格暴露画像。
- 基金持仓穿透后的行业暴露画像。
- Alpha 信号暴露。
- 多维度打分卡。
- 综合得分和基金排名。
- 按历史调仓日生成当时可用的截面得分和排名，用于避免未来函数。

### 4.3 当前打分卡

当前支持的打分卡包括：

| 打分卡 | 含义 |
|---|---|
| `excess_return` | 超额收益 |
| `absolute_return` | 绝对收益 |
| `win_rate` | 超额胜率 |
| `absolute_win_rate` | 绝对胜率 |
| `ulcer_index` | 回撤痛苦指数 |
| `downside_capture` | 下行捕获 |

Dashboard 中可以自选启用哪些打分卡，并配置权重。综合分会按启用权重归一化后计算。

### 4.4 主要输出

```text
stage1/outputs/final_rankings.csv
stage1/outputs/dimension_scores.csv
stage1/outputs/final_rankings_YYYYMMDD.csv
stage1/outputs/dimension_scores_YYYYMMDD.csv
stage1/outputs/factor_portraits.pkl
stage1/outputs/industry_portraits.pkl
stage1/outputs/fund_alpha_exposure_latest.csv
stage1/outputs/fund_alpha_exposure_longterm.csv
```

## 5. Stage 2：组合构建与优化

### 5.1 主要脚本

```text
stage2/scripts/auto_fund_selector.py
stage2/scripts/step4_optimization_inputs.py
stage2/scripts/step5_portfolio_optimization.py
stage2/scripts/step6_output_report.py
```

### 5.2 当前能力

Stage 2 负责从基金池生成优化输入，并求解目标组合。

已实现能力包括：

- 手动基金池选择。
- 自动选基：
  - `by_tag`
  - `global_top`
- 构建预期收益向量。
- 构建协方差矩阵。
- 构建基金风格暴露矩阵。
- 构建基金行业暴露矩阵。
- 构建基准暴露数据。
- 根据配置生成组合权重。
- 输出组合报告、风格暴露、行业暴露。

### 5.3 优化目标和约束

当前优化既包含收益/风险目标，也包含硬约束和软惩罚。

可配置项包括：

| 配置 | 当前状态 |
|---|---|
| 风险厌恶系数 | 可配置 |
| 交易成本 | 可配置，同时写入 Stage 2 和 Stage 3 |
| 单基金权重上限 | 可选硬约束 |
| 单基金权重下限 | 可选硬约束 |
| 年化波动率上限 | 可选硬约束 |
| 绝对风格暴露上限 | 可选硬约束 |
| 行业集中度上限 | 可选硬约束 |
| 单次换手率上限 | 可选硬约束 |
| 风格暴露软惩罚 | 可选 |
| 行业 HHI 软惩罚 | 可选 |
| 单行业过高软惩罚 | 可选 |

注意：满仓和禁止做空作为基础约束始终启用。

### 5.4 当前组合暴露展示逻辑

目前 Stage 2 的风格暴露和行业暴露已调整为绝对收益视角：

- 图中只展示组合自身暴露。
- 不再展示基准柱和偏离柱。
- 每个图下方附带暴露明细表。
- 底层 CSV 仍保留 `portfolio / benchmark / deviation`，但 Dashboard 展示只使用 `portfolio`。

### 5.5 主要输出

```text
stage2/outputs/optimization_inputs.pkl
stage2/outputs/portfolio_weights.csv
stage2/outputs/portfolio_report.csv
stage2/outputs/factor_exposure_comparison.csv
stage2/outputs/industry_exposure_comparison.csv
```

## 6. Stage 3：动态回测与收益归因

### 6.1 主要文件

```text
stage3/backtest_engine.py
stage3/simulation_engine.py
stage3/attribution_engine.py
stage3/metrics.py
stage3/cost_models.py
stage3/interfaces.py
```

### 6.2 当前回测机制

Stage 3 当前按季度调仓日生成权重序列。默认调仓日由：

```python
generate_rebalance_dates(start_date, end_date, freq="QE-JAN")
```

生成。

含义大致是每年的：

```text
1/31, 4/30, 7/31, 10/31
```

若当天不是交易日，则取之后第一个交易日。因此会出现月初调仓日期，例如 `2021-02-01`、`2021-08-02`。

回测过程：

1. 对每个调仓日调用 Stage 1 历史截面打分。
2. 对每个调仓日调用 Stage 2 生成当期优化输入。
3. 对每个调仓日调用组合优化。
4. 使用基金净值日收益，在调仓区间内做动态权重漂移。
5. 调仓时计算换手率和交易成本。
6. 输出组合 NAV、指标、权重轨迹、交易日志和归因数据。

### 6.3 当前回测指标

`stage3/metrics.py` 会生成常见组合指标，例如：

- 累计收益
- 年化收益
- 年化波动
- 最大回撤
- Sharpe
- Calmar
- 样本天数
- 样本年数

Dashboard 中以指标卡形式展示。

### 6.4 当前归因模块

归因模块已经从 Stage 3 输出层接入 Dashboard，并作为单独的“归因分析”页展示。

当前已实现：

| 归因表 | 含义 |
|---|---|
| 日度基金贡献 | 每日每只基金对组合毛收益的贡献 |
| 调仓周期基金贡献 | 每个调仓周期内基金贡献汇总 |
| 基金分类贡献 | 按基金分类汇总贡献 |
| 权重与收益拆分 | 平均权重、基金区间收益、贡献 |
| 调仓复盘 | 新增、保留、加仓、减仓、清仓等动作及后续贡献 |
| 风格归因 | 调仓期组合风格暴露乘以后续因子收益 |
| 行业归因 | 调仓期组合行业暴露乘以后续行业收益 |
| 归因一致性校验 | 检查日度、周期、风格、行业归因口径是否对齐 |

当前归因强调绝对收益解释，不做 Brinson 相对基准归因。

### 6.5 主要输出

```text
stage3/outputs/nav.csv
stage3/outputs/metrics.csv
stage3/outputs/weights_history.csv
stage3/outputs/turnover.csv
stage3/outputs/transaction_log.csv
stage3/outputs/optimization_failures.csv
stage3/outputs/attribution_daily_fund.csv
stage3/outputs/attribution_period_fund.csv
stage3/outputs/attribution_category.csv
stage3/outputs/attribution_weight_return.csv
stage3/outputs/attribution_rebalance.csv
stage3/outputs/attribution_style.csv
stage3/outputs/attribution_industry.csv
stage3/outputs/attribution_checks.csv
```

## 7. Stage 4：投后监控和再平衡触发

### 7.1 主要文件

```text
stage4/risk_monitor.py
stage4/constraint_checker.py
stage4/event_detector.py
stage4/high_frequency_monitor.py
stage4/rolling_regression.py
stage4/industry_regression.py
stage4/rebalance_trigger.py
stage4/interfaces.py
```

### 7.2 当前能力

已实现监控包括：

| 监控 | 当前用途 |
|---|---|
| 风险监控 | 权重漂移、行业偏离等 |
| 约束检查 | 单基金权重、换手漂移、因子偏离、行业偏离 |
| 事件检测 | 净值断档、数据缺失等 |
| 高频监控 | 日频权重漂移、周频滚动风格/行业回归 |
| 再平衡触发 | 根据红灯/黄灯/定期调仓生成触发信号 |

### 7.3 当前重要限制

Stage 4 模块名称里有“日频/周频”，但当前实际接入方式并不是真正每日运行。

原因是：

- Stage 3 当前只在调仓日构造 `PortfolioState`。
- Stage 4 只在这些调仓日上被调用。
- 因此告警日志、高频监控日志、再平衡触发信号的日期主要集中在季度末或季度末后的首个交易日。

当前实际状态：

| 表 | 设计倾向 | 当前实际执行频率 |
|---|---|---|
| 告警日志 | 混合监控 | 调仓日 |
| 再平衡触发信号 | 事件驱动 + 定期调仓 | 调仓日 |
| 高频监控日志 | 日频/周频 | 实际仍主要是调仓日 |

后续若要实现真正日频/周频，需要让 Stage 4 遍历每日 NAV 或每日归因数据，基于每日漂移权重构造 `PortfolioState`。

### 7.4 主要输出

```text
stage4/outputs/alerts_log.csv
stage4/outputs/trigger_log.csv
stage4/outputs/high_frequency_monitor_log.csv
```

## 8. Dashboard 架构

### 8.1 Dashboard 当前入口

入口文件：

```text
dashboard/app.py
```

当前顶层导航：

```text
组合中心 | 基金中心 | 系统与日志
```

组合中心内部还有：

```text
组合概览 | Stage 1 研究 | Stage 2 构建 | Stage 3 回测 | 归因分析 | Stage 4 监控
```

### 8.2 Dashboard 适配器

Dashboard 不直接读业务脚本内部变量，而是通过 adapter 把文件输出转成 ViewModel。

当前 adapter：

```text
dashboard/adapters/stage1.py
dashboard/adapters/stage2.py
dashboard/adapters/stage3.py
dashboard/adapters/attribution.py
dashboard/adapters/stage4.py
dashboard/adapters/fund_analysis.py
```

当前已注册模块：

```text
stage1
stage2
stage3
attribution
stage4
fund_analysis
```

### 8.3 运行产物管理

`dashboard/execution/artifacts.py` 提供 ArtifactStore：

- 成功运行保留最近 10 个。
- 失败运行保留最近 3 个。
- 最新成功运行写入 `dashboard/run_artifacts/latest.json`。
- Dashboard 默认读取 latest run。
- 系统页支持清理旧运行和失败运行。

该机制是为了解决旧 output 或缓存污染新结果的问题。

## 9. 当前侧边栏可配置参数

当前侧边栏承担了“组合回测输入”的角色。

可配置内容包括：

| 区域 | 参数 |
|---|---|
| 基金池与基准 | 手动基金池、自动选基开关、自动选基模式、每标签数量、最低分、基金数上限、基准 |
| 打分卡配置 | 打分卡选择、每张打分卡权重 |
| 优化与约束 | 风险厌恶、交易成本、硬约束配置、软惩罚配置 |
| 回测与监控 | 起始日期、结束日期、是否启用 Stage 4、净值断更容忍天数、日频权重漂移阈值 |

当前建议：后续大改时应把这些输入从左侧栏抽出来，单独做“组合回测”模块。

## 10. 当前已完成可视化内容清单

以下是当前已经在 Dashboard 页面中实现的可视化或表格。

### 10.1 组合中心：组合概览

已完成：

- 回测指标卡。
- 当前目标权重柱状图。
- 最新调仓时点提示。
- 组合业绩与回撤图。
- 单年度收益表。
- 参数快照 JSON。

### 10.2 组合中心：Stage 1 研究

已完成：

- 基金综合排名表。
- 历史截面综合得分折线图，可选择基金展示。

已由 adapter 产出但当前页面没有充分展示：

- 维度打分卡 `dimension_scores`。
- 基金注册表 `registry`，当前 latest run 中为空。

### 10.3 组合中心：Stage 2 构建

已完成：

- 目标权重柱状图。
- 组合报告表。
- 风格暴露图，仅展示组合绝对暴露。
- 风格暴露明细表。
- 行业暴露图，仅展示组合绝对暴露。
- 行业暴露明细表。

底层仍保留基准和偏离字段，但可视化已按绝对收益视角调整。

### 10.4 组合中心：Stage 3 回测

已完成：

- 优化失败记录表。
- 组合业绩与回撤图。
- 回测指标卡。
- 换手与成本表。
- 权重轨迹折线图。
- 权重轨迹表。
- 每期入选基金表。

已由 adapter 产出但当前页面没有展示：

- 交易日志 `transactions`。

### 10.5 组合中心：归因分析

已完成：

- 日度基金贡献表，可选择交易日。
- 调仓周期基金贡献表。
- 基金分类贡献表。
- 权重与收益拆分表。
- 调仓复盘表。
- 风格归因表。
- 行业归因表。
- 归因一致性校验表。

### 10.6 组合中心：Stage 4 监控

已完成：

- 告警日志表。
- 再平衡触发信号表。
- 高频监控日志表。
- 英文标签已统一翻译为中文，例如红灯、黄灯、组合、基金、约束突破、应急重建等。

### 10.7 基金中心

当前基金中心先选择单只基金，然后展示该基金相关内容。

已完成：

- 单基金概览表。
- 单基金业绩与回撤图。
- 单基金风格暴露历史图。
- 单基金风格暴露截面图。
- 单基金风格暴露截面明细表。
- 单基金风格收益贡献图。
- 单基金风格收益贡献明细表。
- 单基金行业暴露截面图。
- 单基金行业暴露明细表。
- 单基金行业收益贡献图。
- 单基金行业收益贡献明细表。
- Alpha 信号暴露表。
- 历史维度得分图。
- 历史维度得分明细表。

### 10.8 系统与日志

已完成：

- 模块注册表。
- 当前运行信息。
- 当前 artifact 路径。
- 清理旧运行结果按钮。
- 清理失败运行按钮。
- 运行日志展开查看。

## 11. 当前 ViewModel 全量清单

根据当前代码，Dashboard 已注册并可加载的 ViewModel 如下。

### 11.1 stage1

```text
rankings          基金综合排名
dimension_scores  维度打分卡
score_history     历史截面综合得分
registry          基金注册表
```

### 11.2 stage2

```text
weights             目标权重
factor_exposure     因子暴露对比
industry_exposure   行业暴露对比
report              组合报告
```

### 11.3 stage3

```text
nav                    组合业绩与回撤
metrics                回测指标
weights_history        权重轨迹
turnover               换手与成本
transactions           交易日志
optimization_failures  优化失败记录
```

### 11.4 attribution

```text
daily_fund     日度基金贡献
period_fund    调仓周期基金贡献
category       基金分类贡献
weight_return  权重与收益拆分
rebalance      调仓复盘
style          风格归因
industry       行业归因
checks         归因一致性校验
```

### 11.5 stage4

```text
alerts          告警日志
triggers        再平衡触发信号
high_frequency  高频监控日志
```

### 11.6 fund_analysis

```text
fund_list              基金列表
style_exposure         风格暴露截面
style_history          风格暴露历史
style_contribution     风格收益贡献
industry_exposure      行业暴露历史
industry_contribution  行业收益贡献
alpha_exposure         Alpha 信号暴露
score_history          历史维度得分
nav                    基金业绩与回撤
```

## 12. 当前已可实现的业务功能

从使用者角度，当前系统已经可以完成以下任务：

1. 手动选择基金池并运行组合回测。
2. 根据打分卡自动筛选基金池。
3. 自定义打分卡启用项和权重。
4. 自定义风险厌恶系数。
5. 自定义硬约束，包括单基权重、最小权重、波动率、绝对风格暴露、行业集中度、换手率等。
6. 自定义软惩罚，包括风格暴露、行业集中度、单行业过高等。
7. 按历史调仓日重新计算当时的基金得分，减少未来函数。
8. 生成目标组合权重。
9. 回测组合 NAV、回撤和绩效指标。
10. 展示每期权重轨迹和入选基金。
11. 展示组合绝对风格暴露和行业暴露。
12. 展示单基金业绩、风格暴露、行业暴露、Alpha 信号和历史得分。
13. 做基金层日度收益贡献归因。
14. 做调仓周期归因。
15. 做风格归因和行业归因。
16. 做归因一致性校验。
17. 做 Stage 4 告警和再平衡触发信号输出。
18. 读取最新运行快照，避免直接混用旧 output。
19. 清理旧运行和失败运行。

## 13. 当前建议的可视化重构方案

当前页面仍保留大量 Stage 1-4 命名，这更像代码运行顺序，不像投资分析模块。

建议后续重构为：

```text
组合回测 | 组合总览 | 基金研究 | 组合构建 | 风险暴露 | 归因监控 | 系统日志
```

### 13.1 组合回测

放所有输入参数和运行控制：

- 手动基金池。
- 自动选基。
- 基准。
- 打分卡选择和权重。
- 风险厌恶。
- 交易成本。
- 硬约束。
- 软惩罚。
- 回测起止日期。
- Stage 4 监控开关和阈值。
- 运行/刷新按钮。
- 当前参数快照。
- 最近一次运行状态。

### 13.2 组合总览

放第一眼看组合的内容：

- 组合业绩与回撤。
- 回测指标。
- 当前目标权重。
- 单年度收益。
- 最新调仓时点。
- run_id / status。

### 13.3 基金研究

放选基金和看基金质量的内容：

- 基金综合排名。
- 维度打分卡。
- 历史截面综合得分。
- 基金列表。
- 单基金概览。
- 单基金业绩与回撤。
- Alpha 信号暴露。
- 单基金历史维度得分。

### 13.4 组合构建

放组合如何配出来和调仓过程：

- 目标权重。
- 组合报告。
- 权重轨迹图。
- 权重轨迹表。
- 每期入选基金。
- 换手与成本。
- 交易日志。
- 优化失败记录。

### 13.5 风险暴露

放组合和基金的风格/行业画像：

- 组合风格暴露图和表。
- 组合行业暴露图和表。
- 单基金风格暴露历史。
- 单基金风格暴露截面。
- 单基金风格收益贡献。
- 单基金行业暴露截面。
- 单基金行业收益贡献。

### 13.6 归因监控

放收益来源和投后信号：

- 日度基金贡献。
- 调仓周期基金贡献。
- 基金分类贡献。
- 权重与收益拆分。
- 调仓复盘。
- 风格归因。
- 行业归因。
- 归因一致性校验。
- 告警日志。
- 再平衡触发信号。
- 高频监控日志。

### 13.7 系统日志

放非投资分析内容：

- 模块注册表。
- 当前运行信息。
- artifact 路径。
- 运行日志。
- 清理旧运行结果。
- 清理失败运行。
- 完整参数快照。

## 14. 设计注意事项和当前已知问题

### 14.1 Stage 4 频率问题

Stage 4 模块名称上有日频和周频，但当前实际执行只发生在调仓日。若后续要让监控真正日频/周频，需要让 Stage 4 使用每日漂移权重和每日组合状态。

### 14.2 Dashboard 侧边栏过重

当前侧边栏承载了核心实验输入。后续建议拆成单独的“组合回测”模块。

### 14.3 部分 ViewModel 已产出但未展示

当前至少包括：

- `stage1.dimension_scores`
- `stage3.transactions`

后续重构时应纳入页面。

### 14.4 数据健康模块缺失

项目后续很需要一个“数据健康与可用性”模块，统一展示：

- 每只基金是否有净值。
- 是否有持仓。
- 是否有因子画像。
- 是否有行业画像。
- 最近可用报告期。
- 协方差是否可用。
- 为什么某只基金不能进入优化。

### 14.5 风险画像仍可增强

当前已经有风格和行业暴露，但还可以加入：

- 单基金风险贡献。
- 边际风险贡献。
- 相关性矩阵。
- 集中度指标。
- 行业 HHI。
- 风格集中度。

## 15. 近期代码质量状态

最近一次完整测试命令：

```text
python -m pytest -q
```

最近通过结果：

```text
44 passed
```

主要 warning 来自 pandas 未来版本兼容提示，不是当前失败。

## 16. 当前备份

当前代码快照已备份到：

```text
D:\红筹\组合配置2.0_backups\code_snapshot_20260513_195022.zip
```

清单文件：

```text
D:\红筹\组合配置2.0_backups\code_snapshot_20260513_195022_manifest.txt
```

该备份包含源码、配置、测试和主要项目文档，不包含大型数据、outputs、run_artifacts、缓存和日志。

## 17. 给其他 AI 的建议阅读顺序

如果其他 AI 要基于本项目提出设计方案，建议先读：

1. 本报告。
2. `dashboard/app.py`
3. `dashboard/views/portfolio_center.py`
4. `dashboard/views/fund_center.py`
5. `dashboard/views/attribution_center.py`
6. `dashboard/schema/parameters.py`
7. `dashboard/adapters/*.py`
8. `stage3/simulation_engine.py`
9. `stage2/scripts/step5_portfolio_optimization.py`
10. `stage3/attribution_engine.py`

设计时应注意：

- 不要按 Stage 1-4 继续组织页面，Stage 是运行顺序，不是分析模块。
- 不要把单基金所有内容都塞进基金模块，风格/行业相关内容应进入风险暴露模块。
- 不要把所有参数继续堆在侧边栏，建议建立独立组合回测模块。
- 不要轻易改数据库或数据源路径，当前系统主要是文件驱动。
- 优先保持代码轻量，避免引入复杂类层级和过多配置文件。

