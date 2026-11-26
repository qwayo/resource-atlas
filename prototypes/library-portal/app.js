import { renderMarkdown } from "./markdown.js";
const $ = function (id) { return document.getElementById(id); };
const libraryRoot = new URL("./library/", document.baseURI);
let catalog = null;
let state = { domain: "", type: "", q: "", fav: false };
let currentResource = null;
let currentDocument = "report";
let listScroll = 0;
let returnResource = null;
let routeStamp = null;
let requestNumber = 0;
let abortDocument = null;
const documentCache = new Map();

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", "#i-" + name); svg.appendChild(use); return svg;
}
function docURL(path) {
  const url = new URL(path, document.baseURI);
  if (url.origin !== location.origin || !url.pathname.startsWith(libraryRoot.pathname)) throw new Error("Document outside library");
  return url;
}
function readFilters() {
  const query = new URLSearchParams(location.search);
  state = { domain: query.get("domain") || "", type: query.get("type") || "", q: query.get("q") || "", fav: query.get("fav") === "1" };
  if (!catalog.resources.some(function (item) { return item.domain === state.domain; })) state.domain = "";
  if (!catalog.resources.some(function (item) { return item.types.includes(state.type); })) state.type = "";
}
function filterURL() {
  const url = new URL(location.href); url.search = ""; url.hash = "";
  if (state.domain) url.searchParams.set("domain", state.domain);
  if (state.type) url.searchParams.set("type", state.type);
  if (state.q) url.searchParams.set("q", state.q);
  if (state.fav) url.searchParams.set("fav", "1");
  return url;
}
function syncFilterControls() {
  $("search").value = state.q;
  $("type-filter").value = state.type;
  $("domain-filter").value = state.domain;
  $("favorite-filter").setAttribute("aria-pressed", String(state.fav));
  document.querySelectorAll(".domain-button").forEach(function (button) { button.classList.toggle("is-active", button.dataset.domain === state.domain); button.setAttribute("aria-pressed", String(button.dataset.domain === state.domain)); });
  $("clear-search").hidden = !state.q;
  $("search-shortcut").hidden = Boolean(state.q);
  $("clear-filters").hidden = !(state.q || state.type || state.domain || state.fav);
}
function matchingResources() {
  const terms = state.q.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
  return catalog.resources.filter(function (resource) {
    if (state.domain && resource.domain !== state.domain) return false;
    if (state.type && !resource.types.includes(state.type)) return false;
    if (state.fav && !resource.fav) return false;
    const haystack = [resource.title, resource.summary, ...resource.types, ...resource.tags].join(" ").toLocaleLowerCase();
    return terms.every(function (term) { return haystack.includes(term); });
  }).sort(function (a, b) { return b.updated.localeCompare(a.updated) || a.title.localeCompare(b.title, "zh-CN"); });
}
function addTypeLabels(parent, types) {
  parent.replaceChildren(); types.forEach(function (type) { const label = document.createElement("span"); label.className = "type-label"; label.textContent = type; parent.appendChild(label); });
}
function resourceIcon(resource) {
  if (resource.types.includes("MCP")) return "nodes";
  if (resource.types.includes("Skill")) return "layers";
  if (resource.types.includes("文章")) return "book";
  if (resource.types.includes("素材")) return "image";
  if (resource.types.includes("提示词")) return "text";
  return "terminal";
}
function readerURL(resource, doc) {
  const url = filterURL(); url.hash = new URLSearchParams({ resource: resource.id, doc: doc }).toString(); return url;
}
function renderLibrary(options = {}) {
  requestNumber++; if (abortDocument) abortDocument.abort();
  currentResource = null;
  $("main").dataset.view = "library";
  $("library-view").hidden = false; $("reader-view").hidden = true;
  syncFilterControls();
  $("page-title").textContent = state.domain || "全部资源";
  const results = matchingResources();
  const filtered = Boolean(state.domain || state.type || state.q.trim() || state.fav);
  $("results-count").textContent = filtered ? "筛选出 " + results.length + " 个 / 共 " + catalog.resources.length + " 个" : results.length + " 个资源";
  $("active-filter-note").textContent = [state.type, state.fav ? "仅收藏" : "", state.q ? "关键词：" + state.q : ""].filter(Boolean).join(" · ");
  $("resource-list").replaceChildren(); $("resource-list").dataset.count = String(results.length);
  $("no-results").hidden = results.length !== 0; $("resource-list").hidden = results.length === 0;
  results.forEach(function (resource) {
    const row = $("resource-template").content.firstElementChild.cloneNode(true);
    const doc = resource.documents.report ? "report" : "brief";
    row.href = readerURL(resource, doc).href; row.id = "resource-" + resource.id; row.dataset.resourceId = resource.id;
    row.querySelector(".resource-icon use").setAttribute("href", "#i-" + resourceIcon(resource));
    row.querySelector(".resource-title").textContent = resource.title;
    row.querySelector(".resource-summary").textContent = resource.summary;
    row.querySelector(".resource-star").hidden = !resource.fav;
    addTypeLabels(row.querySelector(".resource-types"), resource.types);
    resource.tags.slice(0, 2).forEach(function (tag) { const label = document.createElement("span"); label.textContent = "#" + tag; row.querySelector(".resource-tags").appendChild(label); });
    row.querySelector(".resource-domain").textContent = resource.domain;
    row.querySelector(".resource-document").textContent = doc === "report" ? "研究报告" : "简报";
    row.querySelector("time").dateTime = resource.updated;
    row.querySelector("time").textContent = resource.updated.slice(5).replace("-", " / ");
    row.addEventListener("click", function (event) {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault(); openResource(resource.id, doc);
    });
    $("resource-list").appendChild(row);
  });
  document.title = (state.domain || "资料库") + " · Resource Atlas";
  if (options.restore) requestAnimationFrame(function () { window.scrollTo(0, listScroll); if (returnResource) $("resource-" + returnResource)?.focus({ preventScroll: true }); });
}
function updateFilters(patch) {
  Object.assign(state, patch); listScroll = 0;
  const url = filterURL();
  history.replaceState({ page: "library" }, "", url);
  routeStamp = url.href; renderLibrary();
}
function clearFilters() { updateFilters({ q: "", domain: "", type: "", fav: false }); $("search").focus({ preventScroll: true }); }
function openResource(id, doc) {
  const resource = catalog.resources.find(function (item) { return item.id === id; }); if (!resource) return;
  const fromLibrary = $("main").dataset.view !== "reader";
  if (fromLibrary) { listScroll = window.scrollY; returnResource = id; }
  const url = readerURL(resource, resource.documents[doc] ? doc : "brief");
  const historyData = { page: "reader", fromLibrary: fromLibrary || Boolean(history.state?.fromLibrary) };
  if (fromLibrary) history.pushState(historyData, "", url); else history.replaceState(historyData, "", url);
  renderRoute();
}
function showReaderError() {
  $("reader-error").hidden = false; $("markdown-content").hidden = true; $("document-outline").replaceChildren();
  $("markdown-content").removeAttribute("data-ready");
}
async function renderReader(resource, doc, section) {
  const number = ++requestNumber;
  if (abortDocument) abortDocument.abort();
  abortDocument = new AbortController();
  currentResource = resource; currentDocument = resource.documents[doc] ? doc : "brief";
  $("main").dataset.view = "reader"; $("library-view").hidden = true; $("reader-view").hidden = false;
  $("reader-title").textContent = resource.title; $("reader-domain").textContent = resource.domain;
  $("reader-favorite").hidden = !resource.fav; addTypeLabels($("reader-types"), resource.types);
  $("tab-report").hidden = !resource.documents.report;
  document.querySelectorAll("[data-doc]").forEach(function (button) { button.setAttribute("aria-pressed", String(button.dataset.doc === currentDocument)); });
  $("obsidian-help").open = false;
  const path = resource.documents[currentDocument];
  const url = docURL(path);
  $("document-path").textContent = path.replace(/^library\//, "");
  $("document-path").title = path;
  $("raw-document").href = url.href;
  if (catalog.obsidian?.vaultName) {
    $("obsidian-open").href = "obsidian://open?vault=" + encodeURIComponent(catalog.obsidian.vaultName) + "&file=" + encodeURIComponent(path.replace(/^library\//, ""));
    $("obsidian-open").hidden = false; $("obsidian-help").hidden = true;
  } else { $("obsidian-open").hidden = true; $("obsidian-open").removeAttribute("href"); $("obsidian-help").hidden = false; }
  const article = $("markdown-content"); article.hidden = false; article.replaceChildren();
  const loading = document.createElement("p"); loading.className = "loading-text"; loading.textContent = "正在读取 Markdown…"; article.appendChild(loading);
  article.setAttribute("aria-busy", "true"); article.removeAttribute("data-ready"); $("reader-error").hidden = true; $("document-outline").replaceChildren();
  window.scrollTo(0, 0);
  document.title = resource.title + " · Resource Atlas";
  try {
    let markdown = documentCache.get(url.href);
    if (markdown === undefined) {
      const response = await fetch(url, { signal: abortDocument.signal });
      if (!response.ok) throw new Error("Document unavailable");
      markdown = await response.text(); documentCache.set(url.href, markdown);
    }
    if (number !== requestNumber) return;
    const rendered = renderMarkdown(markdown, url, { title: resource.title });
    article.replaceChildren(rendered.fragment); article.dataset.ready = "true"; article.dataset.resource = resource.id; article.dataset.document = currentDocument;
    rendered.headings.forEach(function (heading) {
      const link = document.createElement("a"); const route = readerURL(resource, currentDocument);
      const params = new URLSearchParams(route.hash.slice(1)); params.set("section", heading.id); route.hash = params.toString();
      link.href = route.href; link.textContent = heading.label; link.dataset.depth = String(heading.depth);
      link.addEventListener("click", function (event) { event.preventDefault(); history.replaceState(history.state, "", route); routeStamp = route.href; document.getElementById(heading.id)?.scrollIntoView({ block: "start" }); });
      $("document-outline").appendChild(link);
    });
    if (!rendered.headings.length) $("document-outline").textContent = "本页无分节";
    if (section) requestAnimationFrame(function () { document.getElementById(section)?.scrollIntoView({ block: "start" }); });
  } catch (error) { if (error.name !== "AbortError" && number === requestNumber) showReaderError(); }
  finally { if (number === requestNumber) article.setAttribute("aria-busy", "false"); }
}
function renderRoute() {
  if (!catalog) return;
  if (routeStamp === location.href) return;
  const wasReader = $("main").dataset.view === "reader"; routeStamp = location.href;
  readFilters(); syncFilterControls();
  const params = new URLSearchParams(location.hash.slice(1)); const id = params.get("resource");
  const resource = catalog.resources.find(function (item) { return item.id === id; });
  if (resource) renderReader(resource, params.get("doc") || (resource.documents.report ? "report" : "brief"), params.get("section"));
  else renderLibrary({ restore: wasReader });
}
async function loadCatalog() {
  $("catalog-error").hidden = true;
  try {
    const response = await fetch("./library/index.json"); if (!response.ok) throw new Error("Catalog unavailable");
    const data = await response.json(); if (!Array.isArray(data.resources)) throw new Error("Invalid catalog");
    catalog = data;
    $("library-label").textContent = catalog.name;
    $("all-count").textContent = String(catalog.resources.length);
    $("library-total").textContent = catalog.resources.length + " 项资源 · " + catalog.domains.length + " 个领域";
    $("domain-buttons").replaceChildren();
    $("domain-filter").replaceChildren(new Option("全部领域", ""));
    catalog.domains.forEach(function (domain) {
      const button = document.createElement("button"); button.type = "button"; button.className = "domain-button"; button.dataset.domain = domain;
      const label = document.createElement("span"); label.append(icon("folder"), document.createTextNode(domain));
      const count = document.createElement("span"); count.className = "nav-count"; count.textContent = String(catalog.resources.filter(function (item) { return item.domain === domain; }).length);
      button.append(label, count); button.addEventListener("click", function () { updateFilters({ domain: domain }); window.scrollTo(0, 0); });
      $("domain-buttons").appendChild(button); $("domain-filter").appendChild(new Option(domain, domain));
    });
    $("type-filter").replaceChildren(new Option("全部类型", ""));
    catalog.types.forEach(function (type) { $("type-filter").appendChild(new Option(type, type)); });
    routeStamp = null; renderRoute();
  } catch (_) { $("catalog-error").hidden = false; $("resource-list").hidden = true; $("results-count").textContent = "目录读取失败"; }
}
document.querySelector('.domain-button[data-domain=""]').addEventListener("click", function () { updateFilters({ domain: "" }); window.scrollTo(0, 0); });
$("search").addEventListener("input", function () { updateFilters({ q: $("search").value }); });
$("type-filter").addEventListener("change", function () { updateFilters({ type: $("type-filter").value }); });
$("domain-filter").addEventListener("change", function () { updateFilters({ domain: $("domain-filter").value }); });
$("favorite-filter").addEventListener("click", function () { updateFilters({ fav: !state.fav }); });
$("clear-search").addEventListener("click", function () { updateFilters({ q: "" }); $("search").focus(); });
$("clear-filters").addEventListener("click", clearFilters); $("reset-empty").addEventListener("click", clearFilters);
$("retry-catalog").addEventListener("click", loadCatalog);
$("retry-document").addEventListener("click", function () { if (currentResource) renderReader(currentResource, currentDocument); });
$("back-to-library").addEventListener("click", function () {
  if (history.state?.fromLibrary) history.back();
  else { const url = filterURL(); history.replaceState({ page: "library" }, "", url); routeStamp = null; renderRoute(); }
});
document.querySelectorAll("[data-doc]").forEach(function (button) { button.addEventListener("click", function () { if (currentResource) openResource(currentResource.id, button.dataset.doc); }); });
$("markdown-content").addEventListener("click", function (event) {
  const anchor = event.target.closest("a"); if (!anchor || event.ctrlKey || event.metaKey || event.shiftKey) return;
  const target = new URL(anchor.href);
  for (const resource of catalog.resources) for (const [doc, path] of Object.entries(resource.documents)) {
    if (docURL(path).origin + docURL(path).pathname === target.origin + target.pathname) { event.preventDefault(); openResource(resource.id, doc); return; }
  }
});
document.addEventListener("keydown", function (event) {
  if (event.key === "/" && $("main").dataset.view === "library" && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) { event.preventDefault(); $("search").focus(); }
});
window.addEventListener("popstate", renderRoute); window.addEventListener("hashchange", renderRoute);
loadCatalog();

