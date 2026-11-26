// 仅支持原型需要的 Markdown 子集；源文从不进入 innerHTML。
const BACKTICK = String.fromCharCode(96);
function targetURL(raw, baseURL, image = false) {
  if (/[\u0000-\u001f\u007f]/.test(raw)) return null;
  try {
    const url = new URL(raw, baseURL);
    if (!["http:", "https:"].includes(url.protocol)) return null;
    const libraryRoot = new URL("./library/", document.baseURI);
    const local = url.origin === libraryRoot.origin && url.pathname.startsWith(libraryRoot.pathname);
    if (image && (!local || !/\.(png|jpe?g|webp|gif|svg)$/i.test(url.pathname))) return null;
    return url;
  } catch (_) { return null; }
}
function inline(parent, value, baseURL) {
  const tokenPattern = new RegExp(BACKTICK + "[^" + BACKTICK + "]+" + BACKTICK + "|\\*\\*[^*]+\\*\\*|\\[[^\\]]+\\]\\([^)]+\\)|\\*[^*]+\\*", "g");
  let cursor = 0;
  for (const match of value.matchAll(tokenPattern)) {
    parent.appendChild(document.createTextNode(value.slice(cursor, match.index)));
    const token = match[0];
    let node;
    if (token.startsWith(BACKTICK)) { node = document.createElement("code"); node.textContent = token.slice(1, -1); }
    else if (token.startsWith("**")) { node = document.createElement("strong"); node.textContent = token.slice(2, -2); }
    else if (token.startsWith("*")) { node = document.createElement("em"); node.textContent = token.slice(1, -1); }
    else {
      const link = token.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
      const url = targetURL(link[2], baseURL);
      node = document.createElement(url ? "a" : "span");
      node.textContent = link[1];
      if (url) { node.href = url.href; if (url.origin !== location.origin) { node.target = "_blank"; node.rel = "noopener noreferrer"; } }
    }
    parent.appendChild(node); cursor = match.index + token.length;
  }
  parent.appendChild(document.createTextNode(value.slice(cursor)));
}
function cellTexts(line) { return line.trim().replace(/^\||\|$/g, "").split("|").map(function (value) { return value.trim(); }); }
export function renderMarkdown(source, baseURL, options = {}) {
  const fragment = document.createDocumentFragment();
  const headings = [];
  const seenIds = new Map();
  let content = String(source).replace(/^\uFEFF/, "").replace(/\r\n?/g, "\n");
  if (content.startsWith("---\n")) { const end = content.indexOf("\n---", 4); if (end !== -1) content = content.slice(end + 4).replace(/^\n/, ""); }
  const lines = content.split("\n");
  let firstHeading = true;
  function paragraph(text, tag = "p") { const element = document.createElement(tag); inline(element, text, baseURL); fragment.appendChild(element); return element; }
  for (let i = 0; i < lines.length;) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    if (line.trimStart().startsWith(BACKTICK.repeat(3))) {
      const language = line.trim().slice(3).trim();
      const block = []; i++;
      while (i < lines.length && !lines[i].trimStart().startsWith(BACKTICK.repeat(3))) block.push(lines[i++]);
      if (i < lines.length) i++;
      const pre = document.createElement("pre"); const code = document.createElement("code");
      code.textContent = block.join("\n"); if (language) code.dataset.language = language;
      pre.appendChild(code); fragment.appendChild(pre); continue;
    }
    const heading = line.match(/^(#{1,6})\s+(.+)$/);
    if (heading) {
      const level = heading[1].length; const label = heading[2].replace(/\s+#+$/, "").trim();
      i++;
      if (firstHeading && level === 1 && options.title === label) { firstHeading = false; continue; }
      firstHeading = false;
      const element = document.createElement("h" + Math.min(level, 4));
      const slug = label.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "-").replace(/^-|-$/g, "") || "section";
      const count = (seenIds.get(slug) || 0) + 1; seenIds.set(slug, count);
      element.id = "md-" + slug + (count > 1 ? "-" + count : "");
      inline(element, label, baseURL); fragment.appendChild(element);
      if (level <= 3) headings.push({ id: element.id, label: label, depth: level });
      continue;
    }
    if (/^\s*([-*_])(?:\s*\1){2,}\s*$/.test(line)) { fragment.appendChild(document.createElement("hr")); i++; continue; }
    const image = line.trim().match(/^!\[([^\]]*)\]\(([^)]+)\)$/);
    if (image) {
      const url = targetURL(image[2], baseURL, true);
      if (url) { const img = document.createElement("img"); img.alt = image[1]; img.src = url.href; img.loading = "lazy"; img.addEventListener("error", function () { const message = document.createElement("p"); message.textContent = "图像暂时无法读取：" + image[1]; img.replaceWith(message); }, { once: true }); fragment.appendChild(img); }
      else paragraph(image[1] || "图片位置不可用。");
      i++; continue;
    }
    if (/^\s*>/.test(line)) {
      const quote = document.createElement("blockquote"); const parts = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) parts.push(lines[i++].replace(/^\s*>\s?/, ""));
      const p = document.createElement("p"); inline(p, parts.join("\n"), baseURL); quote.appendChild(p); fragment.appendChild(quote); continue;
    }
    const listMatch = line.match(/^\s*(?:([-+*])|(\d+)[.)])\s+(.+)$/);
    if (listMatch) {
      const ordered = Boolean(listMatch[2]); const list = document.createElement(ordered ? "ol" : "ul");
      while (i < lines.length) {
        const item = lines[i].match(/^\s*(?:([-+*])|(\d+)[.)])\s+(.+)$/);
        if (!item || Boolean(item[2]) !== ordered) break;
        const li = document.createElement("li"); inline(li, item[3], baseURL); list.appendChild(li); i++;
      }
      fragment.appendChild(list); continue;
    }
    if (line.includes("|") && i + 1 < lines.length && /^\s*\|?\s*:?-{3,}/.test(lines[i + 1])) {
      const wrapper = document.createElement("div"); wrapper.className = "markdown-table";
      const table = document.createElement("table"); const head = document.createElement("thead"); const row = document.createElement("tr");
      cellTexts(line).forEach(function (value) { const th = document.createElement("th"); inline(th, value, baseURL); row.appendChild(th); });
      head.appendChild(row); table.appendChild(head); i += 2; const body = document.createElement("tbody");
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
        const tr = document.createElement("tr");
        cellTexts(lines[i++]).forEach(function (value) { const td = document.createElement("td"); inline(td, value, baseURL); tr.appendChild(td); }); body.appendChild(tr);
      }
      table.appendChild(body); wrapper.appendChild(table); fragment.appendChild(wrapper); continue;
    }
    const parts = [line]; i++;
    while (i < lines.length && lines[i].trim() && !/^(#{1,6}\s|>|[-+*]\s|\d+[.)]\s|!\[)/.test(lines[i]) && !lines[i].trimStart().startsWith(BACKTICK.repeat(3))) parts.push(lines[i++]);
    paragraph(parts.join("\n"));
  }
  return { fragment, headings };
}

