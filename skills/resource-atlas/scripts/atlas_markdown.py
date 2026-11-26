"""从已核查的研究事实生成可独立阅读的 Markdown；不读取或写入文件。"""
from __future__ import annotations

import json
import re
from pathlib import PurePosixPath
from urllib.parse import quote

from atlas_content import md, md_link, safe_http

_IMAGES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif", ".bmp", ".ico"}
_DIRECTORIES = {"directory", "folder", "file"}


def _text(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False, indent=2, default=str)
    return str(value)


def _paragraph(value):
    # 说明作为文本呈现；原始提示词与输入输出另用代码块完整保留。
    return "\n".join(md(line) if line.strip() else "" for line in _text(value).splitlines())


def _fence(value, language="text"):
    text = json.dumps(value, ensure_ascii=False, indent=2, default=str) if language == "json" else _text(value)
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    marker = "`" * max(3, longest + 1)
    return f"{marker}{language}\n{text}" + ("" if text.endswith("\n") else "\n") + marker


def _image_path(value):
    if not isinstance(value, str) or value != value.strip():
        return None
    if any(ord(c) < 32 or ord(c) == 127 for c in value) or any(c in value for c in "\\:%?#"):
        return None
    parts = value.split("/")
    if len(parts) < 2 or parts[0] != "assets" or any(p in {"", ".", ".."} for p in parts):
        return None
    if PurePosixPath(value).suffix.lower() not in _IMAGES:
        return None
    return quote(value, safe="/-._~")


def _bytes(value):
    if type(value) is not int or value < 0:
        return "未知"
    # 不将各层目录相加；这可能重复计算父子路径。
    units = ("B", "KiB", "MiB", "GiB", "TiB", "PiB", "EiB")
    for exponent in range(len(units) - 1, -1, -1):
        unit = units[exponent]
        divisor = 1024 ** exponent
        if value >= divisor or exponent == 0:
            tenths = (value * 10 + divisor // 2) // divisor
            whole, decimal = divmod(tenths, 10)
            amount = f"{whole}.{decimal}" if decimal else str(whole)
            return f"{amount} {unit}（{value} 字节）" if exponent else f"{amount} B"


def _asset_rows(asset, *, label="效果图"):
    path = asset.get("path") or asset.get("image")
    safe_path = _image_path(path)
    if not safe_path:
        return ["图片路径不可用，需补充包内素材。"]
    rows = [f"![{md(label)}]({safe_path})"]
    model = _text(asset.get("model")).strip()
    model = "unknown（未提供实际模型）" if not model or model == "unknown" else model
    origin = {"author": "作者示例", "user": "用户提供", "generated": "本次生成"}.get(asset.get("origin"), "来源类型未记录")
    rows += ["", f"模型：{md(model)} · 来源：{origin}"]
    if asset.get("source"):
        url = safe_http(_text(asset["source"]))
        locator = f"[查看来源]({url})" if url else md(asset["source"])
        rows += ["", "图片依据：" + locator]
    return rows


def render_report(metadata: dict, research: dict) -> str:
    """返回 report.md 文本。输入通常由 prepare_research 验证和补齐。"""
    if not isinstance(metadata, dict) or not isinstance(research, dict):
        raise TypeError("metadata 和 research 必须是 dict")
    title = _text(metadata.get("title")).strip() or "未命名资源"
    rows = [f"# {md(title)}", "", _paragraph(research.get("summary") or "摘要待补充。")]
    if research.get("analogy"):
        rows += ["", "> 类比：" + md(research["analogy"])]
    if research.get("status") == "partial":
        rows += ["", "研究状态：待补充。"]
    for label, field in (("适用场景", "use_when"), ("使用前提", "prerequisites")):
        values = research.get(field) or []
        if values:
            rows += ["", f"## {label}", "", *(f"- {md(value)}" for value in values)]
    items = [item for item in research.get("items", []) if isinstance(item, dict)]
    directories = [item for item in items if item.get("kind", "").lower() in _DIRECTORIES]
    if directories:
        rows += ["", "## 目录概览", "", "| 路径 | 逻辑大小 | 简要职责 |", "| --- | --- | --- |"]
        for item in directories:
            rows.append(f"| {md(item.get('name', '未命名'))} | {md(_bytes(item.get('size_bytes')))} | {md(item.get('summary', ''))} |")
        rows += ["", "大小按各条目的实际测量范围呈现，未知不视为零；父子目录可能重叠，不合计各行。"]
    sources = [source for source in research.get("sources", []) if isinstance(source, dict)]
    source_numbers = {source.get("id"): str(i + 1) for i, source in enumerate(sources)}
    assets = {asset.get("path"): asset for asset in research.get("assets", []) if isinstance(asset, dict)}
    displayed_images = set()
    if items:
        rows += ["", "## 结构与能力", ""]
    for index, item in enumerate(items, 1):
        rows += [f"### {index}. {md(item.get('name') or '未命名条目')}", "", _paragraph(item.get("summary"))]
        if item.get("description"):
            rows += ["", _paragraph(item["description"])]
        if item.get("use_when"):
            rows += ["", "适用场景：" + _paragraph(item["use_when"])]
        if item.get("kind", "").lower() in _DIRECTORIES:
            rows += ["", "逻辑大小：" + md(_bytes(item.get("size_bytes")))]
        if item.get("size_note"):
            rows += ["", "测量说明：" + _paragraph(item["size_note"])]
        for label, field in (("输入", "inputs"), ("输出", "outputs")):
            if field in item and item[field] is not None:
                language = "json" if isinstance(item[field], (dict, list, bool, int, float)) else "text"
                rows += ["", f"**{label}**", "", _fence(item[field], language)]
        if isinstance(item.get("prompt"), str) and item["prompt"].strip():
            rows += ["", "**提示词原文**", "", _fence(item["prompt"])]
        if item.get("image"):
            asset = {**assets.get(item["image"], {}), "path": item["image"]}
            if not asset.get("model") and item.get("model"):
                asset["model"] = item["model"]
            rows += ["", *_asset_rows(asset, label=_text(item.get("name") or "效果图"))]
            displayed_images.add(item["image"])
        references = item.get("source_ids") or []
        if references:
            labels = ["来源 " + source_numbers[key] if key in source_numbers else "未记录来源 " + _text(key) for key in references]
            rows += ["", "依据：" + "、".join(md(label) for label in labels) + "。"]
        else:
            rows += ["", "依据：直接来源待补充。"]
        rows.append("")
    remaining = [asset for path, asset in assets.items() if path not in displayed_images]
    if remaining:
        rows += ["## 素材与效果图", ""]
        for asset in remaining:
            rows += _asset_rows(asset) + [""]
    for label, field in (("已知局限", "limitations"), ("待补资料", "gaps")):
        values = research.get(field) or []
        if values:
            rows += ["", f"## {label}", "", *(f"- {md(value)}" for value in values)]
    rows += ["", "## 来源与依据", ""]
    if not sources:
        rows.append("来源记录待补充。")
    for index, source in enumerate(sources, 1):
        label = md(source.get("label") or source.get("id") or "来源")
        location = _text(source.get("location"))
        url = safe_http(location)
        locator = f"[{label}]({url})" if url else f"{label} · {md(location)}"
        rows += [f"{index}. {locator}", f"   - 类型：{md(source.get('kind', '未知'))}；观察日期：{md(source.get('observed_at', '未知'))}"]
        if source.get("note"):
            rows.append("   - 支持的判断：" + md(source["note"]))
    rows += ["", md_link("返回简报", "brief.md"), ""]
    return "\n".join(rows)
