"""Resource Atlas 的只读计划 HTML 渲染入口。资源报告由 atlas_markdown 生成。

调用者保存返回值；本模块不写报告、不访问研究来源，也不读取图片。
"""
from __future__ import annotations

import html
import json
import math
from pathlib import Path
import re
from typing import Any

_ASSETS = Path(__file__).resolve().parent.parent / "assets"
_PAYLOAD_MARKER = "__ATLAS_PAYLOAD__"
_TITLE_MARKER = "__ATLAS_TITLE__"
_SHARED_MARKERS = {
    "__ATLAS_SHARED_CSS__": ("portal/shared.css", "style"),
    "__ATLAS_SHARED_JS__": ("portal/ui.js", "script"),
}


def _text(value: Any, fallback: str = "") -> str:
    if value is None:
        return fallback
    if isinstance(value, str):
        return value.strip() or fallback
    if isinstance(value, (list, tuple)):
        return "、".join(_text(item) for item in value if _text(item)) or fallback
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, indent=2, default=str)
    return str(value)


def _json_value(value: Any) -> Any:
    """容忍计划额外字段和 YAML 日期等标量，保留可读结构。"""
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _review_notices(value: Any) -> list[dict]:
    values = value if isinstance(value, (list, tuple)) else [] if value is None else [value]
    notices = []
    for entry in values:
        if isinstance(entry, dict):
            notices.append({
                "message": _text(entry.get("message") or entry.get("reason") or entry.get("summary"), "说明待补充"),
                "path": _text(entry.get("path")),
                "details": _json_value({key: item for key, item in entry.items() if key not in {"message", "path"}}),
            })
        elif _text(entry):
            notices.append({"message": _text(entry), "path": "", "details": {}})
    return notices


def _setup_data(plan: dict) -> dict:
    handled = {"plan_id", "kind", "library", "summary", "operations", "warnings", "config", "current", "conflicts", "impacts"}
    operations = []
    raw_operations = plan.get("operations")
    for index, operation in enumerate(raw_operations if isinstance(raw_operations, list) else []):
        operation = operation if isinstance(operation, dict) else {"reason": operation}
        operations.append({
            "id": index + 1,
            "action": _text(operation.get("action"), "动作待补充"),
            "path": _text(operation.get("path"), "目标位置待补充"),
            "destination": _text(operation.get("destination")),
            "reason": _text(operation.get("reason"), "调整原因待补充"),
            "details": _json_value({key: value for key, value in operation.items() if key not in {"action", "path", "destination", "reason"}}),
        })
    kind = _text(plan.get("kind"), "unknown")
    title = {"init": "资料库初始化计划", "initialize": "资料库初始化计划", "collect": "资源收录计划", "update": "资源更新计划", "reindex": "导航重建计划"}.get(kind, "资料库计划核对")
    return {
        "title": title,
        "plan_id": _text(plan.get("plan_id")) or None,
        "kind": kind,
        "library": _text(plan.get("library"), "资料库位置待确认"),
        "summary": _text(plan.get("summary"), "计划摘要待补充。"),
        "operations": operations,
        "warnings": _review_notices(plan.get("warnings")),
        "conflicts": _review_notices(plan.get("conflicts")),
        "impacts": _review_notices(plan.get("impacts")),
        "current": _json_value(plan.get("current")),
        "config": _json_value(plan.get("config")),
        "extra": _json_value({key: value for key, value in plan.items() if key not in handled}),
    }


def _render(template_name: str, payload: dict, title: str) -> str:
    template = (_ASSETS / template_name).read_text(encoding="utf-8")
    markers = (_PAYLOAD_MARKER, _TITLE_MARKER, *_SHARED_MARKERS)
    if any(template.count(marker) != 1 for marker in markers):
        raise ValueError(f"模板占位符不完整：{template_name}")
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    encoded = encoded.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    encoded = encoded.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    replacements = {_TITLE_MARKER: html.escape(title, quote=True), _PAYLOAD_MARKER: encoded}
    for marker, (asset_path, element) in _SHARED_MARKERS.items():
        source = (_ASSETS / asset_path).read_text(encoding="utf-8")
        if re.search(rf"</{element}\b", source, re.IGNORECASE):
            raise ValueError(f"共享资源不能直接内联：{asset_path}")
        replacements[marker] = source
    # 只匹配原模板。数据或共享资源里的同名文字都保持原样。
    return re.sub("|".join(map(re.escape, markers)), lambda match: replacements[match[0]], template)


def render_setup(plan: dict) -> str:
    """返回只读计划核对页，保留未知计划字段供逐项查看。"""
    if not isinstance(plan, dict):
        raise TypeError("plan 必须是 dict")
    payload = _setup_data(plan)
    return _render("setup-plan.html", payload, payload["title"])

