import { animateIn, copyText, enterPage, icon, initShell } from "./common.js";

const byId = id => document.getElementById(id);
const isRecord = value => value !== null && typeof value === "object" && !Array.isArray(value);
const isProvided = value => value != null && (typeof value !== "string" || value.trim() !== "");
const omit = (record, keys) => Object.entries(record).filter(([key]) => !keys.includes(key));

const kindLabels = new Map([
  ["init", "初始化"], ["initialize", "初始化"], ["collect", "资源收录"],
  ["update", "资源更新"], ["reindex", "重建索引"],
]);
const actionLabels = new Map([
  ["copy", "复制文件"], ["write", "写入文件"], ["replace", "替换文件"], ["create", "创建文件"],
  ["mkdir", "创建目录"], ["create_dir", "创建目录"], ["move", "移动文件"], ["archive", "归档"],
  ["delete", "移除"], ["reindex", "重建索引"], ["git_init", "初始化 Git"],
]);
const metricLabels = new Map([["briefs", "简报"], ["reports", "研究报告"], ["domains", "领域"]]);
const configLabels = new Map([
  ["read_only", "只读访问"], ["port", "本地访问端口"], ["obsidian_vault", "Obsidian 库名"],
  ["auto_commit", "Git 自动提交"], ["viewer", "浏览入口"], ["git", "Git"],
]);
const reservedFields = ["plan_id", "kind", "title", "library", "summary", "current", "operations", "warnings", "conflicts", "impacts", "config"];

function node(tag, className, content) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (content !== undefined) element.textContent = content;
  return element;
}

function display(value) {
  if (value === undefined) return "未提供";
  if (value === null) return "未设置";
  if (value === "") return "空字符串";
  if (Array.isArray(value) && value.length === 0) return "暂无";
  return typeof value === "string" ? value : JSON.stringify(value, null, 2);
}

function addIcon(element, name) {
  element.insertAdjacentHTML("beforeend", icon(name));
}

function disclosure(label, content) {
  const detail = node("details", "plan-disclosure");
  const summary = node("summary", "plan-disclosure-toggle", label);
  const body = node("div", "plan-disclosure-body");
  addIcon(summary, "chevron");
  body.append(content);
  detail.append(summary, body);
  detail.addEventListener("toggle", () => {
    if (detail.open) animateIn(body, { duration: 180, distance: -4 });
  });
  return detail;
}

function fieldList(entries, config = false) {
  const list = node("dl", config ? "plan-fields plan-config-fields" : "plan-fields");
  for (const [key, value] of entries) {
    const group = node("div", "plan-field");
    const label = node("dt", "", config ? configLabels.get(key) ?? key : key);
    const field = node("dd");
    if (isRecord(value) || Array.isArray(value) && value.length) {
      const contents = node("pre", "plan-structured mono", display(value));
      field.append(config && Object.keys(value).length ? disclosure("查看配置详情", contents) : contents);
    } else if (config && (key === "read_only" || key === "auto_commit") && typeof value === "boolean") {
      field.textContent = value ? "启用" : "关闭";
    } else {
      field.textContent = display(value);
      if (typeof value === "boolean" || typeof value === "number") field.className = "mono";
    }
    group.append(label, field);
    list.append(group);
  }
  return list;
}

function appendExtra(parent, label, fields) {
  if (fields.length) parent.append(disclosure(label, fieldList(fields)));
}

function renderCurrent(current) {
  const area = byId("plan-current-content");
  area.replaceChildren();
  if (!isRecord(current) || !Object.keys(current).length) {
    area.append(node("p", "plan-empty", current == null || isRecord(current) ? "计划未单列现状。" : display(current)));
    return;
  }
  const facts = node("dl", "plan-metrics");
  for (const [key, label] of metricLabels) {
    if (!Object.hasOwn(current, key)) continue;
    const fact = node("div", "plan-metric");
    const value = current[key];
    fact.append(node("dt", "", label), node("dd", typeof value === "number" ? "metric-number" : "", display(value)));
    facts.append(fact);
  }
  if (facts.children.length) area.append(facts);
  appendExtra(area, "查看其他现状信息", omit(current, [...metricLabels.keys()]));
}

function pathBlock(label, value, className) {
  const path = node("dl", className);
  const desc = node("dd");
  desc.append(node("code", "mono", isProvided(value) ? display(value) : "未提供"));
  path.append(node("dt", "", label), desc);
  return path;
}

function operationRoute(operation) {
  // 核对页计划以 path → destination 表达跨路径；生成器也可用 source → path。
  const hasDestination = isProvided(operation.destination);
  const source = operation.source ?? (hasDestination ? operation.path : undefined);
  const target = hasDestination ? operation.destination : operation.path;
  const route = node("div", "operation-route");
  if (isProvided(source)) {
    const arrow = node("span", "route-arrow");
    addIcon(arrow, "arrow");
    route.append(pathBlock("来源", source, "operation-source"), arrow);
  } else {
    route.classList.add("is-single");
  }
  route.append(pathBlock("目标", target, "operation-target"));
  return route;
}

function renderOperations(operations) {
  const area = byId("plan-operation-content");
  const rows = Array.isArray(operations) ? operations : [];
  const total = rows.length;
  const count = `${total} 项拟调整`;
  byId("plan-operation-count").textContent = total ? `${total} 项 · 按拟执行顺序` : count;
  byId("plan-cover-count").textContent = count;
  byId("plan-outline-count").textContent = count;
  area.replaceChildren();
  if (!total) {
    area.append(node("p", "plan-empty", "计划未列出拟调整事项。"));
    if (operations != null && !Array.isArray(operations)) {
      area.append(disclosure("查看计划中记录的调整内容", node("pre", "plan-structured mono", display(operations))));
    }
    return;
  }

  const list = node("ol", "plan-operations");
  list.setAttribute("role", "list");
  rows.forEach((raw, index) => {
    const operation = isRecord(raw) ? raw : { reason: raw };
    const row = node("li", "operation-row");
    const label = node("div", "operation-label");
    const action = actionLabels.get(operation.action) ?? (isProvided(operation.action) ? display(operation.action) : "");
    const title = isProvided(operation.title) ? display(operation.title) : action || "调整事项";
    label.append(node("h3", "", title));
    if (action && action !== title) label.append(node("p", "operation-verb", action));

    const info = node("div", "operation-info");
    info.append(operationRoute(operation), node("p", "operation-reason", isProvided(operation.reason) ? display(operation.reason) : "调整原因未提供。"));
    const used = ["action", "title", "reason", "source", "path", "destination"];
    // 如果三种路径都存在，保留未用作来源或目标的 path 字段。
    if (isProvided(operation.source) && isProvided(operation.destination) && operation.path !== operation.source && operation.path !== operation.destination) used.splice(used.indexOf("path"), 1);
    appendExtra(info, "查看操作详情", omit(operation, used));

    const number = node("span", "mono operation-number", String(index + 1).padStart(2, "0"));
    number.setAttribute("aria-hidden", "true");
    row.append(number, label, info);
    list.append(row);
  });
  area.append(list);
}

function renderImpact(plan) {
  const area = byId("plan-impact-content");
  area.replaceChildren();
  for (const [key, label] of [["conflicts", "冲突"], ["warnings", "警告"], ["impacts", "影响范围"]]) {
    const value = plan[key];
    const entries = Array.isArray(value) ? value : value == null ? [] : [value];
    if (!entries.length) continue;
    const group = node("div", key === "conflicts" ? "impact-group notice warning" : "impact-group");
    const list = node("ul");
    list.setAttribute("role", "list");
    for (const raw of entries) {
      const entry = isRecord(raw) ? raw : { message: raw };
      const messageKey = ["message", "reason", "summary"].find(key => isProvided(entry[key]));
      const item = node("li");
      item.append(node("p", "", messageKey ? display(entry[messageKey]) : "说明未提供。"));
      if (isProvided(entry.path)) item.append(node("code", "mono impact-path", display(entry.path)));
      appendExtra(item, "查看范围与附加信息", omit(entry, [messageKey, "path"]));
      list.append(item);
    }
    group.append(node("h3", "", label), list);
    area.append(group);
  }
  if (!area.children.length) area.append(node("p", "plan-empty", "计划未列出冲突、警告或影响说明。"));
}

function renderConfig(config) {
  const area = byId("plan-config-content");
  area.replaceChildren();
  if (config == null || isRecord(config) && !Object.keys(config).length) {
    area.append(node("p", "plan-empty", "计划未提供配置内容。"));
  } else if (isRecord(config)) {
    area.append(fieldList(Object.entries(config), true));
  } else {
    area.append(node("pre", "plan-structured mono", display(config)));
  }
}

initShell("plan");
byId("plan-readonly").insertAdjacentHTML("afterbegin", icon("lock"));
byId("copy-plan").insertAdjacentHTML("afterbegin", icon("copy"));
addIcon(byId("plan-outline-toggle").querySelector(".plan-outline-meta"), "chevron");

const layout = byId("plan-layout");
const loading = byId("plan-loading");
const error = byId("plan-error");
const retry = byId("retry-plan");
const outline = byId("plan-outline");
const nav = outline.querySelector("nav");
const links = [...nav.querySelectorAll("a")];
const sections = new Map(links.map(link => [link.hash, byId(link.hash.slice(1))]));
const narrow = matchMedia("(max-width: 760px)");
let planId = null;

function markSection(hash) {
  for (const link of links) {
    if (link.hash === hash) link.setAttribute("aria-current", "location");
    else link.removeAttribute("aria-current");
  }
}

function syncOutline() { outline.open = !narrow.matches; }
syncOutline();
narrow.addEventListener("change", syncOutline);
outline.addEventListener("toggle", () => {
  if (narrow.matches && outline.open) animateIn(nav, { duration: 180, distance: -4 });
});
outline.addEventListener("keydown", event => {
  if (event.key === "Escape" && narrow.matches && outline.open) {
    event.preventDefault();
    outline.open = false;
    byId("plan-outline-toggle").focus();
  }
});
for (const link of links) {
  addIcon(link, "arrow");
  link.addEventListener("click", () => {
    markSection(link.hash);
    if (narrow.matches) outline.open = false;
  });
}
window.addEventListener("hashchange", () => {
  if (sections.has(location.hash)) markSection(location.hash);
});

let pendingScroll = false;
window.addEventListener("scroll", () => {
  if (pendingScroll || layout.hidden) return;
  pendingScroll = true;
  requestAnimationFrame(() => {
    pendingScroll = false;
    let active = "#plan-current";
    for (const [hash, section] of sections) {
      if (section.getBoundingClientRect().top <= 72) active = hash;
    }
    if (scrollY > 0 && scrollY + innerHeight >= document.documentElement.scrollHeight - 2) {
      const anchored = sections.get(location.hash)?.getBoundingClientRect().top;
      active = anchored >= 0 && anchored < innerHeight ? location.hash : "#plan-config";
    }
    markSection(active);
  });
}, { passive: true });

byId("copy-plan").addEventListener("click", async () => {
  if (planId === null) return;
  const status = byId("plan-copy-status");
  status.textContent = "";
  await copyText(planId, status);
});

function renderPlan(plan) {
  const title = isProvided(plan.title) ? display(plan.title) : "资料库计划核对";
  document.title = `${title} · Resource Atlas`;
  byId("plan-title").textContent = title;
  byId("plan-kind").textContent = kindLabels.get(plan.kind) ?? display(plan.kind);
  byId("plan-kind").hidden = !isProvided(plan.kind);
  byId("plan-summary").textContent = isProvided(plan.summary) ? display(plan.summary) : "计划未提供摘要。";
  byId("plan-summary").hidden = false;
  byId("plan-library").textContent = isProvided(plan.library) ? display(plan.library) : "未提供";
  planId = isProvided(plan.plan_id) ? display(plan.plan_id) : null;
  byId("plan-id").textContent = planId ?? "未提供";
  byId("copy-plan").hidden = planId === null;
  document.querySelector(".plan-confirm-note").hidden = planId === null;
  byId("plan-copy-status").textContent = "";

  renderCurrent(plan.current);
  renderOperations(plan.operations);
  renderImpact(plan);
  renderConfig(plan.config);
  const extra = omit(plan, reservedFields);
  const supplement = byId("plan-supplement");
  supplement.replaceChildren();
  supplement.hidden = !extra.length;
  appendExtra(supplement, "查看其他计划信息", extra);
}

async function loadPlan(fromRetry = false) {
  retry.disabled = true;
  error.hidden = true;
  loading.hidden = false;
  try {
    const response = await fetch("./plan-data.json", { cache: "no-cache" });
    if (!response.ok) throw new Error("读取计划失败");
    const plan = await response.json();
    if (!isRecord(plan)) throw new TypeError("计划内容应为对象");
    renderPlan(plan);
    layout.hidden = false;
    enterPage();
    const anchor = sections.get(location.hash);
    if (anchor) {
      markSection(location.hash);
      requestAnimationFrame(() => anchor.scrollIntoView({ behavior: "instant" }));
    } else if (fromRetry) {
      byId("main").focus({ preventScroll: true });
    }
  } catch {
    retry.disabled = false;
    error.hidden = false;
    if (fromRetry) retry.focus();
  } finally {
    loading.hidden = true;
  }
}

retry.addEventListener("click", () => loadPlan(true));
loadPlan();
