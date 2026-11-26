import { animateIn, copyText, enterPage, homeURL, icon, initShell, readerURL } from "./common.js";
import { documentURL, loadCatalog } from "./data.js";
import { renderMarkdown } from "./markdown.js";

const $ = id => document.getElementById(id);
const article = $("markdown-content");
const guide = $("reader-guide");
const outline = $("document-outline");
const narrow = matchMedia("(max-width: 820px)");
const libraryRoot = new URL("./library/", document.baseURI);
const documentKinds = ["report", "brief"];
const { search } = initShell("library");

let catalog;
let registeredDocuments;
let activeRequest;
let activeSearch;
let archivePath = "";
let entered = false;

$("back-to-library").insertAdjacentHTML("afterbegin", icon("left"));
$("raw-document").insertAdjacentHTML("beforeend", icon("external"));
$("copy-path").insertAdjacentHTML("afterbegin", icon("copy"));
$("reader-favorite").insertAdjacentHTML("afterbegin", icon("bookmark"));
$("readonly-note").insertAdjacentHTML("afterbegin", icon("lock"));
$("guide-chevron").innerHTML = icon("chevron");

function hasDocument(resource, kind) {
  const path = resource.documents?.[kind];
  return typeof path === "string" && path.length > 0;
}

function documentKey(url) {
  return url.origin + url.pathname.replace(/%[\da-f]{2}/gi, token => token.toUpperCase());
}

function indexDocumentLinks(resources) {
  const links = new Map();
  for (const resource of resources) {
    for (const kind of documentKinds) {
      if (!hasDocument(resource, kind)) continue;
      try {
        links.set(documentKey(documentURL(resource.documents[kind])), { resource, kind });
      } catch {
        // 非资料库内的路径在打开对应文档时报告。
      }
    }
  }
  return links;
}

function renderResource(resource, kind, url) {
  archivePath = decodeURIComponent(url.pathname.slice(libraryRoot.pathname.length));
  $("reader-domain").textContent = resource.domain;
  $("reader-title").textContent = resource.title;
  $("reader-summary").textContent = resource.summary || "";
  $("reader-summary").hidden = !resource.summary;
  $("reader-favorite").hidden = !resource.fav;

  const date = $("reader-updated");
  date.hidden = !resource.updated;
  date.textContent = resource.updated || "";
  date.dateTime = resource.updated || "";
  const tags = (resource.types || []).map(type => {
    const tag = document.createElement("span");
    tag.className = "tag";
    tag.textContent = type;
    return tag;
  });
  $("reader-types").replaceChildren(...tags);

  for (const documentKind of documentKinds) {
    const link = $(`${documentKind}-link`);
    link.hidden = !hasDocument(resource, documentKind);
    if (link.hidden) link.removeAttribute("href");
    else link.href = readerURL(resource, documentKind).href;
    if (kind === documentKind) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }

  $("raw-document").href = url.href;
  $("document-path").textContent = archivePath;

  const configuredVault = catalog.obsidian?.vaultName;
  const vaultName = typeof configuredVault === "string" ? configuredVault.trim() : "";
  const obsidianLink = $("obsidian-open");
  obsidianLink.hidden = !vaultName;
  if (vaultName) {
    const params = new URLSearchParams({ vault: vaultName, file: archivePath });
    obsidianLink.href = `obsidian://open?${params}`;
  } else {
    obsidianLink.removeAttribute("href");
  }
  $("obsidian-help").hidden = Boolean(vaultName);
  $("obsidian-help").open = false;
  $("reader-intro").hidden = false;
  $("reader-rail").hidden = false;
  document.title = `${resource.title} · Resource Atlas`;
}

function linkDocuments(fragment) {
  for (const anchor of fragment.querySelectorAll("a[href]")) {
    const url = new URL(anchor.href);
    const match = registeredDocuments.get(documentKey(url));
    if (!match) continue;
    const route = readerURL(match.resource, match.kind);
    route.hash = url.hash;
    anchor.href = route.href;
    anchor.dataset.readerLink = "";
  }
}

function renderOutline(headings) {
  const items = headings.map((heading, index) => {
    const item = document.createElement("li");
    const link = document.createElement("a");
    const number = document.createElement("span");
    const label = document.createElement("span");
    link.href = `#${heading.id}`;
    link.dataset.depth = heading.depth;
    number.className = "mono";
    number.setAttribute("aria-hidden", "true");
    number.textContent = String(index + 1).padStart(2, "0");
    label.textContent = $(heading.id)?.textContent || heading.label;
    link.append(number, label);
    item.append(link);
    return item;
  });

  outline.replaceChildren(...items);
  $("outline-count").hidden = !headings.length;
  $("outline-count").textContent = `${headings.length} 节`;
  $("outline-navigation").hidden = !headings.length;
  $("outline-empty").hidden = Boolean(headings.length);
}

function hashID(hash) {
  try {
    return decodeURIComponent(hash.slice(1));
  } catch {
    return "";
  }
}

function syncSection({ jump = false, focus = false } = {}) {
  const id = hashID(location.hash);
  const target = id && ($(id) || $(`md-${id}`));
  const heading = target && article.contains(target) ? target : null;
  for (const link of outline.querySelectorAll("a")) {
    if (heading?.id === hashID(link.hash)) link.setAttribute("aria-current", "location");
    else link.removeAttribute("aria-current");
  }
  if (heading && (jump || heading.id !== id)) {
    heading.scrollIntoView({ block: "start", behavior: "instant" });
    if (focus) heading.focus({ preventScroll: true });
  }
}

function startLoading(message) {
  article.hidden = true;
  article.replaceChildren();
  delete article.dataset.ready;
  article.setAttribute("aria-busy", "true");
  outline.replaceChildren();
  $("outline-navigation").hidden = true;
  $("outline-empty").hidden = true;
  $("outline-count").hidden = true;
  $("copy-feedback").textContent = "";
  $("reader-error").hidden = true;
  $("reader-loading").textContent = message;
  $("reader-loading").hidden = false;
}

function showError(title, description, { retry = true, keepResource = false, focus = false } = {}) {
  if (!keepResource) {
    archivePath = "";
    $("reader-intro").hidden = true;
    $("reader-rail").hidden = true;
    document.title = "文档阅读 · Resource Atlas";
  }
  article.setAttribute("aria-busy", "false");
  $("reader-loading").hidden = true;
  $("reader-error-title").textContent = title;
  $("reader-error-text").textContent = description;
  $("retry-document").hidden = !retry;
  $("reader-error").hidden = false;
  if (focus) $("reader-error-title").focus({ preventScroll: true });
}

async function readRoute({ retry = false, scrollToTop = false, focusTitle = false } = {}) {
  if (location.search === activeSearch && !retry) {
    syncSection();
    return;
  }
  activeSearch = location.search;
  activeRequest?.abort();
  const request = new AbortController();
  activeRequest = request;

  const params = new URLSearchParams(location.search);
  $("back-to-library").href = homeURL().href;
  search.value = params.get("q") || "";
  if (narrow.matches) guide.open = false;
  if (scrollToTop) window.scrollTo({ top: 0, behavior: "instant" });
  startLoading(catalog ? "正在读取文档…" : "正在读取资料目录…");

  if (!catalog) {
    try {
      const data = await loadCatalog();
      if (request.signal.aborted) return;
      registeredDocuments = indexDocumentLinks(data.resources);
      catalog = data;
    } catch {
      if (request.signal.aborted) return;
      showError("暂时无法读取资料目录", "重新读取目录，或返回资源索引。", { focus: focusTitle });
      return;
    }
  }

  const requestedResource = params.get("resource");
  const resource = params.has("resource")
    ? catalog.resources.find(item => item.id === requestedResource)
    : catalog.resources.find(item => item.id === "research-kit") || catalog.resources[0];
  if (!resource) {
    showError("没有找到这项资源", "请返回资源索引，选择一项当前可用的资源。", { retry: false, focus: focusTitle });
    return;
  }

  const kind = documentKinds.includes(params.get("doc")) && hasDocument(resource, params.get("doc"))
    ? params.get("doc")
    : documentKinds.find(value => hasDocument(resource, value));
  if (!kind) {
    showError("这项资源没有可读文档", "请返回资源索引，选择另一项资源。", { retry: false, focus: focusTitle });
    return;
  }

  if (requestedResource !== resource.id || params.get("doc") !== kind) {
    const url = new URL(location.href);
    url.searchParams.set("resource", resource.id);
    url.searchParams.set("doc", kind);
    history.replaceState(history.state, "", url);
    activeSearch = location.search;
  }

  let url;
  try {
    url = documentURL(resource.documents[kind]);
    renderResource(resource, kind, url);
  } catch {
    showError("归档路径不可用", "这项资源的文档位置无法读取，请返回资源索引。", { retry: false, focus: focusTitle });
    return;
  }

  $("reader-loading").textContent = "正在读取文档…";
  if (focusTitle && !location.hash) $("reader-title").focus({ preventScroll: true });

  try {
    const response = await fetch(url, { signal: request.signal });
    if (!response.ok) throw new Error("文档响应异常");
    const source = await response.text();
    if (request.signal.aborted) return;

    const { fragment, headings } = renderMarkdown(source, url, { title: resource.title });
    const lead = fragment.firstElementChild;
    if (lead?.tagName === "P" && lead.nextElementSibling && !lead.childElementCount && lead.textContent === resource.summary) {
      lead.remove();
    }
    linkDocuments(fragment);
    for (const block of fragment.querySelectorAll("pre, .markdown-table")) block.tabIndex = 0;
    for (const heading of fragment.querySelectorAll(":is(h1, h2, h3, h4)[id]")) heading.tabIndex = -1;
    article.replaceChildren(fragment);
    article.dataset.ready = "true";
    article.dataset.resource = resource.id;
    article.dataset.document = kind;
    article.hidden = false;
    renderOutline(headings);
    $("reader-loading").hidden = true;

    if (entered) animateIn(article);
    else enterPage();
    entered = true;
    if (location.hash) syncSection({ jump: true, focus: focusTitle });
  } catch {
    if (!request.signal.aborted) {
      showError("暂时无法读取这份文档", "重新读取当前文档，或返回资源索引。", { keepResource: true, focus: focusTitle });
    }
  } finally {
    if (!request.signal.aborted) article.setAttribute("aria-busy", "false");
  }
}

function isPlainClick(event) {
  return !event.defaultPrevented && event.button === 0 && !event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey;
}

$("main").addEventListener("click", event => {
  const link = event.target.closest("a[data-reader-link][href]");
  if (!link || !isPlainClick(event)) return;
  const next = new URL(link.href);
  if (next.href === location.href) {
    event.preventDefault();
    return;
  }
  if (next.search === location.search) return;
  event.preventDefault();
  const focusTitle = article.contains(link);
  history.pushState(null, "", next);
  readRoute({ scrollToTop: !next.hash, focusTitle });
});

outline.addEventListener("click", event => {
  if (narrow.matches && event.target.closest("a[href]") && isPlainClick(event)) guide.open = false;
});

$("copy-path").addEventListener("click", async () => {
  const request = activeRequest;
  if (!archivePath) return;
  const copied = await copyText(archivePath);
  if (request !== activeRequest) return;
  $("copy-feedback").textContent = copied ? "已复制归档路径。" : "复制失败，可选中上方路径手动复制。";
});

guide.open = !narrow.matches;
narrow.addEventListener("change", event => { guide.open = !event.matches; });
guide.addEventListener("toggle", () => {
  if (guide.open && !$("reader-rail").hidden) animateIn($("guide-content"), { duration: 180, distance: -4 });
});

$("retry-document").addEventListener("click", () => readRoute({ retry: true, focusTitle: true }));
window.addEventListener("popstate", () => readRoute());
window.addEventListener("hashchange", () => syncSection());
readRoute();
