const FACTOR_LABELS = {
  BETA: "市场贝塔",
  RSTR: "残差动量",
  LNCAP: "大盘",
  EARNYILD: "盈利收益",
  GROWTH: "成长",
  LEVERAGE: "杠杆",
  LIQUIDITY: "流动性",
  RESVOL: "残差波动",
  BTOP: "价值",
  NLSIZE: "非线性市值",
};

const SCORECARD_LABELS = {
  excess_return: "超额收益",
  absolute_return: "绝对收益",
  win_rate: "超额胜率",
  absolute_win_rate: "绝对胜率",
  ulcer_index: "回撤痛苦指数",
  downside_capture: "下行捕获",
  annual_contribution_hhi: "年度贡献均衡度",
  drawdown_recovery_efficiency: "回撤修复效率",
  style_drift: "风格稳定性",
};

const CONSTRAINT_LABELS = {
  max_weight: "单基金权重上限",
  min_weight: "单基金权重下限",
  max_volatility: "年化波动率上限",
  absolute_factor_exposure: "绝对风格暴露上限",
  industry_concentration: "行业集中度上限",
  turnover: "单次换手率上限",
};

const SOFT_PENALTY_LABELS = {
  factor_exposure: "风格暴露偏离惩罚",
  industry_hhi: "行业集中度惩罚",
  max_industry: "单行业过高惩罚",
  monthly_correlation: "月度相关性惩罚",
};

const ALPHA_LABELS = {
  accruals: "应计质量",
  op_profitability: "经营盈利能力",
  asset_growth: "资产增长",
  sue: "盈利惊喜",
  coverage: "分析覆盖度",
};

const state = {
  manifest: null,
  caseData: null,
  caseCache: new Map(),
  activeCase: null,
  activeModule: "backtest",
  activeSubmodule: {},
};

const SUBMODULES = {
  fund_research: [
    { id: "pool", title: "基金池与排名", match: (section) => ["基金池与排名", "历史截面综合得分"].includes(section.title) },
    { id: "single", title: "单基金研究", match: (section) => section.type === "single_fund_research" },
  ],
  risk_exposure: [
    { id: "portfolio", title: "组合暴露", match: (section) => section.type !== "single_fund_risk" },
    { id: "single", title: "单基金暴露", match: (section) => section.type === "single_fund_risk" },
  ],
  return_attribution: [
    { id: "portfolio", title: "组合归因", match: (section) => section.type !== "single_fund_contribution" },
    { id: "single", title: "单基金贡献", match: (section) => section.type === "single_fund_contribution" },
  ],
  post_system: [
    { id: "monitor", title: "监控告警", match: (section) => ["告警日志", "再平衡触发信号", "高频监控日志"].includes(section.title) },
    { id: "health", title: "数据健康", match: (section) => section.title === "数据健康简表" },
    { id: "system", title: "系统日志", match: (section) => ["模块注册表", "运行信息", "Artifact 路径摘要", "运行日志", "结果清理操作"].includes(section.title) },
  ],
};

document.addEventListener("DOMContentLoaded", init);

async function init() {
  state.manifest = await fetchJson("data/manifest.json");
  const query = new URLSearchParams(window.location.search);
  const queryCase = query.get("case");
  const queryModule = query.get("module");
  state.activeCase = state.manifest.cases.some((item) => item.run_id === queryCase) ? queryCase : state.manifest.cases[0]?.run_id;
  state.activeModule = state.manifest.modules.some((item) => item.id === queryModule) ? queryModule : state.activeModule;
  renderCaseList();
  renderTabs();
  await loadActiveCase();
}

async function fetchJson(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`无法加载 ${url}`);
  return response.json();
}

async function loadActiveCase() {
  const item = state.manifest.cases.find((c) => c.run_id === state.activeCase);
  if (!item) return;
  if (!state.caseCache.has(item.run_id)) {
    state.caseCache.set(item.run_id, await fetchJson(item.file));
  }
  state.caseData = state.caseCache.get(item.run_id);
  renderHeader();
  renderCaseList();
  renderModule();
}

function renderHeader() {
  const meta = state.caseData.meta;
  document.getElementById("case-title").textContent = meta.case_type || meta.run_id;
  document.getElementById("case-subtitle").textContent = `run_id: ${meta.run_id}`;
  const badges = document.getElementById("case-badges");
  badges.innerHTML = "";
  [
    `状态：${meta.status}`,
    `打分卡：${meta.scorecard_template || "-"}`,
    `约束：${meta.constraint_template || "-"}`,
  ].forEach((text) => {
    const span = document.createElement("span");
    span.className = "badge";
    span.textContent = text;
    badges.appendChild(span);
  });
}

function renderCaseList() {
  const root = document.getElementById("case-list");
  root.innerHTML = "";
  state.manifest.cases.forEach((item) => {
    const button = document.createElement("button");
    button.className = `case-button ${item.run_id === state.activeCase ? "active" : ""}`;
    button.innerHTML = `
      <div class="case-name">${escapeHtml(item.case_type)}</div>
      <div class="case-meta">
        <span>年化 ${fmtPct(item.metrics?.annualized_return)}</span>
        <span>回撤 ${fmtPct(item.metrics?.max_drawdown)}</span>
        <span>夏普 ${fmtNum(item.metrics?.sharpe_ratio)}</span>
        <span>Calmar ${fmtNum(item.metrics?.calmar_ratio)}</span>
      </div>`;
    button.onclick = async () => {
      state.activeCase = item.run_id;
      updateUrlState();
      await loadActiveCase();
    };
    root.appendChild(button);
  });
}

function renderTabs() {
  const root = document.getElementById("module-tabs");
  root.innerHTML = "";
  state.manifest.modules.forEach((module) => {
    const button = document.createElement("button");
    button.className = `module-tab ${module.id === state.activeModule ? "active" : ""}`;
    button.textContent = module.title;
    button.onclick = () => {
      state.activeModule = module.id;
      updateUrlState();
      renderTabs();
      renderModule();
    };
    root.appendChild(button);
  });
}

function updateUrlState() {
  const query = new URLSearchParams();
  if (state.activeCase) query.set("case", state.activeCase);
  if (state.activeModule) query.set("module", state.activeModule);
  window.history.replaceState({}, "", `${window.location.pathname}?${query.toString()}`);
}

function renderModule() {
  const root = document.getElementById("content");
  root.innerHTML = "";
  const moduleData = state.caseData.modules[state.activeModule];
  if (!moduleData || !moduleData.sections?.length) {
    root.appendChild(emptyBox("当前案例无该模块输出。"));
    return;
  }
  if (state.activeModule === "backtest") {
    renderBacktestControl(root, moduleData);
    return;
  }
  const groups = groupedSections(state.activeModule, moduleData.sections);
  if (groups.length <= 1) {
    moduleData.sections.forEach((section, index) => renderSection(root, section, `${state.activeModule}_${index}`));
    return;
  }
  const activeId = groups.some((group) => group.id === state.activeSubmodule[state.activeModule])
    ? state.activeSubmodule[state.activeModule]
    : groups[0].id;
  state.activeSubmodule[state.activeModule] = activeId;
  const tabs = document.createElement("div");
  tabs.className = "submodule-tabs";
  groups.forEach((group) => {
    const button = document.createElement("button");
    button.className = `submodule-tab ${group.id === activeId ? "active" : ""}`;
    button.textContent = group.title;
    button.onclick = () => {
      state.activeSubmodule[state.activeModule] = group.id;
      renderModule();
    };
    tabs.appendChild(button);
  });
  root.appendChild(tabs);
  const active = groups.find((group) => group.id === activeId);
  active.sections.forEach((section, index) => renderSection(root, section, `${state.activeModule}_${active.id}_${index}`));
}

function groupedSections(moduleId, sections) {
  const defs = SUBMODULES[moduleId];
  if (!defs) return [{ id: "all", title: "全部", sections }];
  const groups = defs.map((def) => ({ ...def, sections: [] }));
  sections.forEach((section) => {
    const group = groups.find((item) => item.match(section));
    (group || groups[0]).sections.push(section);
  });
  return groups.filter((group) => group.sections.length);
}

function renderBacktestControl(root) {
  const params = state.caseData.params_snapshot || {};
  const stage1 = params.stage1 || {};
  const stage2 = params.stage2 || {};
  const stage3 = params.stage3 || {};
  const stage4 = params.stage4 || {};
  const fundPool = stage2.fund_pool || [];
  const scoreWeights = nestedGet(stage1, "performance_dimensions.weights") || {};
  const constraints = stage2.constraints || {};
  const penalties = nestedGet(stage2, "optimization.soft_penalties") || {};

  const notice = document.createElement("div");
  notice.className = "control-notice";
  notice.textContent = "静态演示版：以下控件复刻本地 Dashboard 的组合回测控制台，可选择、勾选和拖动，但不会触发在线回测计算。";
  root.appendChild(notice);

  root.appendChild(controlPanel("基金池与基准", "选择基金池、自动选基规则和回测基准。", [
    fakeMultiSelect("基金池", allFundOptions(fundPool), fundPool),
    checkControl("启用自动选基", Boolean(nestedGet(stage2, "auto_fund_pool.enabled"))),
    selectControl("自动选基模式", ["by_tag", "global_top"], nestedGet(stage2, "auto_fund_pool.mode") || "by_tag", { by_tag: "按标签选取", global_top: "全局排名优先" }),
    rangeControl("每标签选取数量", nestedGet(stage2, "auto_fund_pool.top_n_per_tag") ?? 2, 1, 5, 1),
    rangeControl("最低综合得分", nestedGet(stage2, "auto_fund_pool.min_composite_score") ?? 30, 0, 60, 5),
    rangeControl("总基金数上限", nestedGet(stage2, "auto_fund_pool.max_total_funds") ?? 12, 5, 20, 1),
    selectControl("基准", ["000300_SH", "000905_SH", "000906_SH", "000852_SH"], nestedGet(stage2, "benchmark.index_code") || "000300_SH", {
      "000300_SH": "000300_SH（沪深300）",
      "000905_SH": "000905_SH（中证500）",
      "000906_SH": "000906_SH（中证800）",
      "000852_SH": "000852_SH（中证1000）",
    }),
  ]));

  root.appendChild(controlPanel("打分卡配置", "选择参与综合评分的打分卡，并配置每个打分卡的权重。", [
    fakeMultiSelect("打分卡与权重", Object.keys(SCORECARD_LABELS), Object.keys(scoreWeights).filter((key) => num(scoreWeights[key]) > 0), SCORECARD_LABELS),
    ...Object.entries(SCORECARD_LABELS).map(([key, labelText]) => rangeControl(labelText, scoreWeights[key] ?? 0, 0, 1, 0.05)),
  ]));

  root.appendChild(controlPanel("优化与约束", "配置优化目标、硬约束和约束阈值。满仓和禁止做空作为基础约束始终启用。", [
    selectControl("优化目标", ["mean_variance"], "mean_variance", { mean_variance: "预期收益 - 风险厌恶 × 方差 - 软惩罚" }),
    rangeControl("风险厌恶系数", nestedGet(stage2, "optimization.risk_aversion") ?? 3, 0, 10, 0.25),
    rangeControl("换手惩罚强度", nestedGet(stage2, "optimization.turnover_penalty_lambda") ?? 0.003, 0, 0.05, 0.001),
    fakeMultiSelect("约束条件", Object.keys(CONSTRAINT_LABELS), Object.keys(CONSTRAINT_LABELS).filter((key) => Boolean(nestedGet(constraints, `${key}.enabled`))), CONSTRAINT_LABELS),
    rangeControl("单基金权重上限", nestedGet(constraints, "max_weight.max_weight") ?? 0.2, 0.01, 1, 0.01),
    rangeControl("单基金权重下限", nestedGet(constraints, "min_weight.min_weight") ?? 0.02, 0, 0.2, 0.005),
    rangeControl("年化波动率上限", nestedGet(constraints, "max_volatility.max_volatility") ?? 0.18, 0.01, 0.8, 0.01),
    rangeControl("单一风格绝对暴露上限", nestedGet(constraints, "absolute_factor_exposure.max_abs_exposure") ?? 1.5, 0.1, 5, 0.1),
    rangeControl("单行业权重上限", nestedGet(constraints, "industry_concentration.max_industry_weight") ?? 0.35, 0.05, 1, 0.01),
    rangeControl("前三大行业合计上限", nestedGet(constraints, "industry_concentration.max_top3_weight") ?? 0.7, 0.1, 1, 0.01),
    rangeControl("行业集中度 HHI 上限", nestedGet(constraints, "industry_concentration.max_hhi") ?? 0.25, 0.02, 1, 0.01),
    rangeControl("单次换手率上限", nestedGet(constraints, "turnover.max_turnover") ?? 0.3, 0, 1, 0.01),
  ]));

  root.appendChild(controlPanel("软惩罚", "软惩罚进入目标函数，用于偏好更稳健的组合；它不会像硬约束一样直接判定不可行。", [
    fakeMultiSelect("软惩罚", Object.keys(SOFT_PENALTY_LABELS), Object.keys(SOFT_PENALTY_LABELS).filter((key) => Boolean(nestedGet(penalties, `${key}.enabled`))), SOFT_PENALTY_LABELS),
    rangeControl("风格暴露惩罚强度", nestedGet(penalties, "factor_exposure.lambda") ?? 0.01, 0, 1, 0.005),
    rangeControl("风格暴露目标值", nestedGet(penalties, "factor_exposure.target") ?? 0, -2, 2, 0.1),
    rangeControl("行业集中度惩罚强度", nestedGet(penalties, "industry_hhi.lambda") ?? 0.02, 0, 1, 0.005),
    rangeControl("单行业过高惩罚强度", nestedGet(penalties, "max_industry.lambda") ?? 0.02, 0, 1, 0.005),
    rangeControl("单行业惩罚起点", nestedGet(penalties, "max_industry.target") ?? 0.25, 0.05, 1, 0.01),
    rangeControl("月度相关性惩罚强度", nestedGet(penalties, "monthly_correlation.lambda") ?? 0.01, 0, 1, 0.005),
  ]));

  root.appendChild(controlPanel("收益观点 / Black-Litterman", "将 Stage 1 年化 alpha 作为收益观点，与等权先验融合，生成后验预期收益。", [
    checkControl("启用 Black-Litterman", Boolean(nestedGet(stage2, "black_litterman.enabled"))),
    rangeControl("BL tau（先验缩放）", nestedGet(stage2, "black_litterman.tau") ?? 0.05, 0.01, 0.2, 0.01),
    rangeControl("BL 风险厌恶", nestedGet(stage2, "black_litterman.risk_aversion") ?? 3, 1, 10, 0.5),
    rangeControl("BL 置信度下限", nestedGet(stage2, "black_litterman.views.confidence.min") ?? 0.2, 0.05, 0.5, 0.05),
    rangeControl("BL 置信度上限", nestedGet(stage2, "black_litterman.views.confidence.max") ?? 0.7, 0.4, 0.95, 0.05),
    checkControl("启用 BL 单 run 滚动校准", Boolean(nestedGet(stage2, "black_litterman.views.confidence.calibration.enabled"))),
  ]));

  root.appendChild(controlPanel("回测与监控", "配置回测区间、交易成本和投后监控参数。", [
    dateControl("回测开始", stage3.start_date || "2021-01-01"),
    dateControl("回测结束", stage3.end_date || "2025-12-31"),
    rangeControl("交易成本", stage3.transaction_cost ?? 0.003, 0, 0.05, 0.001),
    checkControl("启用投后监控", Boolean(stage3.enable_stage4_rules)),
    rangeControl("净值断更容忍天数", nestedGet(stage4, "monitoring.max_consecutive_nav_gap_days") ?? 5, 3, 15, 1),
    rangeControl("日频权重漂移阈值", nestedGet(stage4, "monitoring.daily_weight_drift_threshold") ?? 0.05, 0.02, 0.15, 0.01),
  ]));

  const actions = document.createElement("div");
  actions.className = "control-actions";
  actions.innerHTML = `<button type="button">重新运行全流程</button><button type="button">读取/刷新现有结果</button><span>静态演示版按钮仅用于展示，不会提交计算。</span>`;
  root.appendChild(actions);

  const preview = document.createElement("details");
  preview.className = "control-panel";
  preview.innerHTML = `<summary>当前页面参数预览</summary><pre>${escapeHtml(JSON.stringify(params, null, 2))}</pre>`;
  root.appendChild(preview);
}

function controlPanel(title, caption, controls) {
  const details = document.createElement("details");
  details.className = "control-panel";
  details.open = true;
  const summary = document.createElement("summary");
  summary.innerHTML = `<span>${escapeHtml(title)}</span><small>${escapeHtml(caption || "")}</small>`;
  details.appendChild(summary);
  const body = document.createElement("div");
  body.className = "control-grid";
  controls.filter(Boolean).forEach((control) => body.appendChild(control));
  details.appendChild(body);
  return details;
}

function fakeMultiSelect(labelText, options, selected, labelMap = {}) {
  const box = document.createElement("div");
  box.className = "control-field control-wide";
  const selectedSet = new Set((selected || []).map(String));
  box.innerHTML = `<label>${escapeHtml(labelText)}</label>`;
  const chips = document.createElement("div");
  chips.className = "fake-select";
  (selected || []).forEach((value) => {
    const chip = document.createElement("span");
    chip.className = "chip selected";
    chip.textContent = labelMap[value] || value;
    chips.appendChild(chip);
  });
  if (!selected?.length) {
    const chip = document.createElement("span");
    chip.className = "chip muted";
    chip.textContent = "未选择";
    chips.appendChild(chip);
  }
  box.appendChild(chips);
  const optionGrid = document.createElement("div");
  optionGrid.className = "option-grid";
  options.forEach((value) => {
    const item = document.createElement("label");
    item.className = "check-line";
    item.innerHTML = `<input type="checkbox" ${selectedSet.has(String(value)) ? "checked" : ""} /> <span>${escapeHtml(labelMap[value] || value)}</span>`;
    optionGrid.appendChild(item);
  });
  box.appendChild(optionGrid);
  return box;
}

function rangeControl(labelText, value, min, max, step) {
  const field = document.createElement("div");
  field.className = "control-field";
  const safeValue = Number.isFinite(num(value)) ? Number(value) : Number(min);
  const safeMin = Math.min(Number(min), safeValue);
  const safeMax = Math.max(Number(max), safeValue);
  field.innerHTML = `
    <div class="range-head"><label>${escapeHtml(labelText)}</label><output>${escapeHtml(formatControlValue(safeValue, step))}</output></div>
    <input type="range" min="${safeMin}" max="${safeMax}" step="${step}" value="${safeValue}" />
  `;
  const input = field.querySelector("input");
  const output = field.querySelector("output");
  input.addEventListener("input", () => {
    output.textContent = formatControlValue(Number(input.value), step);
  });
  return field;
}

function selectControl(labelText, options, selected, labelMap = {}) {
  const field = document.createElement("div");
  field.className = "control-field";
  const select = document.createElement("select");
  select.className = "selector";
  options.forEach((value) => {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = labelMap[value] || value;
    option.selected = String(value) === String(selected);
    select.appendChild(option);
  });
  field.innerHTML = `<label>${escapeHtml(labelText)}</label>`;
  field.appendChild(select);
  return field;
}

function checkControl(labelText, checked) {
  const field = document.createElement("label");
  field.className = "control-field check-card";
  field.innerHTML = `<input type="checkbox" ${checked ? "checked" : ""} /> <span>${escapeHtml(labelText)}</span>`;
  return field;
}

function dateControl(labelText, value) {
  const field = document.createElement("div");
  field.className = "control-field";
  field.innerHTML = `<label>${escapeHtml(labelText)}</label><input class="date-input" type="date" value="${escapeAttr(dateOnly(value))}" />`;
  return field;
}

function allFundOptions(fundPool) {
  return Array.from(new Set([...(fundPool || [])])).filter(Boolean);
}

function nestedGet(data, dottedKey) {
  return String(dottedKey).split(".").reduce((node, key) => (node && typeof node === "object" ? node[key] : undefined), data);
}

function formatControlValue(value, step) {
  const decimals = String(step).includes(".") ? Math.min(4, String(step).split(".")[1].length) : 0;
  const text = Number(value).toFixed(decimals);
  return text.includes(".") ? text.replace(/0+$/, "").replace(/\.$/, "") : text;
}

function renderSection(root, section, key) {
  if (section.type === "hero") return root.appendChild(heroCard(section));
  if (section.type === "metric_cards") return root.appendChild(metricCards(section));
  if (section.type === "table") return root.appendChild(tableCard(section));
  if (section.type === "table_grid") return root.appendChild(tableGrid(section));
  if (section.type === "fund_pool_snapshot") return root.appendChild(fundPoolSnapshotCard(section));
  if (section.type === "score_history_selector") return root.appendChild(scoreHistorySelectorCard(section));
  if (section.type === "target_weight_selector") return root.appendChild(targetWeightSelectorCard(section));
  if (section.type === "portfolio_exposure_selector") return root.appendChild(portfolioExposureSelectorCard(section));
  if (section.type === "params_snapshot") return root.appendChild(paramsSnapshotCard(section));
  if (section.type === "run_log") return root.appendChild(runLogCard(section));
  if (section.type === "system_actions") return root.appendChild(systemActionsCard(section));
  if (section.type === "run_info") return root.appendChild(tableCard({ ...section, type: "table" }));
  if (section.type === "nav_drawdown") return root.appendChild(plotCard(section, key, drawNavChart));
  if (section.type === "bar") return root.appendChild(plotCard(section, key, drawBarChart));
  if (section.type === "line_wide") return root.appendChild(plotCard(section, key, drawWideLineChart));
  if (section.type === "line_long") return root.appendChild(plotCard(section, key, drawLongLineChart));
  if (section.type === "bl_chart") return root.appendChild(plotCard(section, key, drawBlChart));
  if (section.type === "daily_attribution") return root.appendChild(dailyAttributionCard(section));
  if (section.type === "single_fund_research") return root.appendChild(singleFundResearchCard(section));
  if (section.type === "single_fund_risk") return root.appendChild(singleFundRiskCard(section));
  if (section.type === "single_fund_contribution") return root.appendChild(singleFundContributionCard(section));
  root.appendChild(emptyBox(`暂不支持的组件：${section.type}`));
}

function heroCard(section) {
  const card = document.createElement("div");
  card.className = "card hero";
  card.innerHTML = `<h2>${escapeHtml(section.title)}</h2><p>${escapeHtml(section.text || "")}</p>`;
  return card;
}

function metricCards(section) {
  const card = baseCard(section.title);
  const rows = rowsOf(section.data);
  if (!rows.length) return withEmpty(card);
  const grid = document.createElement("div");
  grid.className = "metric-grid";
  rows.forEach((row) => {
    const metric = row.metric || row["指标"] || row["项目"] || Object.values(row)[0];
    const value = row.value ?? row["值"] ?? Object.values(row)[1];
    const item = document.createElement("div");
    item.className = "metric-card";
    item.innerHTML = `<div class="metric-label">${escapeHtml(metric)}</div><div class="metric-value">${escapeHtml(value)}</div>`;
    grid.appendChild(item);
  });
  card.appendChild(grid);
  return card;
}

function tableCard(section) {
  const card = baseCard(section.title);
  if (section.caption) addCaption(card, section.caption);
  renderTable(card, section.data);
  return card;
}

function tableGrid(section) {
  const card = baseCard(section.title);
  const grid = document.createElement("div");
  grid.className = "grid-2";
  (section.tables || []).forEach((table) => {
    const child = document.createElement("div");
    child.className = "card";
    child.innerHTML = `<h2>${escapeHtml(table.title)}</h2>`;
    renderTable(child, table.data, { pageSize: 12 });
    grid.appendChild(child);
  });
  if (!grid.children.length) return withEmpty(card);
  card.appendChild(grid);
  return card;
}

function plotCard(section, key, drawFn) {
  const card = baseCard(section.title);
  const rows = rowsOf(section.data);
  if (!rows.length) return withEmpty(card);
  const div = document.createElement("div");
  div.id = `chart_${key}`;
  div.className = "chart";
  card.appendChild(div);
  requestAnimationFrame(() => drawFn(div, section));
  return card;
}

function dailyAttributionCard(section) {
  const card = baseCard(section.title);
  const rows = rowsOf(section.data);
  if (!rows.length) return withEmpty(card);
  const dates = unique(rows.map((r) => dateOnly(r.date))).filter(Boolean).sort();
  const select = selector(dates, dates[dates.length - 1]);
  card.appendChild(select);
  const chart = document.createElement("div");
  chart.className = "chart";
  card.appendChild(chart);
  const tableHost = document.createElement("div");
  card.appendChild(tableHost);
  const redraw = () => {
    const filtered = rows.filter((r) => dateOnly(r.date) === select.value).sort((a, b) => num(b.gross_contribution) - num(a.gross_contribution));
    drawHorizontalBar(chart, filtered, "gross_contribution", "fund_name", "毛收益贡献", true);
    tableHost.innerHTML = "";
    renderTable(tableHost, { rows: filtered, columns: Object.keys(filtered[0] || {}) }, { pageSize: 15 });
  };
  select.onchange = redraw;
  requestAnimationFrame(redraw);
  return card;
}

function fundPoolSnapshotCard(section) {
  const card = baseCard(section.title);
  const snapshots = section.snapshots || [];
  if (!snapshots.length) return withEmpty(card);
  const labels = snapshots.map((item) => item.label);
  const select = selector(labels, labels[0]);
  card.appendChild(labeledBlock("选择截面", select));
  const host = document.createElement("div");
  card.appendChild(host);
  const redraw = () => {
    host.innerHTML = "";
    const item = snapshots.find((snapshot) => snapshot.label === select.value) || snapshots[0];
    const rankingRows = rowsOf(item.ranking);
    if (item.score_columns?.length && rankingRows.length) {
      host.appendChild(plotInline("维度打分卡", (div) => drawHeatmap(div, rankingRows, item.score_columns)));
    }
    host.appendChild(tableInline("基金综合排名", rankingRows));
    host.appendChild(tableInline("基金列表", rowsOf(item.fund_list)));
    if (rowsOf(item.quality).length) host.appendChild(tableInline("收益质量", rowsOf(item.quality)));
  };
  select.onchange = redraw;
  redraw();
  return card;
}

function scoreHistorySelectorCard(section) {
  const card = baseCard(section.title);
  const rows = rowsOf(section.data);
  if (!rows.length) return withEmpty(card);
  const funds = unique(rows.map((r) => String(r.ts_code)).filter(Boolean));
  const selected = funds.slice(0, 5);
  card.appendChild(fakeMultiSelect("选择基金", funds, selected, section.nameMap || {}));
  const chart = document.createElement("div");
  chart.className = "chart";
  card.appendChild(chart);
  const tableHost = document.createElement("div");
  card.appendChild(tableHost);
  const filtered = rows.filter((r) => selected.includes(String(r.ts_code)));
  requestAnimationFrame(() => drawLongLineChart(chart, { ...section, data: rowsPayload(filtered) }));
  renderTable(tableHost, rowsPayload(filtered), { pageSize: 15 });
  return card;
}

function targetWeightSelectorCard(section) {
  const card = baseCard(section.title);
  const rows = rowsOf(section.data);
  if (!rows.length) return withEmpty(card);
  const dateKey = findDateCol(rows);
  const dates = unique(rows.map((r) => dateOnly(r[dateKey]))).filter(Boolean).sort();
  const select = selector(dates, dates.at(-1));
  card.appendChild(labeledBlock("选择权重截面", select));
  const chart = document.createElement("div");
  chart.className = "chart";
  card.appendChild(chart);
  const redraw = () => {
    const row = rows.find((r) => dateOnly(r[dateKey]) === select.value) || rows.at(-1);
    const data = weightRowToLong(row, dateKey, section.nameMap || {});
    drawHorizontalBar(chart, data, "weight", "fund_name", "目标权重", true);
  };
  select.onchange = redraw;
  requestAnimationFrame(redraw);
  return card;
}

function portfolioExposureSelectorCard(section) {
  const card = baseCard(section.title);
  const rows = rowsOf(section.data);
  if (!rows.length) return withEmpty(card);
  const dateKey = rows[0].date !== undefined ? "date" : null;
  const host = document.createElement("div");
  if (dateKey) {
    const dates = unique(rows.map((r) => dateOnly(r[dateKey]))).filter(Boolean).sort();
    const select = selector(dates, dates.at(-1));
    card.appendChild(labeledBlock("选择组合暴露截面", select));
    select.onchange = () => renderPortfolioExposure(host, rows.filter((r) => dateOnly(r[dateKey]) === select.value), section);
    card.appendChild(host);
    renderPortfolioExposure(host, rows.filter((r) => dateOnly(r[dateKey]) === select.value), section);
  } else {
    card.appendChild(host);
    renderPortfolioExposure(host, rows, section);
  }
  return card;
}

function renderPortfolioExposure(host, rows, section) {
  host.innerHTML = "";
  const grid = document.createElement("div");
  grid.className = "grid-2";
  const chartCard = plotInline(section.title, (div) => drawBarChart(div, {
    ...section,
    type: "bar",
    data: rowsPayload(rows),
    x: section.keyCol,
    y: section.valueCol || "portfolio",
    series: [section.valueCol || "portfolio"],
  }));
  const tableCardNode = tableInline(`${section.title}明细`, rows);
  grid.appendChild(chartCard);
  grid.appendChild(tableCardNode);
  host.appendChild(grid);
}

function paramsSnapshotCard(section) {
  const details = document.createElement("details");
  details.className = "control-panel";
  details.innerHTML = `<summary><span>${escapeHtml(section.title)}</span><small>当前 run 使用的完整参数快照。</small></summary><pre>${escapeHtml(JSON.stringify(section.data || {}, null, 2))}</pre>`;
  return details;
}

function runLogCard(section) {
  const details = document.createElement("details");
  details.className = "control-panel";
  details.innerHTML = `<summary><span>${escapeHtml(section.title)}</span><small>原 Dashboard 的运行日志折叠区。</small></summary><pre>${escapeHtml(section.text || "当前案例无运行日志。")}</pre>`;
  return details;
}

function systemActionsCard(section) {
  const card = baseCard(section.title);
  card.innerHTML += `<div class="control-actions"><button type="button">清理失败运行</button><button type="button">清理旧运行结果</button><span>静态演示版仅展示按钮，不会删除本地文件。</span></div>`;
  return card;
}

function singleFundResearchCard(section) {
  const card = baseCard(section.title);
  const fundList = rowsOf(section.data?.fund_list);
  if (!fundList.length) return withEmpty(card);
  const options = fundList.map((r) => ({ value: String(r.ts_code), label: r.fund_name || section.nameMap?.[r.ts_code] || r.ts_code }));
  const select = objectSelector(options);
  card.appendChild(select);
  const host = document.createElement("div");
  card.appendChild(host);
  const redraw = () => {
    const code = select.value;
    host.innerHTML = "";
    renderTable(host, { rows: fundList.filter((r) => String(r.ts_code) === code), columns: Object.keys(fundList[0] || {}) }, { pageSize: 5 });
    host.appendChild(plotInline("基金业绩与回撤", (div) => drawNavChart(div, { data: rowsPayload(rowsOf(section.data.nav).filter((r) => String(r.ts_code) === code)) })));
    host.appendChild(alphaSignalCard(rowsOf(section.data.alpha).filter((r) => String(r.ts_code) === code)));
    host.appendChild(plotInline("单基金历史打分卡", (div) => drawLongLineChart(div, {
      data: rowsPayload(rowsOf(section.data.score_history).filter((r) => String(r.ts_code) === code)),
      x: "date",
      series: "metric",
      value: "value",
    })));
    host.appendChild(tableInline("单基金历史得分表", rowsOf(section.data.score_history).filter((r) => String(r.ts_code) === code)));
  };
  select.onchange = redraw;
  redraw();
  return card;
}

function alphaSignalCard(rows) {
  const card = baseCard("Alpha 信号");
  if (!rows.length) return withEmpty(card);
  const dateKey = ["报告期", "date", "end_date"].find((key) => rows.some((r) => r[key] !== undefined));
  const dates = dateKey ? unique(rows.map((r) => dateOnly(r[dateKey])).filter(Boolean)).sort() : [];
  const select = dates.length ? selector(dates, dates.at(-1)) : null;
  if (select) card.appendChild(labeledBlock("选择 Alpha 信号截面", select));
  const chart = document.createElement("div");
  chart.className = "chart";
  const tableHost = document.createElement("div");
  card.appendChild(chart);
  card.appendChild(tableHost);
  const redraw = () => {
    const filtered = select ? rows.filter((r) => dateOnly(r[dateKey]) === select.value) : rows;
    const latest = filtered.at(-1) || filtered[0] || {};
    const chartRows = Object.entries(ALPHA_LABELS)
      .filter(([key]) => Number.isFinite(num(latest[key])))
      .map(([key, name]) => ({ 指标: name, 指标值: num(latest[key]) }));
    drawBarChart(chart, { data: rowsPayload(chartRows), x: "指标", y: "指标值", series: ["指标值"] });
    tableHost.innerHTML = "";
    renderTable(tableHost, rowsPayload(filtered), { pageSize: 8 });
  };
  if (select) select.onchange = redraw;
  requestAnimationFrame(redraw);
  return card;
}

function singleFundRiskCard(section) {
  const card = baseCard(section.title);
  const fundList = rowsOf(section.data?.fund_list);
  if (!fundList.length) return withEmpty(card);
  const select = objectSelector(fundList.map((r) => ({ value: String(r.ts_code), label: r.fund_name || r.ts_code })));
  card.appendChild(select);
  const host = document.createElement("div");
  card.appendChild(host);
  const redraw = () => {
    const code = select.value;
    host.innerHTML = "";
    const styleRows = rowsOf(section.data.style_history).filter((r) => String(r.ts_code) === code);
    const factors = Object.keys(FACTOR_LABELS).filter((factor) => styleRows.some((r) => r.factor === factor));
    const selectedFactors = factors.slice(0, 5);
    if (factors.length) host.appendChild(fakeMultiSelect("选择展示因子", factors, selectedFactors, FACTOR_LABELS));
    host.appendChild(plotInline("风格暴露历史", (div) => drawLongLineChart(div, {
      data: rowsPayload(styleRows.filter((r) => !selectedFactors.length || selectedFactors.includes(r.factor))),
      x: "date",
      series: "factor_cn",
      value: "value",
    })));
    host.appendChild(crossSectionBlock("风格暴露截面", rowsOf(section.data.style_exposure).filter((r) => String(r.ts_code) === code), "factor_cn", "value", false));
    host.appendChild(crossSectionBlock("行业暴露截面", rowsOf(section.data.industry_exposure).filter((r) => String(r.ts_code) === code), "industry", "weight", true, 15));
  };
  select.onchange = redraw;
  redraw();
  return card;
}

function crossSectionBlock(title, rows, labelKey, valueKey, percent, topN = null) {
  const card = baseCard(title);
  if (!rows.length) return withEmpty(card);
  const actualLabelKey = rows.some((r) => r[labelKey] !== undefined) ? labelKey : (labelKey === "factor_cn" ? "factor" : labelKey);
  const dateKey = rows[0].date !== undefined ? "date" : null;
  const dates = dateKey ? unique(rows.map((r) => dateOnly(r[dateKey])).filter(Boolean)).sort() : [];
  const select = dates.length ? selector(dates, dates.at(-1)) : null;
  if (select) card.appendChild(labeledBlock("选择截面日期", select));
  const grid = document.createElement("div");
  grid.className = "grid-2";
  card.appendChild(grid);
  const redraw = () => {
    grid.innerHTML = "";
    let filtered = select ? rows.filter((r) => dateOnly(r[dateKey]) === select.value) : latestByDate(rows, dateKey || "date");
    filtered = filtered.slice().sort((a, b) => num(b[valueKey]) - num(a[valueKey]));
    const plotRows = topN ? filtered.slice(0, topN) : filtered;
    grid.appendChild(plotInline(title, (div) => drawHorizontalBar(div, plotRows, valueKey, actualLabelKey, title, percent)));
    grid.appendChild(tableInline(`${title}表`, filtered));
  };
  if (select) select.onchange = redraw;
  redraw();
  return card;
}

function singleFundContributionCard(section) {
  const card = baseCard(section.title);
  const fundList = rowsOf(section.data?.fund_list);
  if (!fundList.length) return withEmpty(card);
  const select = objectSelector(fundList.map((r) => ({ value: String(r.ts_code), label: r.fund_name || r.ts_code })));
  card.appendChild(select);
  const tabs = miniTabs(["风格收益贡献", "行业收益贡献"]);
  card.appendChild(tabs.root);
  const host = document.createElement("div");
  card.appendChild(host);
  const redraw = () => {
    const code = select.value;
    host.innerHTML = "";
    const style = rowsOf(section.data.style_contribution).filter((r) => String(r.ts_code) === code);
    const industry = rowsOf(section.data.industry_contribution).filter((r) => String(r.ts_code) === code);
    if (tabs.active() === "风格收益贡献") {
      host.appendChild(contributionBlock("风格收益贡献", style, "factor_cn", "estimated_contribution", true));
    } else {
      host.appendChild(contributionBlock("行业收益贡献", industry, "industry", "estimated_contribution", true, 20));
    }
  };
  select.onchange = redraw;
  tabs.onchange = redraw;
  redraw();
  return card;
}

function contributionBlock(title, rows, labelKey, valueKey, percent, topN = null) {
  const card = baseCard(title);
  if (!rows.length) return withEmpty(card);
  const actualLabelKey = rows.some((r) => r[labelKey] !== undefined) ? labelKey : (labelKey === "factor_cn" ? "factor" : labelKey);
  const dates = unique(rows.map((r) => dateOnly(r.date)).filter(Boolean)).sort();
  const select = dates.length ? selector(dates, dates.at(-1)) : null;
  if (select) card.appendChild(labeledBlock("选择截面日期", select));
  const grid = document.createElement("div");
  grid.className = "grid-2";
  card.appendChild(grid);
  const redraw = () => {
    grid.innerHTML = "";
    let filtered = select ? rows.filter((r) => dateOnly(r.date) === select.value) : latestByDate(rows, "date");
    filtered = filtered.slice().sort((a, b) => num(b[valueKey]) - num(a[valueKey]));
    const plotRows = topN ? filtered.slice(0, topN) : filtered;
    grid.appendChild(plotInline(title, (div) => drawHorizontalBar(div, plotRows, valueKey, actualLabelKey, "贡献", percent)));
    grid.appendChild(tableInline(`${title}表`, filtered));
  };
  if (select) select.onchange = redraw;
  redraw();
  return card;
}

function drawNavChart(div, section) {
  const rows = rowsOf(section.data);
  const dateCol = findDateCol(rows);
  const numericCols = Object.keys(rows[0] || {}).filter((k) => k !== dateCol && rows.some((r) => Number.isFinite(num(r[k]))));
  if (!dateCol || !numericCols.length) return div.replaceWith(emptyBox("没有可绘制的净值数据。"));
  const x = rows.map((r) => r[dateCol]);
  const primary = numericCols[0];
  const benchmark = numericCols[1];
  const p = normalize(rows.map((r) => num(r[primary])));
  const b = benchmark ? normalize(rows.map((r) => num(r[benchmark]))) : null;
  const traces = [
    { x, y: p.map((v) => v - 1), name: primary, type: "scatter", mode: "lines", line: { color: "#b7353d", width: 2.5 }, xaxis: "x", yaxis: "y" },
    { x, y: drawdown(p), name: `${primary}回撤`, type: "scatter", mode: "lines", fill: "tozeroy", line: { color: "#b7353d", width: 1.4 }, xaxis: "x2", yaxis: "y2" },
  ];
  if (b) {
    traces.push({ x, y: b.map((v) => v - 1), name: benchmark, type: "scatter", mode: "lines", line: { color: "#2563eb", width: 2 }, xaxis: "x", yaxis: "y" });
    traces.push({ x, y: drawdown(b), name: `${benchmark}回撤`, type: "scatter", mode: "lines", line: { color: "#2563eb", width: 1.3 }, xaxis: "x2", yaxis: "y2" });
  }
  Plotly.newPlot(div, traces, chartLayout({ height: 360, yTick: ".0%", grid: true, twoRows: true }), { responsive: true, displayModeBar: true });
}

function drawBarChart(div, section) {
  const rows = rowsOf(section.data);
  const xKey = section.x;
  const yKey = section.y;
  if (!rows.length || !xKey) return div.replaceWith(emptyBox("没有可绘制的数据。"));
  if (section.orientation === "h") return drawHorizontalBar(div, rows, xKey, yKey, section.title, section.percent);
  const series = section.series || [yKey];
  const traces = series.filter(Boolean).map((col) => ({
    x: rows.map((r) => section.factorLabels ? (FACTOR_LABELS[r[xKey]] || r[xKey]) : r[xKey]),
    y: rows.map((r) => num(r[col])),
    name: label(col),
    type: "bar",
    text: rows.map((r) => section.percent ? fmtPct(num(r[col])) : fmtNum(num(r[col]))),
    textposition: "outside",
  }));
  Plotly.newPlot(div, traces, chartLayout({ height: 320, yTick: section.percent ? ".0%" : "" }), { responsive: true });
}

function drawHorizontalBar(div, rows, valueKey, labelKey, title, percent) {
  const clean = rows.filter((r) => Number.isFinite(num(r[valueKey]))).slice().sort((a, b) => num(a[valueKey]) - num(b[valueKey]));
  if (!clean.length) return div.replaceWith(emptyBox("没有可绘制的数据。"));
  const trace = {
    x: clean.map((r) => num(r[valueKey])),
    y: clean.map((r) => label(r[labelKey] || r.ts_code || r.factor || r.industry)),
    type: "bar",
    orientation: "h",
    marker: { color: "#0f766e" },
    text: clean.map((r) => percent ? fmtPct(num(r[valueKey])) : fmtNum(num(r[valueKey]))),
    textposition: "outside",
    cliponaxis: false,
    name: title,
  };
  Plotly.newPlot(div, [trace], chartLayout({ height: Math.min(380, Math.max(260, clean.length * 22)), xTick: percent ? ".0%" : "" }), { responsive: true });
}

function drawWideLineChart(div, section) {
  const rows = rowsOf(section.data);
  const xKey = section.x || findDateCol(rows);
  const cols = Object.keys(rows[0] || {}).filter((k) => k !== xKey && rows.some((r) => Number.isFinite(num(r[k]))));
  const traces = cols.map((col) => ({ x: rows.map((r) => r[xKey]), y: rows.map((r) => num(r[col])), name: col, type: "scatter", mode: "lines" }));
  Plotly.newPlot(div, traces, chartLayout({ height: 320 }), { responsive: true });
}

function drawLongLineChart(div, section) {
  const rows = rowsOf(section.data);
  const xKey = section.x || "date";
  const sKey = section.series;
  const vKey = section.value;
  const groups = groupBy(rows, (r) => section.nameMap?.[r[sKey]] || label(r[sKey]));
  const traces = Object.entries(groups).map(([name, values]) => ({
    x: values.map((r) => r[xKey]),
    y: values.map((r) => num(r[vKey])),
    name,
    type: "scatter",
    mode: "lines+markers",
  }));
  Plotly.newPlot(div, traces, chartLayout({ height: 320 }), { responsive: true });
}

function drawBlChart(div, section) {
  const rows = rowsOf(section.data);
  const cols = [
    ["raw_view", "原始 Alpha 观点", "#c2410c"],
    ["prior", "BL 先验收益", "#2563eb"],
    ["posterior", "BL 后验收益", "#0f766e"],
  ];
  const traces = cols.filter(([col]) => rows.some((r) => Number.isFinite(num(r[col])))).map(([col, name, color]) => ({
    x: rows.map((r) => num(r[col])),
    y: rows.map((r) => r.fund_name || r.ts_code),
    name,
    type: "bar",
    orientation: "h",
    marker: { color },
    text: rows.map((r) => fmtPct(num(r[col]))),
    textposition: "outside",
  }));
  if (!traces.length) return div.replaceWith(emptyBox("当前案例未启用或未产出 BL 对比数据。"));
  Plotly.newPlot(div, traces, chartLayout({ height: Math.min(420, Math.max(300, rows.length * 26)), xTick: ".0%", barmode: "group" }), { responsive: true });
}

function renderTable(host, payload, options = {}) {
  const rows = rowsOf(payload);
  const columns = columnsOf(payload);
  if (!rows.length || !columns.length) {
    host.appendChild(emptyBox("当前案例无该表输出。"));
    return;
  }
  const pageSize = options.pageSize || 20;
  let page = 0;
  let sortKey = null;
  let sortDir = 1;
  const tools = document.createElement("div");
  tools.className = "table-tools";
  const search = document.createElement("input");
  search.className = "table-search";
  search.placeholder = "搜索表格";
  tools.appendChild(search);
  const wrap = document.createElement("div");
  wrap.className = "table-wrap";
  const pager = document.createElement("div");
  pager.className = "pager";
  host.appendChild(tools);
  host.appendChild(wrap);
  host.appendChild(pager);
  const redraw = () => {
    const q = search.value.trim().toLowerCase();
    let data = rows.filter((row) => !q || columns.some((c) => String(row[c] ?? "").toLowerCase().includes(q)));
    if (sortKey) {
      data = data.slice().sort((a, b) => compare(a[sortKey], b[sortKey]) * sortDir);
    }
    const pages = Math.max(1, Math.ceil(data.length / pageSize));
    page = Math.min(page, pages - 1);
    const shown = data.slice(page * pageSize, (page + 1) * pageSize);
    wrap.innerHTML = `<table><thead><tr>${columns.map((c) => `<th data-col="${escapeAttr(c)}">${escapeHtml(c)}</th>`).join("")}</tr></thead><tbody>${shown.map((r) => `<tr>${columns.map((c) => `<td>${escapeHtml(formatCell(r[c]))}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
    wrap.querySelectorAll("th").forEach((th) => {
      th.onclick = () => {
        const col = th.dataset.col;
        if (sortKey === col) sortDir *= -1;
        else {
          sortKey = col;
          sortDir = 1;
        }
        redraw();
      };
    });
    pager.innerHTML = "";
    const prev = document.createElement("button");
    prev.textContent = "上一页";
    prev.disabled = page === 0;
    prev.onclick = () => {
      page -= 1;
      redraw();
    };
    const next = document.createElement("button");
    next.textContent = "下一页";
    next.disabled = page >= pages - 1;
    next.onclick = () => {
      page += 1;
      redraw();
    };
    pager.append(`共 ${data.length} 行，第 ${page + 1}/${pages} 页`);
    pager.appendChild(prev);
    pager.appendChild(next);
  };
  search.oninput = () => {
    page = 0;
    redraw();
  };
  redraw();
}

function baseCard(title) {
  const card = document.createElement("div");
  card.className = "card";
  card.innerHTML = `<h2>${escapeHtml(title || "")}</h2>`;
  return card;
}

function addCaption(card, text) {
  const p = document.createElement("p");
  p.className = "card-caption";
  p.textContent = text;
  card.appendChild(p);
}

function withEmpty(card) {
  card.appendChild(emptyBox("当前案例无该输出。"));
  return card;
}

function emptyBox(text) {
  const div = document.createElement("div");
  div.className = "empty";
  div.textContent = text;
  return div;
}

function selector(values, selected) {
  const select = document.createElement("select");
  select.className = "selector";
  values.forEach((value) => {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = value;
    option.selected = value === selected;
    select.appendChild(option);
  });
  return select;
}

function objectSelector(options) {
  const select = document.createElement("select");
  select.className = "selector";
  options.forEach((item) => {
    const option = document.createElement("option");
    option.value = item.value;
    option.textContent = item.label;
    select.appendChild(option);
  });
  return select;
}

function plotInline(title, drawFn) {
  const card = baseCard(title);
  const div = document.createElement("div");
  div.className = "chart";
  card.appendChild(div);
  requestAnimationFrame(() => drawFn(div));
  return card;
}

function tableInline(title, rows) {
  const card = baseCard(title);
  renderTable(card, { rows, columns: Object.keys(rows[0] || {}) });
  return card;
}

function labeledBlock(labelText, child) {
  const wrap = document.createElement("div");
  wrap.className = "control-field control-wide";
  const labelNode = document.createElement("label");
  labelNode.textContent = labelText;
  wrap.appendChild(labelNode);
  wrap.appendChild(child);
  return wrap;
}

function weightRowToLong(row, dateKey, nameMap) {
  return Object.entries(row || {})
    .filter(([key]) => ![dateKey, "portfolio_value"].includes(key))
    .map(([key, value]) => ({ ts_code: key, fund_name: nameMap[key] || key, weight: num(value) }))
    .filter((item) => Number.isFinite(item.weight) && Math.abs(item.weight) > 1e-8)
    .sort((a, b) => b.weight - a.weight);
}

function drawHeatmap(div, rows, scoreColumns) {
  const labelKey = rows.some((r) => r["基金名称"] !== undefined) ? "基金名称" : rows.some((r) => r.fund_name !== undefined) ? "fund_name" : "ts_code";
  const clean = rows.filter((row) => scoreColumns.some((col) => Number.isFinite(num(row[col])))).slice(0, 40);
  if (!clean.length) return div.replaceWith(emptyBox("没有可绘制的打分卡数据。"));
  Plotly.newPlot(div, [{
    z: clean.map((row) => scoreColumns.map((col) => num(row[col]))),
    x: scoreColumns.map(label),
    y: clean.map((row) => row[labelKey] || row.ts_code || ""),
    type: "heatmap",
    colorscale: "RdYlGn",
    zmin: 0,
    zmax: 100,
    hoverongaps: false,
  }], chartLayout({ height: Math.min(520, Math.max(300, clean.length * 22)) }), { responsive: true });
}

function miniTabs(labels) {
  let active = labels[0];
  const root = document.createElement("div");
  root.className = "submodule-tabs";
  let onchange = null;
  const repaint = () => {
    root.innerHTML = "";
    labels.forEach((text) => {
      const button = document.createElement("button");
      button.className = `submodule-tab ${text === active ? "active" : ""}`;
      button.textContent = text;
      button.onclick = () => {
        active = text;
        repaint();
        if (onchange) onchange(active);
      };
      root.appendChild(button);
    });
  };
  repaint();
  return {
    root,
    active: () => active,
    set onchange(fn) {
      onchange = fn;
    },
  };
}

function rowsPayload(rows) {
  return { rows, columns: Object.keys(rows[0] || {}) };
}

function rowsOf(payload) {
  const rows = payload?.rows || [];
  if (!rows.length) return [];
  const columns = payload?.columns || [];
  if (Array.isArray(rows[0])) {
    return rows.map((row) => Object.fromEntries(columns.map((col, index) => [col, row[index]])));
  }
  return rows;
}

function columnsOf(payload) {
  if (payload?.columns?.length) return payload.columns;
  const rows = rowsOf(payload);
  return Object.keys(rows[0] || {});
}

function chartLayout(opts = {}) {
  const base = {
    height: opts.height || 380,
    margin: { l: 46, r: 28, t: 18, b: 38 },
    paper_bgcolor: "#ffffff",
    plot_bgcolor: "#ffffff",
    hovermode: "x unified",
    legend: { orientation: "h", y: 1.08, x: 0.5, xanchor: "center" },
    xaxis: { tickformat: opts.xTick || "", gridcolor: "rgba(0,0,0,0.08)" },
    yaxis: { tickformat: opts.yTick || "", gridcolor: opts.grid ? "rgba(0,0,0,0.08)" : "rgba(0,0,0,0.04)", zeroline: true },
    barmode: opts.barmode || "group",
  };
  if (opts.twoRows) {
    Object.assign(base, {
      grid: { rows: 2, columns: 1, pattern: "independent", roworder: "top to bottom" },
      yaxis: { domain: [0.38, 1], tickformat: ".0%", gridcolor: "rgba(0,0,0,0.08)" },
      xaxis: { anchor: "y" },
      yaxis2: { domain: [0, 0.28], tickformat: ".0%", gridcolor: "rgba(0,0,0,0.08)" },
      xaxis2: { anchor: "y2" },
    });
  }
  return base;
}

function normalize(values) {
  const first = values.find((v) => Number.isFinite(v) && v !== 0) || 1;
  return values.map((v) => (Number.isFinite(v) ? v / first : null));
}

function drawdown(values) {
  let peak = -Infinity;
  return values.map((v) => {
    if (!Number.isFinite(v)) return null;
    peak = Math.max(peak, v);
    return peak > 0 ? v / peak - 1 : 0;
  });
}

function latestByDate(rows, dateKey) {
  if (!rows.length) return [];
  const maxDate = rows.map((r) => dateOnly(r[dateKey])).filter(Boolean).sort().at(-1);
  return rows.filter((r) => dateOnly(r[dateKey]) === maxDate);
}

function groupBy(rows, keyFn) {
  return rows.reduce((acc, row) => {
    const key = keyFn(row) || "未分组";
    (acc[key] ||= []).push(row);
    return acc;
  }, {});
}

function unique(values) {
  return Array.from(new Set(values));
}

function findDateCol(rows) {
  return Object.keys(rows[0] || {}).find((k) => ["date", "日期", "trade_date", "交易日期"].includes(k)) || Object.keys(rows[0] || {})[0];
}

function dateOnly(value) {
  if (!value) return "";
  return String(value).slice(0, 10);
}

function num(value) {
  if (value === null || value === undefined || value === "") return NaN;
  const n = Number(value);
  return Number.isFinite(n) ? n : NaN;
}

function compare(a, b) {
  const na = num(a);
  const nb = num(b);
  if (Number.isFinite(na) && Number.isFinite(nb)) return na - nb;
  return String(a ?? "").localeCompare(String(b ?? ""), "zh-CN");
}

function label(value) {
  if (FACTOR_LABELS[value]) return FACTOR_LABELS[value];
  if (SCORECARD_LABELS[value]) return SCORECARD_LABELS[value];
  if (ALPHA_LABELS[value]) return ALPHA_LABELS[value];
  const text = String(value ?? "");
  if (text.endsWith("_score")) {
    const base = text.slice(0, -6);
    return SCORECARD_LABELS[base] ? `${SCORECARD_LABELS[base]}得分` : text;
  }
  return text;
}

function formatCell(value) {
  if (typeof value === "boolean") return value ? "是" : "否";
  if (typeof value === "number" && Number.isFinite(value)) return Math.abs(value) < 10 ? value.toFixed(4).replace(/0+$/, "").replace(/\.$/, "") : value.toFixed(2);
  if (value === null || value === undefined) return "";
  return value;
}

function fmtPct(value) {
  const n = num(value);
  return Number.isFinite(n) ? `${(n * 100).toFixed(2)}%` : "-";
}

function fmtNum(value) {
  const n = num(value);
  return Number.isFinite(n) ? n.toFixed(3) : "-";
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[ch]));
}

function escapeAttr(value) {
  return escapeHtml(value).replace(/"/g, "&quot;");
}
