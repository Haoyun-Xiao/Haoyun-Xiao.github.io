# Stage 3 / Stage 4 详细设计与实现说明

## 1. 文档目的

这份文档用于说明当前 `stage3/` 与 `stage4/` 的框架设计、模块职责、代码实现逻辑、关键接口与当前实现边界，方便外部 AI 或工程师做结构性 review。

本说明覆盖：

- 为什么要把原 `stage2` 中的回测与投后逻辑拆出来
- Stage 3 与 Stage 4 的职责边界
- 当前代码实现了什么、如何实现
- 哪些部分是最小可用版本，哪些仍有后续优化空间

---

## 2. 总体目标

原项目在 `stage2` 中已经实现了：

- `step4_optimization_inputs.py`：按 `as_of_date` 生成优化输入
- `step5_portfolio_optimization.py`：按 `as_of_date` 求解目标组合
- `run_rolling_backtest.py`：滚动再平衡回测雏形
- `backtest_portfolio.py`：静态权重回测雏形

问题是这些能力原本混在 `stage2` 里，导致：

- 优化器、回测器、投后监控逻辑耦合
- 无法把回测独立成平台层能力
- 投后管理规则没有统一接口和结构化状态对象

因此本次改造的目标是：

- **Stage 3**：承接“策略执行仿真与回测”
- **Stage 4**：承接“投后监控、事件检测、再平衡触发规则”
- `stage2` 继续只负责“给某个时点生成目标权重”

---

## 3. 分层设计

### 3.1 Stage 1

职责：研究截面快照生产层。

输出：基金画像、打分、排序、穿透暴露等。

### 3.2 Stage 2

职责：给定 `as_of_date`，生成目标组合。

输入：Stage 1 输出 + 基准 + 协方差矩阵 + 约束配置。

输出：目标权重、组合报告、因子/行业暴露对比。

### 3.3 Stage 3

职责：把 Stage 2 的“目标权重”变成“真实历史运行轨迹”。

负责：

- 生成定期调仓日
- 调用 Step 4 / Step 5 获取每期目标权重
- 用基金净值序列模拟组合自然漂移
- 计算换手、成本、NAV、交易记录
- 构建 `PortfolioState` 供 Stage 4 使用

### 3.4 Stage 4

职责：只负责“判断”，不负责“执行交易”。

负责：

- 风险监控
- 约束复核
- 数据类事件检测
- 再平衡触发信号生成
- 滚动回归版风格漂移检测

---

## 4. 当前目录与文件职责

### 4.1 `stage3/`

- `config.yaml`
  - Stage 3 参数配置：仿真模式、成本参数、执行假设

- `interfaces.py`
  - 定义 Stage 3 的核心结构化接口：
    - `BacktestInput`
    - `BacktestOutput`
    - `SimulationConfig`
    - `PortfolioState`

- `metrics.py`
  - 统一绩效指标计算：
    - 累计收益
    - 年化收益
    - 年化波动
    - 最大回撤
    - Sharpe
    - Calmar

- `cost_models.py`
  - 成本模型，当前实现固定费率模型 `fixed_cost`

- `backtest_engine.py`
  - 纯回测内核，输入是：
    - 权重路径
    - 资产收益率路径
  - 输出是：
    - NAV
    - 权重历史
    - 换手序列
    - 交易记录
    - 绩效指标

- `simulation_engine.py`
  - 完整 Stage 3 编排器：
    - 生成调仓日
    - 调 Step 4 / Step 5
    - 构建组合收益路径
    - 聚合真实因子/行业暴露
    - 构造 `PortfolioState`
    - 调用 Stage 4 规则
    - 落盘 Stage 3 / Stage 4 输出

### 4.2 `stage4/`

- `config.yaml`
  - Stage 4 参数配置：偏离阈值、断更窗口、触发规则

- `interfaces.py`
  - 定义规则层结构：
    - `Alert`
    - `MonitorSnapshot`
    - `ConstraintBreach`
    - `RebalanceSignal`

- `risk_monitor.py`
  - 监控组合的：
    - 权重漂移
    - 行业偏离

- `constraint_checker.py`
  - 基于漂移后实际权重复核：
    - 单基权重上限
    - 相对目标权重的换手漂移
    - 因子偏离
    - 行业偏离

- `event_detector.py`
  - 当前仅处理客观数据事件：
    - 无净值数据
    - 净值缺失
  - **不处理基金经理变更**，按你的要求留给人工判断

- `rebalance_trigger.py`
  - 统一把定期调仓与告警结果转成 `RebalanceSignal`

- `rolling_regression.py`
  - 滚动净值回归版风格漂移检测器
  - 基于组合收益与因子收益做最小二乘回归

---

## 5. 核心接口设计

### 5.1 `PortfolioState`

这是 Stage 3 传给 Stage 4 的主接口，是本次改造最关键的结构。

字段包括：

- `date`
- `weights`：当前漂移后实际权重
- `nav`
- `fund_navs`
- `last_rebalance_date`
- `target_weights`
- `anchor_weights`
- `portfolio_value`
- `cash`
- `factor_exposure`
- `benchmark_factor_exposure`
- `industry_exposure`
- `benchmark_industry_exposure`

设计原则：

- Stage 4 不再自己拼数据
- Stage 4 不依赖松散 DataFrame
- 所有规则都以“当前真实持有状态”为基础判断

### 5.2 `Alert`

用于表示监控、复核或事件检测中产生的告警。

关键字段：

- `alert_type`
- `date`
- `entity_id`
- `severity`
- `metric_value`
- `threshold`
- `message`
- `scope`

落盘时又补了标准化字段：

- `record_type=alert`
- `category`
- `level`

### 5.3 `RebalanceSignal`

用于表示“该不该采取组合动作”。

关键字段：

- `trigger_type`
- `trigger_date`
- `severity`
- `action`
- `excluded_funds`
- `reason`

当前 `action` 支持：

- `record_only`
- `full_optimize`
- `emergency_rebuild`

---

## 6. Stage 3 实现逻辑

### 6.1 调仓日生成

`generate_rebalance_dates()`：

- 读取 `stage2/config.yaml` 中的基准指数路径
- 用基准指数日历作为统一交易日历
- 生成季度锚点（`Q-JAN`）
- 取季度锚点之后的第一个交易日作为调仓日

这个设计保证：

- 仿真只在交易日推进
- 不会在非交易日伪造状态推进

### 6.2 目标权重生成

在每个调仓日：

1. 调 `step4_main(as_of_date=date, save_output=False)`
2. 调 `step5_main(..., input_data=step4_result)`
3. 得到该时点的目标权重字典

这一段完整复用既有 Stage 2 主链，没有重写优化器。

### 6.3 回测内核

`backtest_engine.backtest_with_dynamic_weights()` 负责：

- 根据调仓日权重路径和每日收益率路径，逐段推进组合价值
- 在调仓日之前让权重自然漂移
- 在调仓日计算换手和交易成本
- 更新净值与持仓记录

它是一个“纯仿真内核”，不关心业务规则。

### 6.4 暴露聚合

在 `simulation_engine.py` 中，调仓日对应的 `step4_result` 中已经有：

- 基金层 `factor_exposure`
- 基金层 `industry_exposure`
- 基准 `benchmark.factor_exposure`
- 基准 `benchmark.industry_exposure`

仿真器做的事情是：

- 将基金层暴露矩阵按组合权重加权求和
- 得到组合层真实因子暴露与行业暴露
- 将它们放入 `PortfolioState`

这让 Stage 4 可以直接做真实暴露监控，而不是停留在占位逻辑。

### 6.5 输出落盘

当前 `run_full_simulation()` 会自动写出：

#### Stage 3

- `stage3/outputs/nav.csv`
- `stage3/outputs/weights_history.csv`
- `stage3/outputs/turnover.csv`
- `stage3/outputs/transaction_log.csv`
- `stage3/outputs/alerts_log.csv`
- `stage3/outputs/trigger_log.csv`
- `stage3/outputs/metrics.csv`

#### Stage 4

- `stage4/outputs/alerts_log.csv`
- `stage4/outputs/trigger_log.csv`

#### 兼容旧目录

通过 `stage2/scripts/run_rolling_backtest.py` 包装器继续输出：

- `stage2/outputs/backtest_nav.csv`
- `stage2/outputs/backtest_weights_history.csv`
- `stage2/outputs/rolling_rebalance_weights.csv`

---

## 7. Stage 4 实现逻辑

### 7.1 `risk_monitor.py`

当前实现两类监控：

1. **权重漂移监控**
   - 计算 `weights` 相对 `anchor_weights` 的偏离总量
   - 超阈值后发出 `style_drift`

2. **行业偏离监控**
   - 计算组合行业暴露相对基准行业暴露的偏离总量
   - 超阈值后发出 `industry_deviation`

当前这里的“风格漂移”第一版仍主要是权重漂移近似，不是最终版纯因子风格监控。

### 7.2 `constraint_checker.py`

这是投后约束复核器，关键原则是：

- 检查对象是**漂移后实际权重**，不是目标权重

当前实现：

- `max_weight_breach`
- `turnover_drift_breach`
- `factor_deviation_breach`
- `industry_deviation_breach`

### 7.3 `event_detector.py`

按你的要求，本模块**不处理基金经理变更**。

当前只处理：

- `data_break`：当前状态没有净值数据
- `nav_missing`：当前截面存在净值缺失值

### 7.4 `rolling_regression.py`

这是对“权重漂移监控”的一个增强版补充：

- 输入组合收益序列与因子收益序列
- 做滚动最小二乘回归
- 得到组合的动态风格暴露估计
- 与锚点做差，若偏离过大则发出 `rolling_style_drift`

当前版本特点：

- 仅在因子收益数据存在时启用
- 使用 OLS 最小二乘
- 没有做稳健回归、行业哑变量回归或状态平滑

### 7.5 `rebalance_trigger.py`

触发规则当前是分层的：

1. 如果是定期调仓日，返回 `scheduled / full_optimize`
2. 如果存在 `red` 告警，返回 `constraint_breach / emergency_rebuild`
3. 如果存在 `yellow` 告警，返回 `style_drift / record_only`

这是一版清晰但偏保守的规则，后续可以再加：

- 告警持续期升级
- 不同告警类型映射不同动作
- 人工确认闸门

---

## 8. 当前实现的优点

### 8.1 分层清晰

- `stage2` 不再承担“回测平台”职责
- `stage3` 专注仿真
- `stage4` 专注规则

### 8.2 复用了原有核心资产

- 优化器没有重写
- 优化输入构造器没有重写
- 原项目的数据口径和前视偏差控制逻辑可以延续

### 8.3 有统一状态对象

`PortfolioState` 解决了之前“投后模块拿不到当前真实状态”的根本问题。

### 8.4 有兼容迁移层

旧 `stage2` 入口没有直接删掉，而是保留包装层，利于平滑迁移。

---

## 9. 当前实现的限制与可改进点

### 9.0 当前 Stage 4 运行粒度说明

当前 Stage 4 虽然已经接入 Stage 3 仿真闭环，但**仍主要在调仓日快照上运行**，不是严格意义上的日频连续投后监控系统。

这意味着：

- 权重漂移、约束复核、行业偏离当前是按调仓日状态检查
- 滚动回归漂移使用的是截至该调仓日的历史收益窗口估计
- 季中事件的连续触发链条尚未完全实现为“每日状态推进 + 每日规则评估”

因此当前版本更准确的定位是：

- **已形成投后规则层最小闭环**
- **尚未形成完整日频连续监控平台**

当前已经补充了两层高频监控：

- **日频轻监控**：基于权重漂移的快速检查
- **周频正式监控**：基于滚动回归的风格暴露漂移检查
- **周频行业监控**：基于申万一级行业收益回归的行业近似暴露漂移检查

但需要明确：

- 当前高频风格监控的数据基础是充足的（基金净值 + CNE5 因子收益）
- 虽然已经补充了日频/周频监控模块，但当前 Stage 4 的主触发点仍然主要依托 Stage 3 的调仓日状态构造，而不是独立的每日状态推进服务，因此从系统形态上仍不等同于独立运行的实盘级连续监控平台

### 9.1 Stage 4 还不是完整实盘投后平台

当前是规则层最小闭环，不包含：

- 报告生成
- 通知系统
- 人工审批流
- dashboard / UI

### 9.2 滚动回归监控仍是 v1

后续可改进：

- 用更合适的锚点，而不是直接复用 `anchor_weights`
- 用真实目标因子暴露作对照，而不是权重空间近似
- 使用 Ridge / 稳健回归提升稳定性
- 改为日频或周频连续暴露估计输出

### 9.3 投后约束复核仍是组合级为主

目前基金级主要只有单基超限；未来可继续加：

- 基金级风格漂移
- 基金级净值异常
- 基金级回撤/波动异常

### 9.4 触发规则较简单

当前 `rebalance_trigger.py` 的动作映射较粗：

- 黄灯基本只记日志
- 红灯基本触发应急重建

未来可改成策略化触发矩阵。

### 9.5 Stage 3 对 Stage 4 仍是实现级装配

虽然 Stage 3 与 Stage 4 已通过 `PortfolioState` 完成主要数据解耦，但当前 `simulation_engine.py` 仍直接装配具体规则实现：

- `RiskMonitor`
- `ConstraintChecker`
- `EventDetector`
- `RebalanceTrigger`
- `RollingRegressionMonitor`

这意味着当前仍属于 **实现级组合**，而不是完全抽象接口驱动的插件式规则框架。

这在 v1 最小闭环阶段是可接受的，但后续若要支持多套投后策略、规则热插拔或不同组合类型共用同一 Stage 3 内核，建议继续演进为统一规则接口列表驱动。

---

## 10. 测试与验证情况

已完成的测试包括：

- `pytest` 单元测试通过
- 基础回测引擎测试通过
- 约束复核测试通过
- 风控监控测试通过
- 事件检测测试通过
- 触发器测试通过
- 年度真实全流程仿真测试通过

真实全流程测试还验证了：

- `stage3/outputs` 落盘成功
- `stage4/outputs` 落盘成功
- 旧 `stage2/outputs` 兼容文件仍能写出

---

## 11. 建议 review 重点

如果让别的 AI 或工程师 review，建议重点看这些问题：

1. `PortfolioState` 的字段设计是否足够，是否还缺少“未来实盘需要的状态”
2. `simulation_engine.py` 是否应该把“调仓日仿真”和“持有期监控”进一步拆开
3. `rolling_regression.py` 的锚点比较逻辑是否足够合理
4. `risk_monitor.py` 与 `constraint_checker.py` 的职责边界是否还需要再收敛
5. `rebalance_trigger.py` 的动作映射是否过于简化
6. `stage3` 落盘位置与 `stage2` 兼容输出是否满足后续迁移节奏

---

## 12. 当前结论

当前 `stage3/` 与 `stage4/` 已经形成一个可运行、可测试、可扩展的最小闭环：

- Stage 3 已从 Stage 2 中独立出来
- Stage 4 已成为独立规则层
- 两者之间通过 `PortfolioState` 解耦
- 有真实暴露监控、有投后复核、有数据事件检测、有统一触发信号输出

它还不是最终形态，但已经足够作为下一轮深度 review 与继续迭代的基础版本。

## 当前限制（重要）

- 当前 `Stage 3` 仍以回测输出轨迹为主来驱动 `Stage 4` 规则校验。
- 因此，虽然模块里存在“日频/周频监控”接口，但现阶段更准确的表述是：基于仿真轨迹的高频规则评估，还不是一个独立常驻、逐交易日运行的监控服务。
- `nav_stale` / `data_break` 当前只产生日志和信号，不接入自动调仓，这是按你的要求保留给人工判断。
