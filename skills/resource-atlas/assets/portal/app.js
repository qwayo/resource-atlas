import { createFavoriteState } from "./favorite-state.mjs";

const $ = id => document.getElementById(id);
const controls = [$("search"), $("favorite-filter")];
const { initTheme, createChoice, syncChoice, animateIn, enterPage, copyText } = window.AtlasUI;
const article = $("markdown-content");
const rows = $("resource-list");
const documentTabs = document.querySelectorAll("[data-doc]");
const collator = new Intl.Collator("zh-CN", { numeric: true });
const defaultFilters = { domain: "", type: "", q: "", fav: false, page: 1 };
const statusLabels = { complete: "", partial: "待补充", unprocessed: "未处理" };

let catalog;
let filters = { ...defaultFilters };
let visibleRows = new Map();
let reader;
let routeStamp;
let loadingCatalog = false;
let catalogLoad = 0;
let typeChoice;
let trashMode;
let trashReading;
let trashPending = false;
let deleting;
let noticeReturn;
const trashDates = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" });
const gitLabels = {
  committed: "已在本地提交", failed: "提交失败，可重试", unchanged: "没有需要提交的变更",
  disabled: "未启用自动提交", skipped: "未提交", not_started: "尚未提交", pending: "尚未提交",
};
const favorites = createFavoriteState({
  readCatalog: async () => indexCatalog(await readJSON("/api/catalog", undefined, "请确认资料库服务仍在运行，再重试。")),
  onReconcile: () => syncFavoriteViews(true),
  writeFavorite: async value => {
    const response = await fetch("/api/favorite", {
      method: "POST", headers: { "Content-Type": "application/json", "X-Atlas-Request": "favorite" },
      body: JSON.stringify(value),
    });
    const result = await response.json().catch(() => null);
    if (!response.ok) throw new Error(result?.message || "收藏保存未完成，请重试。");
    return result;
  },
});

history.scrollRestoration = "manual";

function icon(name) {
  const template = document.createElement("template");
  template.innerHTML = window.AtlasUI.icon(name);
  return template.content.firstElementChild;
}

function fillIcons(parent) {
  for (const holder of parent.querySelectorAll("[data-icon]")) holder.replaceChildren(icon(holder.dataset.icon));
}
fillIcons(document);
initTheme($("theme-control"));

function span(text, className) {
  const node = document.createElement("span");
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

function setTypeLabels(parent, types) {
  parent.replaceChildren(...types.map(type => span(type, "type-label")));
}

function primaryDocument(resource) {
  return resource.documents.report ? "report" : "brief";
}

function documentKind(resource, requested) {
  if (requested === "brief") return "brief";
  return primaryDocument(resource);
}

function resourceStatus(resource) {
  return Object.hasOwn(statusLabels, resource.status) ? statusLabels[resource.status] : "处理状态未知";
}

function normalized(value) {
  return value.normalize("NFKC").toLocaleLowerCase("zh-CN");
}

function isTextList(value) {
  return Array.isArray(value) && value.every(item => typeof item === "string");
}

function indexCatalog(data) {
  if (data?.schema_version !== 1 || typeof data.name !== "string" || !isTextList(data.domains)
      || !isTextList(data.types) || !Array.isArray(data.resources)
      || !Number.isInteger(data.page_size) || data.page_size < 1) {
    throw new Error("目录格式有误。请用 reindex-plan --catalog-only 检查入口。");
  }
  const byId = new Map();
  const byDocument = new Map();
  const domainCounts = new Map();
  const resources = data.resources.map(resource => {
    const { id, title, summary, domain, types, tags, updated, documents } = resource;
    if (![id, title, summary, domain, updated, documents?.brief].every(value => typeof value === "string")
        || !isTextList(types) || !isTextList(tags)) {
      throw new Error("资源目录有一项无法读取。请用 reindex-plan --catalog-only 检查入口。");
    }
    byId.set(id, resource);
    byDocument.set(documents.brief, { resource, kind: "brief" });
    if (documents.report) byDocument.set(documents.report, { resource, kind: "report" });
    domainCounts.set(domain, (domainCounts.get(domain) ?? 0) + 1);
    return { resource, searchable: normalized([title, summary, ...types, ...tags].join(" ")) };
  });
  resources.sort(({ resource: a }, { resource: b }) =>
    b.updated.localeCompare(a.updated) || collator.compare(a.title, b.title) || collator.compare(a.id, b.id)
  );
  return { ...data, resources, byId, byDocument, domainCounts };
}

function readFilters() {
  const query = new URLSearchParams(location.search);
  const domain = query.get("domain");
  const type = query.get("type");
  const page = Number(query.get("page"));
  return {
    domain: domain ?? "",
    type: type ?? "",
    q: query.get("q") ?? "",
    fav: query.get("fav") === "1",
    page: Number.isSafeInteger(page) && page >= 1 ? page : 1,
  };
}

function libraryURL() {
  const url = new URL(location.pathname, location.origin);
  if (filters.domain) url.searchParams.set("domain", filters.domain);
  if (filters.type) url.searchParams.set("type", filters.type);
  if (filters.q) url.searchParams.set("q", filters.q);
  if (filters.fav) url.searchParams.set("fav", "1");
  if (filters.page > 1) url.searchParams.set("page", String(filters.page));
  return url;
}

function readerURL(resource, kind, section) {
  const url = libraryURL();
  const anchor = new URLSearchParams({ resource: resource.id, doc: kind });
  if (section) anchor.set("section", section);
  url.hash = anchor.toString();
  return url;
}

function syncFilterControls() {
  if ($("search").value !== filters.q) $("search").value = filters.q;
  if (typeChoice) syncChoice(typeChoice, filters.type);
  $("favorite-filter").setAttribute("aria-pressed", String(filters.fav));
  $("favorite-filter").title = filters.fav ? "关闭收藏筛选" : "只显示已收藏资源";
  $("clear-search").hidden = !filters.q;
  $("clear-filters").hidden = !(filters.domain || filters.type || filters.q);
  for (const button of document.querySelectorAll(".domain-button")) {
    const active = button.dataset.domain === filters.domain;
    button.classList.toggle("is-active", active);
    button.setAttribute("aria-pressed", String(active));
  }
  document.querySelectorAll("[data-library-link]").forEach(link => { link.href = libraryURL(); });
  requestAnimationFrame(positionDomainIndicator);
}

function positionDomainIndicator() {
  const indicator = $("domain-indicator");
  if (!indicator) return;
  const current = $("domain-buttons").querySelector('[aria-pressed="true"]');
  indicator.style.opacity = current ? "1" : "0";
  if (current) {
    indicator.style.height = current.offsetHeight + "px";
    indicator.style.transform = `translateY(${current.offsetTop}px)`;
  }
}

function hasFilters() {
  return Boolean(filters.domain || filters.type || filters.q || filters.fav);
}

function matchResources() {
  const terms = normalized(filters.q).split(/\s+/).filter(Boolean);
  return catalog.resources.filter(({ resource, searchable }) =>
    (!filters.domain || resource.domain === filters.domain)
    && (!filters.type || resource.types.includes(filters.type))
    && (!filters.fav || favorites.get(resource).value)
    && terms.every(term => searchable.includes(term))
  );
}

function createResourceRow(resource, index) {
  const row = $("resource-template").content.firstElementChild.cloneNode(true);
  const kind = primaryDocument(resource);
  const status = resourceStatus(resource);
  row.querySelector(".resource-link").href = readerURL(resource, kind);
  row.dataset.resourceId = resource.id;
  row.querySelector(".row-number").textContent = String(index + 1).padStart(2, "0");
  const title = row.querySelector(".resource-title");
  title.querySelector("a").textContent = resource.title || "未命名资源";
  if (/^[\x20-\x7e]+$/.test(resource.title)) title.lang = "en";
  row.querySelector(".resource-summary").textContent = resource.summary || "摘要待补充";
  const favorite = row.querySelector(".resource-favorite");
  syncFavoriteButton(favorite, resource);
  row.querySelector(".resource-delete").setAttribute("aria-label", `删除 ${resource.title}`);
  const feedback = row.querySelector(".favorite-feedback");
  feedback.textContent = favorites.get(resource).error;
  feedback.hidden = !feedback.textContent;
  setTypeLabels(row.querySelector(".resource-types"), resource.types);
  row.querySelector(".resource-domain").textContent = resource.domain;
  row.querySelector(".resource-document").textContent = kind === "report" ? "研究报告" : "简报";
  const mobileStatus = row.querySelector(".resource-mobile-status");
  mobileStatus.textContent = status;
  mobileStatus.hidden = !status;
  const date = row.querySelector("time");
  date.hidden = !/^\d{4}-\d{2}-\d{2}$/.test(resource.updated);
  if (!date.hidden) {
    date.dateTime = resource.updated;
    date.title = resource.updated;
    date.textContent = resource.updated.slice(5).replace("-", " / ");
  }
  row.querySelector(".resource-unknown-date").hidden = !date.hidden;
  fillIcons(row);
  return row;
}

function syncFavoriteButton(button, resource) {
  const { pending, selected, value, retry } = favorites.get(resource);
  button.dataset.favoriteId = resource.id;
  button.disabled = pending;
  button.setAttribute("aria-busy", String(pending));
  button.setAttribute("aria-pressed", String(selected));
  button.classList.toggle("saved", selected);
  button.classList.toggle("unsaved", !selected);
  const label = pending ? "正在保存收藏" : retry ? "重试保存收藏" : value ? "取消收藏" : "收藏";
  button.setAttribute("aria-label", `${label}：${resource.title}`);
  button.title = label;
  const text = button.querySelector(".favorite-label");
  if (text) text.textContent = pending ? "保存中…" : retry ? "重试保存" : value ? "已收藏" : "收藏";
}

function syncFavorite(resource) {
  for (const button of document.querySelectorAll("[data-favorite-id]")) {
    if (button.dataset.favoriteId === resource.id) syncFavoriteButton(button, resource);
  }
  const error = favorites.get(resource).error;
  const row = visibleRows.get(resource.id)?.closest(".resource-row");
  const feedback = row?.querySelector(".favorite-feedback");
  if (feedback) { feedback.textContent = error; feedback.hidden = !error; }
  if (reader?.resource.id === resource.id) {
    $("reader-favorite-feedback").textContent = error;
    $("reader-favorite-feedback").hidden = !error;
  }
}

function syncFavoriteViews(refreshList) {
  for (const id of visibleRows.keys()) {
    const resource = catalog?.byId.get(id);
    if (resource) syncFavorite(resource);
  }
  if (reader) syncFavorite(reader.resource);
  if (!catalog || !refreshList || !filters.fav || $("main").dataset.view !== "library") return;
  const active = document.activeElement;
  const focusId = active?.closest(".resource-row")?.dataset.resourceId;
  const focusSelector = active?.matches(".resource-link") ? ".resource-link"
    : active?.matches(".resource-delete") ? ".resource-delete" : ".favorite-toggle";
  const index = [...visibleRows.keys()].indexOf(focusId);
  const scrollY = window.scrollY;
  renderLibrary(false);
  window.scrollTo({ top: scrollY, behavior: "instant" });
  if (focusId) {
    const nextRow = visibleRows.get(focusId) ?? [...visibleRows.values()][Math.min(index, visibleRows.size - 1)];
    (nextRow?.closest(".resource-row").querySelector(focusSelector) ?? $("favorite-filter")).focus({ preventScroll: true });
  }
}

async function toggleFavorite(identifier) {
  const resource = catalog?.byId.get(identifier);
  if (!resource || favorites.get(resource).pending) return;
  const hadFocus = document.activeElement?.dataset.favoriteId === identifier;
  const saving = favorites.toggle(resource);
  syncFavorite(resource);
  const result = await saving;
  if (result.saved) {
    $("favorite-status").textContent = `${resource.title}：${result.fav ? "已收藏" : "已取消收藏"}`;
  }
  const restoreFocus = hadFocus && (document.activeElement === document.body
    || document.activeElement?.dataset.favoriteId === identifier);
  syncFavorite(resource);
  if (restoreFocus) {
    const button = $("main").dataset.view === "reader"
      ? (reader?.resource.id === identifier ? $("reader-favorite") : null)
      : visibleRows.get(identifier)?.closest(".resource-row").querySelector(".favorite-toggle");
    button?.focus({ preventScroll: true });
  }
  syncFavoriteViews(result.saved);
}

function showLibrary() {
  reader?.controller.abort();
  reader = null;
  showView("library");
}

function showView(view) {
  const isTrash = view === "trash";
  if (!isTrash) trashReading?.abort();
  $("main").dataset.view = view;
  $("site-header").dataset.view = view;
  for (const name of ["library", "reader", "trash"]) $(name + "-view").hidden = name !== view;
  $("library-search").hidden = isTrash;
  $("library-nav").toggleAttribute("aria-current", !isTrash);
  $("trash-nav").toggleAttribute("aria-current", isTrash);
  $(isTrash ? "trash-nav" : "library-nav").setAttribute("aria-current", "page");
}

function renderLibrary(restore) {
  showLibrary();
  $("list-footer").hidden = false;
  syncFilterControls();
  $("page-title").textContent = filters.domain || "全部资源";
  document.title = (filters.domain || "资料库") + " · Resource Atlas";

  const matches = matchResources();
  const pages = Math.max(1, Math.ceil(matches.length / catalog.page_size));
  const page = Math.min(filters.page, pages);
  if (filters.page !== page || new URLSearchParams(location.hash.slice(1)).has("resource")) {
    filters.page = page;
    history.replaceState(history.state, "", libraryURL());
    routeStamp = location.href;
  }
  const first = (page - 1) * catalog.page_size;
  const displayed = matches.slice(first, first + catalog.page_size);
  const total = catalog.resources.length;
  const filtered = hasFilters();
  $("results-count").textContent = `${filters.domain || "全部资源"} · ${matches.length}${filtered ? ` / ${total}` : ""}`;
  $("active-filter-note").textContent = [filters.type, filters.fav ? "仅收藏" : "", filters.q ? `关键词「${filters.q}」` : ""]
    .filter(Boolean).join(" · ");
  rows.dataset.count = String(matches.length);
  const fragment = document.createDocumentFragment();
  visibleRows = new Map();
  for (const [index, { resource }] of displayed.entries()) {
    const row = createResourceRow(resource, first + index);
    visibleRows.set(resource.id, row.querySelector(".resource-link"));
    const item = document.createElement("li");
    item.append(row);
    fragment.append(item);
  }
  rows.replaceChildren(fragment);
  rows.dataset.ready = "true";
  rows.hidden = matches.length === 0;
  $("pagination").hidden = matches.length === 0;
  $("previous-page").disabled = page <= 1;
  $("next-page").disabled = page >= pages;
  $("page-range").textContent = `显示 ${first + 1}–${Math.min(first + catalog.page_size, matches.length)} / ${matches.length} 条资源`;
  $("no-results").hidden = matches.length !== 0;
  $("no-results-title").textContent = filtered ? "没有找到匹配的资源" : "资料库暂无资源";
  $("no-results-detail").textContent = filtered ? "换个关键词，或清除当前筛选再看看。" : "通过 Resource Atlas 收录资料后，重新读取目录。";
  $("reset-empty").textContent = filtered ? "清除筛选" : "重新读取";
  if (restore) {
    const { scrollY = 0, returnId } = history.state ?? {};
    requestAnimationFrame(() => {
      if ($("main").dataset.view !== "library") return;
      window.scrollTo({ top: scrollY, behavior: "instant" });
      (visibleRows.get(returnId) ?? $("results-count")).focus({ preventScroll: true });
    });
  } else animateIn(rows);
  enterPage();
}

function updateFilters(patch, { scroll = false, refocus = false } = {}) {
  if (!catalog) return;
  filters = { ...filters, page: 1, ...patch };
  history.replaceState({}, "", libraryURL());
  routeStamp = location.href;
  renderLibrary(false);
  if (scroll) window.scrollTo(0, 0);
  if (refocus) $("results-count").focus({ preventScroll: true });
}

function clearFilters() {
  updateFilters(defaultFilters, { scroll: true });
  $("search").focus({ preventScroll: true });
}

function fileURL(path) {
  return "/files/" + path.split("/").map(encodeURIComponent).join("/");
}

function changeRoute(url, returnId) {
  if ($("main").dataset.view === "library") {
    history.replaceState({ scrollY: window.scrollY, returnId }, "", location.href);
    history.pushState({ fromLibrary: true }, "", url);
  } else {
    history.replaceState(history.state, "", url);
  }
  renderRoute({ smooth: true });
}

async function readJSON(url, signal, fallback) {
  let response;
  try {
    response = await fetch(url, { signal, cache: "no-store" });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error(fallback);
  }
  const value = await response.json().catch(() => null);
  if (!response.ok || !value) throw new Error(value?.message || fallback);
  return value;
}

async function writeTrash(action, id) {
  const fallback = "操作结果尚未确认，请确认资料库服务仍在运行后重试。";
  let response;
  try {
    response = await fetch("/api/trash/" + action, {
      method: "POST", headers: { "Content-Type": "application/json", "X-Atlas-Request": "trash" },
      body: JSON.stringify({ id }),
    });
  } catch {
    throw new Error(fallback);
  }
  const value = await response.json().catch(() => null);
  if (!response.ok || !value || typeof value.task_id !== "string") throw new Error(value?.message || fallback);
  return value;
}

function gitResult(git) {
  const label = Object.hasOwn(gitLabels, git?.status) ? gitLabels[git.status] : "状态待确认";
  return git?.status === "committed" && git.commit ? `${label} ${git.commit.slice(0, 12)}` : label;
}

function trashNotice(message, { error = false, log = false, focus } = {}) {
  $("trash-notice-text").classList.toggle("trash-error", error);
  $("trash-notice-log").hidden = !log || (trashMode === "log" && $("main").dataset.view === "trash");
  $("trash-notice").hidden = false;
  $("trash-notice-text").textContent = message;
  noticeReturn = focus;
}

function openDelete(resource, button) {
  if (trashPending) return;
  deleting = { resource, button, row: [...visibleRows.keys()].indexOf(resource.id) };
  $("delete-resource").textContent = resource.title;
  $("delete-error").hidden = true;
  $("delete-dialog").showModal();
}

function closeDelete(restoreFocus = false) {
  const button = deleting?.button;
  deleting = null;
  $("delete-dialog").close();
  if (restoreFocus && button?.isConnected) button.focus({ preventScroll: true });
}

function setDeletePending(pending) {
  trashPending = pending;
  $("delete-form").setAttribute("aria-busy", String(pending));
  for (const id of ["confirm-delete", "cancel-delete"]) $(id).setAttribute("aria-disabled", String(pending));
  $("confirm-delete").textContent = pending ? "正在移入…" : "移入回收站";
}

async function confirmDelete(event) {
  event.preventDefault();
  if (!deleting || trashPending) return;
  const { resource, row } = deleting;
  const oldScroll = window.scrollY;
  $("delete-error").hidden = true;
  setDeletePending(true);
  try {
    const result = await writeTrash("move", resource.id);
    const updated = await loadCatalog(false, { force: true });
    closeDelete();
    const sameView = $("main").dataset.view === "library";
    const list = [...visibleRows.values()];
    const target = sameView && (list[Math.min(row, list.length - 1)] ?? $("results-count"));
    if (target) {
      window.scrollTo({ top: oldScroll, behavior: "instant" });
      target.focus({ preventScroll: true });
    }
    const refreshWarning = updated ? "" : " 资料目录暂未同步，请重新读取。";
    trashNotice(`「${resource.title}」已移入回收站。Git ${gitResult(result.git)}。${refreshWarning}`,
      { error: result.git?.status === "failed" || !updated, log: true, focus: target });
  } catch (error) {
    $("delete-error").textContent = error.message;
    $("delete-error").hidden = false;
  } finally {
    setDeletePending(false);
  }
}

function trashDate(value) {
  const time = document.createElement("time");
  const date = new Date(value);
  if (typeof value === "string" && Number.isFinite(date.valueOf())) {
    time.dateTime = value;
    time.title = value;
    time.textContent = trashDates.format(date);
  } else time.textContent = "时间未知";
  return time;
}

function trashField(list, label, value, className) {
  const field = document.createElement("div");
  if (className) field.className = className;
  const term = document.createElement("dt");
  term.textContent = label;
  const data = document.createElement("dd");
  data.append(value);
  field.append(term, data);
  list.append(field);
}

function trashRow(item, isLog) {
  const row = document.createElement("li");
  row.className = "trash-row";
  const title = document.createElement("h2");
  title.textContent = item.title;
  const meta = document.createElement("dl");
  meta.className = "trash-meta";
  const path = document.createElement("code");
  path.textContent = item.path;
  trashField(meta, "原路径", path, "trash-path");
  if (isLog) {
    const action = item.kind === "restore" ? "恢复" : "移入回收站";
    const outcome = item.outcome === "success" ? "已完成" : item.outcome === "partial" ? "部分完成" : "未完成";
    trashField(meta, "档案操作", action + " · " + outcome);
    trashField(meta, "操作时间", trashDate(item.time));
    trashField(meta, "Git", gitResult(item.git));
    if (typeof item.message === "string" && item.message) {
      trashField(meta, "操作说明", item.message);
    }
    if (item.git?.status === "failed" && typeof item.git.message === "string" && item.git.message) {
      trashField(meta, "提交失败原因", item.git.message);
    }
  } else {
    trashField(meta, "移入时间", trashDate(item.deleted_at));
    trashField(meta, "到期时间", trashDate(item.expires_at));
    trashField(meta, "恢复期限", item.expired ? "已到期" : `剩余 ${item.days_remaining} 天`);
  }
  row.append(title, meta);
  if (isLog ? item.git?.status === "failed" : !item.expired) {
    const button = document.createElement("button");
    button.className = "button";
    button.type = "button";
    button.textContent = isLog ? "重试提交" : "恢复";
    button.dataset.trashId = isLog ? item.task_id : item.entry_id;
    button.setAttribute("aria-label", `${button.textContent} ${item.title}`);
    button.addEventListener("click", () => actOnTrash(isLog ? "retry" : "restore", item, button));
    row.append(button);
  }
  return row;
}

async function loadTrash(focused) {
  trashReading?.abort();
  const reading = new AbortController();
  trashReading = reading;
  const isLog = trashMode === "log";
  const entries = $("trash-list");
  $("trash-error").hidden = true;
  $("trash-summary").textContent = "正在读取…";
  entries.setAttribute("aria-busy", "true");
  try {
    const value = await readJSON("/api/trash", reading.signal, "暂时无法读取回收站。");
    if (reading.signal.aborted) return;
    const items = isLog ? value.operations : value.entries;
    if (!Array.isArray(items)) throw new Error("回收站响应格式有误，请重新读取。");
    const ownsFocus = focused && document.activeElement === focused;
    const previousId = document.activeElement?.dataset.trashId;
    const hadRowFocus = Boolean(previousId && entries.contains(document.activeElement));
    entries.replaceChildren(...items.map(item => trashRow(item, isLog)));
    $("trash-summary").textContent = items.length ? `${items.length} ${isLog ? "条操作记录" : "项回收条目"}`
      : isLog ? "暂无操作记录" : "回收站为空";
    if (ownsFocus || hadRowFocus) {
      const same = [...entries.querySelectorAll("[data-trash-id]")].find(button => button.dataset.trashId === previousId);
      (same ?? $("trash-title")).focus({ preventScroll: true });
    }
  } catch (error) {
    if (reading.signal.aborted) return;
    $("trash-summary").textContent = "";
    $("trash-error").textContent = error.message;
    $("trash-error").hidden = false;
  } finally {
    if (!reading.signal.aborted) entries.setAttribute("aria-busy", "false");
  }
}

async function actOnTrash(action, item, button) {
  if (trashPending) return;
  trashPending = true;
  button.setAttribute("aria-disabled", "true");
  const retry = action === "retry";
  button.textContent = retry ? "正在重试…" : "正在恢复…";
  try {
    const result = await writeTrash(action, retry ? item.task_id : item.entry_id);
    const updated = retry || await loadCatalog(false, { force: true });
    const refreshWarning = updated ? "" : " 资料目录暂未同步，请重新读取。";
    const message = retry ? `「${item.title}」的 Git ${gitResult(result.git)}。`
      : `「${item.title}」已恢复到原位置。Git ${gitResult(result.git)}。${refreshWarning}`;
    trashNotice(message, { error: result.git?.status === "failed" || !updated, log: !retry, focus: $("trash-title") });
    if ($("main").dataset.view === "trash") await loadTrash(button);
  } catch (error) {
    trashNotice(error.message, { error: true, focus: button });
  } finally {
    trashPending = false;
    button.removeAttribute("aria-disabled");
    button.textContent = retry ? "重试提交" : "恢复";
  }
}

function showTrash(mode) {
  const initial = $("main").dataset.view !== "trash";
  reader?.controller.abort();
  reader = null;
  showView("trash");
  trashMode = mode;
  const isLog = mode === "log";
  $("trash-title").textContent = isLog ? "操作记录" : "回收站";
  $("trash-entries-link").removeAttribute("aria-current");
  $("trash-log-link").removeAttribute("aria-current");
  $(isLog ? "trash-log-link" : "trash-entries-link").setAttribute("aria-current", "page");
  $("trash-list").replaceChildren();
  $("trash-notice").hidden = true;
  document.title = `${isLog ? "回收站操作记录" : "回收站"} · Resource Atlas`;
  if (initial) {
    window.scrollTo({ top: 0, behavior: "instant" });
    $("trash-title").focus({ preventScroll: true });
  }
  loadTrash();
}

function displayOutline(entries, resource, kind, duplicateTitle) {
  const links = [];
  for (const { id, label, depth } of entries) {
    if (id === duplicateTitle) continue;
    const anchor = document.createElement("a");
    anchor.href = readerURL(resource, kind, id);
    anchor.dataset.readerLink = "";
    anchor.dataset.depth = String(depth);
    anchor.append(span(String(links.length + 1).padStart(2, "0"), "mono"), span(label));
    links.push(anchor);
  }
  $("document-outline").replaceChildren(...links);
  const indicator = span("", "outline-indicator");
  indicator.id = "outline-indicator";
  indicator.setAttribute("aria-hidden", "true");
  $("document-outline").prepend(indicator);
  $("reading-outline").hidden = links.length === 0;
  $("outline-empty").hidden = links.length !== 0;
  $("outline-count").textContent = String(links.length).padStart(2, "0");
}

function prepareMarkdown(result, resource, kind) {
  if (typeof result.html !== "string" || !Array.isArray(result.headings)) throw new Error("文档内容暂时无法显示。");
  // 同源服务用禁用源 HTML 的 Markdown 解析器生成此片段，并限制链接与图像。
  article.innerHTML = result.html;
  const heading = article.firstElementChild;
  const duplicateTitle = heading?.tagName === "H1" && heading.textContent.trim() === resource.title ? heading.id : null;
  if (duplicateTitle) heading.hidden = true;
  const firstParagraph = duplicateTitle ? heading.nextElementSibling : heading;
  if (kind === "brief" && firstParagraph?.tagName === "P" && firstParagraph.textContent.trim() === resource.summary.trim()) firstParagraph.hidden = true;
  for (const table of article.querySelectorAll("table")) {
    const wrapper = document.createElement("div");
    wrapper.className = "markdown-table";
    wrapper.tabIndex = 0;
    wrapper.setAttribute("role", "region");
    wrapper.setAttribute("aria-label", "表格");
    table.before(wrapper);
    wrapper.append(table);
  }
  for (const block of article.querySelectorAll("pre")) {
    block.tabIndex = 0;
    block.setAttribute("aria-label", "代码块");
  }
  for (const link of article.querySelectorAll("a[href]")) {
    const href = link.getAttribute("href");
    if (!href.startsWith("#") && !href.startsWith("/files/")) continue;
    const target = new URL(href, location.origin);
    const section = decodeURIComponent(target.hash.slice(1));
    const destination = href.startsWith("#") ? { resource, kind }
      : catalog.byDocument.get(decodeURIComponent(target.pathname.slice("/files/".length)));
    if (destination) {
      link.href = readerURL(destination.resource, destination.kind, section);
      link.dataset.readerLink = "";
    }
  }
  displayOutline(result.headings, resource, kind, duplicateTitle);
}

function positionOutlineIndicator() {
  const indicator = $("outline-indicator");
  const active = $("document-outline").querySelector('[aria-current="location"]');
  if (!indicator) return;
  indicator.hidden = !active;
  if (active) {
    indicator.style.height = active.offsetHeight + "px";
    indicator.style.transform = `translateY(${active.offsetTop}px)`;
  }
}

function scrollToSection(section, { smooth = false } = {}) {
  const selected = section || $("document-outline").querySelector("a")?.href;
  const selectedId = section || (selected && new URLSearchParams(new URL(selected).hash.slice(1)).get("section"));
  $("document-outline").querySelectorAll("a").forEach(link => {
    if (new URLSearchParams(new URL(link.href).hash.slice(1)).get("section") === selectedId) link.setAttribute("aria-current", "location");
    else link.removeAttribute("aria-current");
  });
  positionOutlineIndicator();
  if (!section) return;
  requestAnimationFrame(() => {
    if (reader?.section !== section) return;
    const target = document.getElementById(section);
    if (!target || !article.contains(target)) return;
    const behavior = smooth && !matchMedia("(prefers-reduced-motion: reduce)").matches ? "smooth" : "instant";
    if (target.hidden) window.scrollTo({ top: 0, behavior });
    else {
      target.tabIndex = -1;
      target.focus({ preventScroll: true });
      target.scrollIntoView({ block: "start", behavior });
      if (smooth) animateIn(target, { distance: 3, duration: 220 });
    }
  });
}

function showReaderError(title, detail, canRetry) {
  article.hidden = true;
  $("reading-outline").hidden = true;
  $("outline-empty").hidden = true;
  $("outline-count").textContent = "";
  $("reader-error-title").textContent = title;
  $("reader-error-detail").textContent = detail;
  $("reader-error").hidden = false;
  $("retry-document").hidden = !canRetry;
}

function showReader() {
  const fromLibrary = $("main").dataset.view !== "reader";
  showView("reader");
  if (fromLibrary) {
    $("reader-guide").open = matchMedia("(min-width: 821px)").matches;
    $("reader-title").focus({ preventScroll: true });
    animateIn(document.querySelector(".reader-intro"));
  }
}

function showMissingResource() {
  reader?.controller.abort();
  reader = null;
  $("reader-title").textContent = "资源无法打开";
  $("reader-domain").textContent = "";
  $("reader-favorite").hidden = true;
  $("reader-status").hidden = true;
  $("reader-types").replaceChildren();
  $("reader-summary").hidden = true;
  $("reader-updated").hidden = true;
  $("document-tabs").parentElement.hidden = true;
  $("document-path").parentElement.hidden = true;
  article.removeAttribute("data-ready");
  article.setAttribute("aria-busy", "false");
  showReaderError("目录中没有这个资源", "返回资源列表后，可以重新读取目录或查找资源。", false);
  showReader();
  window.scrollTo(0, 0);
  document.title = "资源无法打开 · Resource Atlas";
}

async function renderReader(resource, kind, section) {
  reader?.controller.abort();
  const reading = { resource, kind, section, controller: new AbortController() };
  reader = reading;
  $("reader-title").textContent = resource.title || "未命名资源";
  $("reader-domain").textContent = resource.domain;
  $("reader-summary").textContent = resource.summary;
  $("reader-summary").hidden = !resource.summary;
  const updated = $("reader-updated");
  updated.hidden = !/^\d{4}-\d{2}-\d{2}$/.test(resource.updated);
  if (!updated.hidden) { updated.dateTime = resource.updated; updated.textContent = resource.updated; }
  $("reader-favorite").hidden = false;
  syncFavoriteButton($("reader-favorite"), resource);
  syncFavorite(resource);
  setTypeLabels($("reader-types"), resource.types);
  const status = resourceStatus(resource);
  $("reader-status").hidden = !status;
  $("reader-status").textContent = status;
  showReader();

  const path = resource.documents[kind];
  $("document-tabs").parentElement.hidden = false;
  $("document-path").parentElement.hidden = false;
  $("tab-report").hidden = !resource.documents.report;
  for (const button of documentTabs) button.setAttribute("aria-pressed", String(button.dataset.doc === kind));
  $("document-path").textContent = path;
  $("copy-feedback").textContent = "";
  $("raw-document").href = fileURL(path);
  const vault = catalog.obsidian?.vaultName;
  const hasVault = typeof vault === "string" && Boolean(vault.trim());
  $("obsidian-open").hidden = !hasVault;
  if (hasVault) {
    $("obsidian-open").href = `obsidian://open?vault=${encodeURIComponent(vault)}&file=${encodeURIComponent(path)}`;
  } else {
    $("obsidian-open").removeAttribute("href");
  }
  $("obsidian-help").open = false;
  $("obsidian-help").hidden = hasVault;
  article.hidden = false;
  article.removeAttribute("data-ready");
  article.setAttribute("aria-busy", "true");
  article.replaceChildren(span("正在读取 Markdown…", "loading-text"));
  $("reading-outline").hidden = true;
  $("outline-empty").hidden = true;
  $("outline-count").textContent = "";
  $("reader-error").hidden = true;
  window.scrollTo({ top: 0, behavior: "instant" });
  document.title = resource.title + " · Resource Atlas";

  try {
    const query = new URLSearchParams({ path });
    const result = await readJSON("/api/document?" + query, reading.controller.signal, "请确认资料库服务仍在运行，再重试。");
    if (reader !== reading) return;
    prepareMarkdown(result, resource, kind);
    article.dataset.ready = "true";
    article.dataset.resource = resource.id;
    article.dataset.document = kind;
    animateIn(article);
    scrollToSection(reading.section);
  } catch (error) {
    if (reader === reading && error.name !== "AbortError") {
      showReaderError("这份文件暂时无法读取", error.message, true);
    }
  } finally {
    if (reader === reading) article.setAttribute("aria-busy", "false");
  }
}

function renderRoute({ smooth = false } = {}) {
  if (routeStamp === location.href) return;
  const route = new URLSearchParams(location.hash.slice(1));
  if (route.has("trash")) {
    routeStamp = location.href;
    showTrash(route.get("trash"));
    return;
  }
  const previousView = $("main").dataset.view;
  if (!catalog) {
    if (previousView === "trash") showLibrary();
    return;
  }
  routeStamp = location.href;
  filters = readFilters();
  syncFilterControls();
  const id = route.get("resource");
  if (!id) {
    renderLibrary(previousView !== "library");
    return;
  }
  const resource = catalog.byId.get(id);
  if (!resource) {
    showMissingResource();
    return;
  }
  const kind = documentKind(resource, route.get("doc"));
  const section = route.get("section");
  if (reader?.resource === resource && reader.kind === kind) {
    reader.section = section;
    if (article.dataset.ready) scrollToSection(section, { smooth });
  } else {
    renderReader(resource, kind, section);
  }
}

function buildNavigation() {
  const total = catalog.resources.length;
  $("library-label").textContent = catalog.name + " / 总目";
  $("all-count").textContent = `${total} →`;
  $("library-total").textContent = `${total} RESOURCES`;
  $("domain-total").textContent = `${String(catalog.domains.length).padStart(2, "0")} DOMAINS`;
  $("domain-guide-count").textContent = `${catalog.domains.length} 个领域`;
  $("domain-buttons").replaceChildren(...catalog.domains.map((domain, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "chapter domain-button";
    button.dataset.domain = domain;
    button.append(span(String(index + 1).padStart(2, "0"), "chapter-no"), span(domain, "chapter-name"), span(String(catalog.domainCounts.get(domain) ?? 0), "chapter-count"), icon("arrow"));
    return button;
  }));
  const indicator = document.createElement("span");
  indicator.id = "domain-indicator";
  indicator.className = "domain-indicator";
  indicator.setAttribute("aria-hidden", "true");
  $("domain-buttons").prepend(indicator);
  const type = readFilters().type;
  const types = type && !catalog.types.includes(type) ? [...catalog.types, type] : catalog.types;
  typeChoice = createChoice({ id: "type-filter", label: "资源类型", options: [{ value: "", label: "全部类型" }, ...types.map(type => ({ value: type, label: type }))], onChange: value => updateFilters({ type: value }) });
  $("type-control").replaceChildren(typeChoice);
  $("type-control").hidden = false;
}

async function loadCatalog(moveFocus = false, { force = false } = {}) {
  if (loadingCatalog && !force) return false;
  const load = ++catalogLoad;
  loadingCatalog = true;
  $("catalog-error").hidden = true;
  $("refresh-catalog").disabled = true;
  $("reset-empty").disabled = true;
  $("results-count").textContent = "正在读取目录…";
  try {
    const snapshot = await favorites.loadCatalog();
    if (load !== catalogLoad) return false;
    catalog = snapshot;
    buildNavigation();
    controls.forEach(control => { control.disabled = false; });
    document.querySelectorAll("[data-domain]").forEach(button => { button.disabled = false; });
    if ($("main").dataset.view !== "trash") {
      routeStamp = null;
      renderRoute();
    }
    if (moveFocus && $("main").dataset.view === "library") $("results-count").focus({ preventScroll: true });
    return true;
  } catch (error) {
    if (load !== catalogLoad) return false;
    catalog = null;
    if ($("main").dataset.view !== "trash") showLibrary();
    controls.forEach(control => { control.disabled = true; });
    $("type-control").hidden = true;
    document.querySelectorAll("[data-domain]").forEach(button => { button.disabled = true; });
    $("results-count").textContent = "目录读取失败";
    $("active-filter-note").textContent = "";
    $("catalog-error-detail").textContent = error.message;
    $("catalog-error").hidden = false;
    for (const id of ["resource-list", "pagination", "no-results", "list-footer", "clear-filters"]) $(id).hidden = true;
    visibleRows.clear();
    if (moveFocus && $("main").dataset.view === "library") $("retry-catalog").focus({ preventScroll: true });
    return false;
  } finally {
    if (load === catalogLoad) {
      loadingCatalog = false;
      $("refresh-catalog").disabled = false;
      $("reset-empty").disabled = false;
    }
  }
}

function isPrimaryClick(event) {
  return event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey;
}

document.querySelector(".domain-navigation").addEventListener("click", event => {
  const button = event.target.closest("[data-domain]");
  if (button) {
    const compact = matchMedia("(max-width: 760px)").matches;
    if (compact) $("domain-guide").open = false;
    updateFilters({ domain: button.dataset.domain }, { scroll: true, refocus: compact });
  }
});

function adjustSearch() {
  if ($("search").value !== filters.q) updateFilters({ q: $("search").value });
}

$("search").addEventListener("input", event => { if (!event.isComposing) adjustSearch(); });
$("search").addEventListener("compositionend", adjustSearch);
$("library-search").addEventListener("submit", event => {
  event.preventDefault();
  updateFilters({ q: $("search").value }, { scroll: true });
});
$("favorite-filter").addEventListener("click", () => updateFilters({ fav: !filters.fav }));
$("clear-search").addEventListener("click", () => {
  updateFilters({ q: "" });
  $("search").focus();
});
$("clear-filters").addEventListener("click", clearFilters);
$("reset-empty").addEventListener("click", () => hasFilters() ? clearFilters() : loadCatalog(true));
$("retry-catalog").addEventListener("click", () => loadCatalog(true));
$("refresh-catalog").addEventListener("click", () => loadCatalog(true));
$("previous-page").addEventListener("click", () => updateFilters({ page: filters.page - 1 }, { scroll: true, refocus: true }));
$("next-page").addEventListener("click", () => updateFilters({ page: filters.page + 1 }, { scroll: true, refocus: true }));

rows.addEventListener("click", event => {
  if (event.target.closest(".favorite-feedback")) return;
  const favorite = event.target.closest("[data-favorite-id]");
  if (favorite) { toggleFavorite(favorite.dataset.favoriteId); return; }
  const row = event.target.closest("[data-resource-id]");
  if (!row || !isPrimaryClick(event)) return;
  event.preventDefault();
  const button = event.target.closest(".resource-delete");
  if (button) {
    const resource = catalog?.byId.get(row.dataset.resourceId);
    if (resource) openDelete(resource, button);
    return;
  }
  changeRoute(row.querySelector(".resource-link").href, row.dataset.resourceId);
});

$("delete-form").addEventListener("submit", confirmDelete);
$("cancel-delete").addEventListener("click", () => { if (!trashPending) closeDelete(true); });
$("delete-dialog").addEventListener("cancel", event => {
  event.preventDefault();
  if (!trashPending) closeDelete(true);
});
$("refresh-trash").addEventListener("click", () => loadTrash());
$("dismiss-trash-notice").addEventListener("click", () => {
  $("trash-notice").hidden = true;
  const target = noticeReturn?.isConnected ? noticeReturn : $("trash-nav");
  target.focus({ preventScroll: true });
});

$("reader-favorite").addEventListener("click", event => toggleFavorite(event.currentTarget.dataset.favoriteId));

$("reader-view").addEventListener("click", event => {
  const link = event.target.closest("a[data-reader-link]");
  if (!link || !isPrimaryClick(event)) return;
  event.preventDefault();
  changeRoute(link.href);
});

for (const tab of documentTabs) {
  tab.addEventListener("click", () => {
    if (reader) changeRoute(readerURL(reader.resource, tab.dataset.doc));
  });
}

$("retry-document").addEventListener("click", () => {
  if (reader) renderReader(reader.resource, reader.kind, reader.section);
});
function returnToLibrary() {
  if ($("main").dataset.view === "reader" && history.state?.fromLibrary) {
    history.back();
  } else {
    filters = readFilters();
    history.replaceState({}, "", libraryURL());
    renderRoute();
  }
}
$("back-to-library").addEventListener("click", returnToLibrary);
document.querySelectorAll("[data-library-link]").forEach(link => link.addEventListener("click", event => {
  if (!isPrimaryClick(event)) return;
  event.preventDefault();
  if ($("main").dataset.view !== "library") returnToLibrary();
}));
$("trash-nav").addEventListener("click", event => {
  if (isPrimaryClick(event) && $("main").dataset.view === "library") {
    history.replaceState({ scrollY: window.scrollY }, "", location.href);
  }
});
$("copy-path").addEventListener("click", () => {
  if (reader) copyText(reader.resource.documents[reader.kind], $("copy-feedback"));
});
new ResizeObserver(positionDomainIndicator).observe($("domain-buttons"));
new ResizeObserver(positionOutlineIndicator).observe($("document-outline"));
$("domain-guide").open = matchMedia("(min-width: 761px)").matches;
matchMedia("(min-width: 761px)").addEventListener("change", event => { $("domain-guide").open = event.matches; });
for (const [guide, content] of [["domain-guide", "domain-buttons"], ["reader-guide", "guide-content"]]) {
  $(guide).addEventListener("toggle", () => {
    if ($(guide).open) animateIn($(content), { duration: 160, distance: 3 });
  });
}
matchMedia("(min-width: 821px)").addEventListener("change", event => { $("reader-guide").open = event.matches; });

article.addEventListener("error", event => {
  if (event.target.tagName !== "IMG") return;
  const { alt } = event.target;
  event.target.replaceWith(span(alt ? `图片暂不可读「${alt}」` : "图片暂不可读", "image-unavailable"));
}, true);

document.querySelector(".skip-link").addEventListener("click", event => {
  event.preventDefault();
  $("main").focus();
});
document.addEventListener("keydown", event => {
  if (event.key === "/" && !event.ctrlKey && !event.metaKey && !event.altKey && catalog
      && $("main").dataset.view === "library" && !document.activeElement?.closest("input, textarea, select, [contenteditable]")) {
    event.preventDefault();
    $("search").focus();
  }
});
window.addEventListener("popstate", renderRoute);
window.addEventListener("hashchange", renderRoute);
renderRoute();
loadCatalog();
