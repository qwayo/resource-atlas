"""随资料库保存的操作历史；Markdown 是历史正文，journal 只保存续写状态。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from contextlib import nullcontext
import html
import json
import re
import subprocess
import uuid

from atlas_fs import (AtlasError, MISSING, atomic_write, catalog_snapshot, child, file_lock,
                      json_text, path_kind, read_json, safe_direntries, state_of)


SHANGHAI = timezone(timedelta(hours=8), "Asia/Shanghai")
KINDS = {"init": "初始化与配置", "setup": "初始化与配置", "collect": "收录",
         "update": "更新研究", "reindex": "重建索引", "inspect": "巡检", "recycle": "回收备份", "favorite": "修改收藏"}
MAX_SUMMARY = 500
OUTCOMES = {"started": "开始（未完成）", "success": "成功", "partial": "部分完成",
            "failed": "失败", "unchanged": "无变化", "observed": "观察记录",
            "interrupted": "未完成，等待核实", "cancelled": "已取消"}
FIELDS = {"title": "标题", "domain": "领域", "types": "类型", "fav": "收藏",
          "mode": "处理方式", "status": "处理状态", "path": "资源路径"}
STATUS_LABELS = {**OUTCOMES, "committed": "已提交", "disabled": "未开启自动提交", "not_started": "尚未执行",
                 "retained": "继续保留", "recycled": "已回收", "moved": "已移入回收目录", "pending": "待执行",
                 "complete": "完整", "full": "完整研究", "light": "轻量收录"}


class HistoryWriteError(AtlasError):
    """日志未可靠落盘，调用者必须停止后续资料修改。"""


def now():
    return datetime.now(SHANGHAI)


def task_path(root, task_id):
    if not isinstance(task_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,96}", task_id):
        raise AtlasError("任务标识应为 1 到 96 位字母、数字、横线或下划线")
    return child(root, f".atlas/journal/tasks/{task_id}.json")


def detail_path(root, task_id):
    task_path(root, task_id)  # validate the identifier before constructing either local path
    return child(root, f".atlas/journal/history/details/{task_id}.json")


def summary_path(root, task_id, kind=None):
    task_path(root, task_id)
    if kind is None:
        state_file = task_path(root, task_id)
        kind = read_json(state_file).get("kind") if path_kind(state_file) == "file" else None
    folder = "trash" if kind in {"trash", "restore"} else "tasks"
    return child(root, f".atlas/logs/{folder}/{task_id}.md")


def _bounded(value, limit=MAX_SUMMARY):
    clean = " ".join(str(value or "").split())
    return clean if len(clean) <= limit else clean[:limit - 1].rstrip() + "…"


def _summary_payload(state, event=None):
    pending = state.get("pending_event", {})
    update = pending.get("update", {}) if isinstance(pending, dict) else {}
    event = event or (pending.get("event") if isinstance(pending, dict) else None) or {}
    created = state.get("created_at") or event.get("time")
    updated = event.get("time") or state.get("updated_at") or created
    dates = set(state.get("event_dates", []))
    for day in dates.copy():
        if not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            dates.discard(day)
    if event.get("time"):
        dates.add(event["time"][:10])
    outcome = update.get("outcome", event.get("outcome", state.get("outcome", "started")))
    attempts = update.get("attempt", state.get("attempt", 0))
    initial = state.get("summary", "")
    final_phases = {"任务开始", "重试或续跑", "任务结束", "Git 提交", "巡检结果", "回收结果", "回收未完成", "计划完成", "任务收尾"}
    latest = (event.get("summary") if event.get("phase") in final_phases
              else state.get("summary") or state.get("last_summary") or initial)
    return {
        "task_id": state.get("task_id", event.get("task_id")),
        "kind": state.get("kind", event.get("kind", "task")),
        "summary": _bounded(latest),
        "created_at": created,
        "updated_at": updated,
        "event_date_range": [min(dates), max(dates)] if dates else [],
        "outcome": outcome,
        "attempt": attempts,
        "plan_count": len(state.get("plans", {})) if isinstance(state.get("plans", {}), dict) else 0,
    }


def _render_task_summary(payload):
    encoded = (json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
               .replace("<", "\\u003c").replace(">", "\\u003e"))
    kind = KINDS.get(payload.get("kind"), payload.get("kind", "管理任务"))
    status = OUTCOMES.get(payload.get("outcome"), payload.get("outcome", "未完成"))
    human = (f"`{text(payload.get('task_id', ''))}` · {text(kind)} · {text(status)} · "
             f"{text(payload.get('summary', ''))} · {text(payload.get('created_at') or '未记录')} · "
             f"更新 {text(payload.get('updated_at') or '未记录')} · {payload.get('attempt', 0)} 次尝试 · "
             f"{payload.get('plan_count', 0)} 份计划")
    return f"<!-- atlas-task-summary:{encoded} -->\n{human}\n"


def text(value):
    raw = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return html.escape(raw, quote=False).replace("\r", " ").replace("\n", " / ").replace("|", "\\|")


def field_text(value):
    if value is None:
        return "未记录"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, list):
        return "、".join(text(item) for item in value) or "无"
    return text(STATUS_LABELS.get(value, value)) if isinstance(value, str) else text(value)


def result_text(value):
    if not isinstance(value, dict):
        return text(value)
    parts = [STATUS_LABELS.get(value.get("status"), value.get("status", "已记录"))]
    if "operations" in value:
        parts.append(f"{value['operations']} 项文件操作")
    if "count" in value:
        parts.append(f"检查 {value['count']} 个资源")
    if value.get("commit"):
        parts.append(f"提交 {value['commit'][:12]}")
    for key, label in (("moved", "回收"), ("retained", "保留"), ("errors", "异常")):
        if key == "retained" and value.get("status") == "retained" and value.get("reason"):
            # 整批保留时没有逐项扫描；空明细不能显示为“保留 0 项”。
            continue
        if isinstance(value.get(key), list):
            parts.append(f"{label} {len(value[key])} 项")
    for key in ("reason", "message", "destination", "manifest"):
        if value.get(key):
            parts.append(str(value[key]))
    return text("；".join(parts))


def resource_snapshot(root, *, paths=None):
    from atlas_content import load_yaml, parse_brief, read_utf8
    if paths is None:
        config = child(root, ".atlas/config.yaml")
        collection = "collections"
        if path_kind(config) == "file":
            collection = load_yaml(read_utf8(config), str(config)).get("collections_dir", collection)
        briefs = catalog_snapshot(root, [collection])
    else:
        # 收藏只观察本次写入的简报，不随库内资源数量重复读取全部文档。
        briefs = {name: state_of(child(root, name)) for name in paths}
    state_path = child(root, ".atlas/state.json")
    state = read_json(state_path).get("resources", {}) if path_kind(state_path) == "file" else {}
    result = {}
    for name, fingerprint in briefs.items():
        if fingerprint.get("kind") != "file":
            continue
        try:
            brief = parse_brief(read_utf8(child(root, name), fingerprint), name)
            identifier = brief.metadata["id"]
            prior = state.get(identifier, {})
            row = {key: brief.metadata.get(key) for key in ("title", "domain", "types", "fav")}
            row.update(path=name.rsplit("/", 1)[0], mode=prior.get("mode"), status=prior.get("status"))
            result[identifier] = row
        except (AtlasError, OSError, KeyError, TypeError):
            # 无效简报由巡检报告；不能据此推测属性值。
            continue
    return json.loads(json.dumps(result, ensure_ascii=False, default=str))


def resource_changes(before, after, paths=None):
    rows = []
    for identifier in sorted(before.keys() | after.keys()):
        old, new = before.get(identifier, {}), after.get(identifier, {})
        if paths is not None and not any(
                name == row.get("path") or name.startswith(row.get("path", "") + "/")
                for name in paths for row in (old, new) if row.get("path")):
            continue
        changes = {key: {"before": old.get(key), "after": new.get(key)} for key in FIELDS
                   if old.get(key) != new.get(key)}
        if changes:
            rows.append({"id": identifier, "path": new.get("path", old.get("path")), "fields": changes})
    return rows


def render_event(event):
    payload = json.dumps(event, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c").replace(">", "\\u003e")
    lines = [f"<!-- atlas-event:{event['event_id']} {payload} -->",
             f"### {event['time']} · {text(event['phase'])} · {OUTCOMES.get(event['outcome'], text(event['outcome']))}",
             "", text(event.get("summary", "")), ""]
    if event.get("plan_id"):
        lines.extend([f"计划：`{event['plan_id']}`", ""])
    for row in event.get("changes", []):
        lines.append(f"- 资源 {text(row['path'])}（{text(row['id'])}）")
        for key, values in row["fields"].items():
            lines.append(f"  - {FIELDS[key]}：{field_text(values['before'])} → {field_text(values['after'])}")
    for row in event.get("files", []):
        action = {"write": "写入", "copy": "保存副本", "archive": "归档", "move-directory": "移动原目录", "git-init": "初始化 Git"}.get(row.get("action"), "变化")
        lines.append(f"- {action}：{text(row['path'])}；{text(row.get('reason', ''))}")
    for row in event.get("findings", []):
        lines.append(f"- 观察：{text(row.get('path', ''))}；{text(row.get('message', row))}")
    for key, value in event.get("results", {}).items():
        label = {"resources": "资源处理", "git": "Git 提交", "recycle": "备份回收", "logging": "日志"}.get(key, key)
        lines.append(f"- {label}：{result_text(value)}")
    return "\n".join(lines) + "\n\n"


def _append_event(root, state, event):
    # 明细落入本地执行记录。Git 使用有长度上限的任务摘要，跨日重试也使用同一份。
    path = detail_path(root, event["task_id"])
    previous = state_of(path)
    if previous == MISSING:
        rows = []
    else:
        stored = read_json(path)
        if not isinstance(stored, dict) or not isinstance(stored.get("events"), list):
            raise AtlasError("本地任务明细格式无效", path=str(path))
        rows = stored["events"]
    if not any(isinstance(row, dict) and row.get("event_id") == event["event_id"] for row in rows):
        rows.append(event)
        atomic_write(path, json_text({"task_id": event["task_id"], "events": rows}).encode("utf-8"),
                     child(root, ".atlas/work/history"), before=previous)

    pending = state.get("pending_event", {})
    if pending.get("summary_update", True):
        updated = {**state, **pending.get("update", {})}
        updated["event_dates"] = sorted(set([*state.get("event_dates", []), event["time"][:10]]))
        target = summary_path(root, event["task_id"], updated.get("kind"))
        before = state_of(target)
        summary = _render_task_summary(_summary_payload(updated, event))
        atomic_write(target, summary.encode("utf-8"), child(root, ".atlas/work/history"), before=before)


def _save(root, state):
    atomic_write(task_path(root, state["task_id"]), json_text(state).encode("utf-8"), child(root, ".atlas/work/history"))


def _flush(root, state):
    pending = state.get("pending_event")
    if pending:
        _append_event(root, state, pending["event"])
        state.update(pending["update"])
        state.pop("pending_event", None)
        _save(root, state)


def _record(root, state, phase, outcome, summary, *, terminal=False, summary_update=None, **details):
    _flush(root, state)
    if summary_update is None:
        summary_update = phase in {"任务开始", "重试或续跑", "任务结束", "巡检结果", "回收结果",
                                   "回收未完成", "计划完成", "任务收尾"}
    event_key = details.get("event_key")
    recorded_keys = state.get("recorded_keys", {})
    if event_key and event_key in recorded_keys:
        return state
    stamp = now().astimezone(SHANGHAI)
    event = {"event_id": uuid.uuid4().hex, "task_id": state["task_id"], "attempt": state["attempt"],
             "time": stamp.isoformat(timespec="seconds"), "phase": phase,
             "outcome": outcome, "summary": summary, **details}
    update = {"active": not terminal, "outcome": outcome, "updated_at": event["time"],
              "created_at": state.get("created_at") or event["time"], "last_summary": summary,
              "event_dates": sorted(set([*state.get("event_dates", []), event["time"][:10]]))}
    if event_key:
        update["recorded_keys"] = {**recorded_keys, event_key: event["event_id"]}
    state["pending_event"] = {"event": event, "update": update, "summary_update": summary_update}
    _save(root, state)
    _flush(root, state)
    return state


def begin(root, kind, summary, task_id=None):
    task_id = task_id or uuid.uuid4().hex
    path = task_path(root, task_id)
    try:
        with file_lock(child(root, ".atlas/journal/history.lock"), "操作日志正在写入", wait=True):
            state = read_json(path) if path_kind(path) == "file" else {
                "task_id": task_id, "kind": kind, "summary": summary, "attempt": 0, "log_paths": []}
            if state.get("finalization", {}).get("completed"):
                raise AtlasError("管理任务已完成；后续工作请新建任务", task_id=task_id)
            _flush(root, state)
            state["attempt"] += 1
            prepared = "finalize-prepared" in state.get("recorded_keys", {})
            return _record(root, state, "任务开始" if state["attempt"] == 1 else "重试或续跑", "started", summary,
                           summary_update=not prepared)
    except (AtlasError, OSError, ValueError) as exc:
        raise HistoryWriteError(f"无法记录任务开始：{exc}", task_id=task_id, logging="failed") from exc


def attach(root, task_id, kind, summary):
    path = task_path(root, task_id)
    if path_kind(path) == "file":
        state = read_json(path)
        if state.get("active") and not state.get("pending_event"):
            return state
    return begin(root, kind, summary, task_id)


def record(root, task_id, phase, outcome, summary, *, terminal=False, **details):
    try:
        with file_lock(child(root, ".atlas/journal/history.lock"), "操作日志正在写入", wait=True):
            state = read_json(task_path(root, task_id))
            return _record(root, state, phase, outcome, summary, terminal=terminal, **details)
    except (AtlasError, OSError, ValueError) as exc:
        raise HistoryWriteError(f"操作日志未完成写入：{exc}", task_id=task_id, logging="failed") from exc


def finish(root, task_id, outcome, summary, **details):
    if outcome not in {"success", "partial", "failed", "unchanged", "cancelled"}:
        raise AtlasError("任务结束状态无效")
    return record(root, task_id, "任务结束", outcome, summary, terminal=True, **details)


def _plan_data(plan):
    if isinstance(plan, dict):
        return plan
    data = getattr(plan, "data", None)
    if isinstance(data, dict):
        return data
    if hasattr(plan, "__dict__"):
        return vars(plan)
    raise AtlasError("无法读取管理任务计划")


def _plan_reference(plan):
    data = _plan_data(plan)
    plan_id = data.get("plan_id") or data.get("id")
    kind = data.get("kind")
    operations = data.get("operations", [])
    if not isinstance(plan_id, str) or not plan_id or not isinstance(kind, str) or not isinstance(operations, list):
        raise AtlasError("管理任务计划缺少标识、类型或操作清单")
    saved = []
    for operation in operations:
        if not isinstance(operation, dict) or not isinstance(operation.get("path"), str):
            raise AtlasError("管理任务计划操作无效", plan_id=plan_id)
        item = {key: operation[key] for key in (
            "action", "path", "reason", "before", "after", "source", "destination", "tree", "limit",
            "resource_transfer", "protected", "expected") if key in operation}
        saved.append(item)
    return {"plan_id": plan_id, "kind": kind, "entry_id": data.get("entry_id"),
            "summary": _bounded(data.get("summary", "")),
            "auto_commit": data.get("auto_commit") is True, "operations": saved, "status": "started"}


def add_plan_ref(root, task_id, plan):
    """在计划写入档案前登记任务范围。"""
    reference = _plan_reference(plan)
    try:
        with file_lock(child(root, ".atlas/journal/history.lock"), "操作日志正在写入", wait=True):
            path = task_path(root, task_id)
            if path_kind(path) != "file":
                raise AtlasError("管理任务尚未开始，不能登记计划", task_id=task_id)
            state = read_json(path)
            if state.get("finalization", {}).get("completed"):
                raise AtlasError("管理任务已完成，不能追加新计划", task_id=task_id)
            plans = state.setdefault("plans", {})
            previous = plans.get(reference["plan_id"])
            if previous is not None:
                if previous.get("operations") != reference["operations"] or previous.get("kind") != reference["kind"]:
                    raise AtlasError("同一任务中的计划内容已变化", task_id=task_id, plan_id=reference["plan_id"])
                return previous
            plans[reference["plan_id"]] = reference
            _save(root, state)
            return reference
    except (AtlasError, OSError, ValueError) as exc:
        raise HistoryWriteError(f"无法登记任务计划：{exc}", task_id=task_id,
                                plan_id=reference["plan_id"]) from exc


def mark_plan_applied(root, task_id, plan_id, result=None):
    """校验受影响文件和入口后登记计划结果。"""
    path = task_path(root, task_id)
    state = read_json(path)
    reference = state.get("plans", {}).get(plan_id)
    if reference is None:
        raise AtlasError("管理任务中没有该计划", task_id=task_id, plan_id=plan_id)
    validation = _validate_plan_refs(root, [reference])
    try:
        with file_lock(child(root, ".atlas/journal/history.lock"), "操作日志正在写入", wait=True):
            state = read_json(path)
            reference = state.get("plans", {}).get(plan_id)
            if reference is None:
                raise AtlasError("管理任务中没有该计划", task_id=task_id, plan_id=plan_id)
            reference["status"] = "applied"
            reference["validation"] = validation
            if result is not None:
                reference["result"] = result
            _save(root, state)
            return reference
    except (AtlasError, OSError, ValueError) as exc:
        raise HistoryWriteError(f"无法记录计划完成状态：{exc}", task_id=task_id, plan_id=plan_id) from exc


def mark_plan_abandoned(root, task_id, plan_id, reason="已确认尚未写入，计划停止"):
    """登记尚未写入且已停止的计划，供任务按部分完成收尾。"""
    try:
        with file_lock(child(root, ".atlas/journal/history.lock"), "操作日志正在写入", wait=True):
            path = task_path(root, task_id)
            state = read_json(path)
            reference = state.get("plans", {}).get(plan_id)
            if reference is None:
                return None  # 执行前核对失败时，计划可能还没有登记。
            if reference.get("status") != "applied":
                reference.update(status="stopped", stop_reason=_bounded(reason))
            _save(root, state)
            return reference
    except (AtlasError, OSError, ValueError) as exc:
        raise HistoryWriteError(f"无法记录计划停止状态：{exc}", task_id=task_id, plan_id=plan_id) from exc


def _touches(path, target):
    if not isinstance(path, str) or not isinstance(target, str):
        return False
    path, target = path.replace("\\", "/").strip("/"), target.replace("\\", "/").strip("/")
    return path == target or path.startswith(target + "/") or target.startswith(path + "/")


def _effective_operations(refs):
    ordered = [operation for ref in refs for operation in ref.get("operations", [])]
    latest = {}
    moves = []
    for index, operation in enumerate(ordered):
        if operation.get("action") == "move-directory":
            endpoints = {operation.get("path"), operation.get("destination")}
            moves = [(old_index, old) for old_index, old in moves
                     if not endpoints.intersection({old.get("path"), old.get("destination")})]
            moves.append((index, operation))
        else:
            latest[operation["path"]] = (index, operation)
    selected_paths = []
    for index, operation in latest.values():
        removed_later = any(move_index > index and _touches(operation["path"], move.get("path", ""))
                            for move_index, move in moves)
        if not removed_later:
            selected_paths.append((index, operation))
    return [operation for _, operation in sorted([*selected_paths, *moves], key=lambda pair: pair[0])]


def _validate_plan_refs(root, refs):
    import atlas_fs as fs
    operations = _effective_operations(refs)
    scope = list(dict.fromkeys(path for operation in operations
                               for path in (operation.get("path"), operation.get("destination")) if path))
    mismatches = []
    for operation in operations:
        try:
            if operation.get("resource_transfer") == "trash":
                current = _trash_transfer_state(root, operation, refs)
            else:
                current = fs.operation_state(root, operation)
            if current != operation.get("after"):
                mismatches.append({"path": operation["path"], "reason": "计划结果与当前文件状态不一致"})
        except (AtlasError, OSError, ValueError, KeyError, TypeError) as exc:
            mismatches.append({"path": operation.get("path"), "reason": str(exc)})
    if mismatches:
        raise AtlasError("管理任务的受影响文件未通过收尾核对，请沿原任务恢复", findings=mismatches)
    if not operations:
        return {"status": "validated", "paths": 0, "findings": 0}

    # 按任务影响的档案和入口校验，已有无关问题及合法待补不阻断收尾。
    from atlas_store import (CATALOG_PATH, Library, PORTAL_FILES, generated_findings, portal_findings,
                             validate_bundle, validate_links)
    library = Library(root, unconfigured=True)
    records, catalog_problems, _ = library.catalog()
    folders = set()
    for folder in records:
        if any(_touches(path, folder) for path in scope):
            folders.add(folder)
    for operation in operations:
        if operation.get("resource_transfer") == "restore" and operation.get("destination"):
            folders.add(operation["destination"])
    findings = []
    for folder in sorted(folders):
        record = records.get(folder)
        if record is None:
            if fs.path_kind(fs.child(root, folder)) == "directory":
                findings.append({"kind": "invalid_resource", "path": folder, "message": "受影响档案没有有效简报"})
            continue  # 已移入回收站的路径无需按活动档案校验。
        identifier = record["metadata"]["id"]
        result = validate_bundle(library.path(folder), library.state["resources"].get(identifier), library.limit,
                                 allow_unprocessed=True)
        findings.extend({**row, "path": f"{folder}/{row['path']}" if row.get("path") else folder}
                         for row in result["issues"])
    validation_scope = [*scope, *folders]
    findings.extend(row for row in catalog_problems
                    if any(_touches(row.get("path"), path) for path in validation_scope))
    generated = {name for name in library.state["generated"]
                 if any(_touches(name, path) for path in validation_scope)}
    findings.extend(generated_findings(library, names=generated))
    derived_names = {CATALOG_PATH, "README.md", "INDEX.md", *PORTAL_FILES}
    if any(any(_touches(name, path) for path in scope) for name in derived_names):
        findings.extend(portal_findings(library, records, check_research=False))
    for name, row in library.state["generated"].items():
        if row.get("role") == "navigation" and any(_touches(name, path) for path in scope):
            findings.extend(validate_links(library, name))
    findings = [row for row in findings if row.get("kind") != "partial"]
    if findings:
        raise AtlasError("管理任务涉及的档案或派生入口未通过校验", findings=findings)
    return {"status": "validated", "paths": len(scope), "findings": 0}


def _trash_transfer_state(root, operation, refs):
    import atlas_fs as fs
    source = fs.operation_path(root, operation)
    destination = fs.move_destination(root, operation)
    if fs.path_kind(source) != "missing":
        raise AtlasError("回收档案仍留在原位置", path=str(source))
    if fs.path_kind(destination) == "directory":
        if fs.inventory(destination, operation["limit"]) != operation["tree"]:
            raise AtlasError("回收站中的档案内容与计划不一致", path=str(destination))
        return MISSING
    if fs.path_kind(destination) != "missing":
        raise AtlasError("回收站目标路径状态异常", path=str(destination))
    reference = next((row for row in refs if any(
        item.get("path") == operation.get("path") and item.get("resource_transfer") == "trash"
        for item in row.get("operations", []))), {})
    entry_id = reference.get("entry_id")
    if not isinstance(entry_id, str):
        raise AtlasError("缺少回收条目身份，不能核对到期保全", path=str(destination))
    from atlas_backups import recycle_location
    from atlas_store import Library
    library = Library(root, unconfigured=True)
    recycle_root = recycle_location(root, library.config)
    if recycle_root is None:
        raise AtlasError("回收站档案已移出，但库外保全位置不可用", entry_id=entry_id)
    retained = fs.child(recycle_root, f"{fs.component(root.name)}-trash-{entry_id}")
    archive = fs.child(retained, "archive")
    if fs.path_kind(archive) != "directory" or fs.inventory(archive, operation["limit"]) != operation["tree"]:
        raise AtlasError("已过期档案的库外保全副本无法核对", path=str(retained), entry_id=entry_id)
    return MISSING


def _auto_commit_enabled(refs):
    has_changes = any(operation.get("action") in {"write", "copy", "archive", "move-directory"}
                      for ref in refs for operation in ref.get("operations", []))
    return has_changes and bool(refs) and all(ref.get("auto_commit") is True for ref in refs)


def _finish_state(root, task_id, *, outcome, summary, git, validation, recycle):
    state = read_json(task_path(root, task_id))
    state["active"] = False
    state["outcome"] = outcome
    state["finalization"] = {"completed": True, "outcome": outcome, "summary": summary,
                             "git": git, "validation": validation, "recycle": recycle}
    _save(root, state)


def finalize_locked(root, task_id, outcome, summary):
    """校验并收尾管理任务，调用方已持有资料库执行锁。"""
    if outcome not in {"success", "partial", "failed", "unchanged", "cancelled"}:
        raise AtlasError("任务结束状态无效")
    try:
        task_file = task_path(root, task_id)
        state = read_json(task_file)
        finalization = state.get("finalization", {})
        if finalization.get("completed"):
            return {"status": "completed", "task_id": task_id, **finalization}

        refs_map = state.get("plans", {})
        if not isinstance(refs_map, dict):
            raise AtlasError("任务计划记录格式无效", task_id=task_id)
        refs = list(refs_map.values())
        pending = [row.get("plan_id") for row in refs if row.get("status") not in {"applied", "stopped"}]
        if pending:
            raise AtlasError("任务包含尚未完成或未确认停止的计划，请先沿原任务续跑", task_id=task_id,
                             pending_plans=pending)
        if outcome in {"success", "unchanged"}:
            pending = [row["plan_id"] for row in refs if row.get("status") != "applied"]
            if pending:
                raise AtlasError("任务包含尚未完成或未核实的计划，请先续跑原任务", task_id=task_id,
                                 pending_plans=pending)
        applicable_refs = [row for row in refs if row.get("status") == "applied"]
        validation = _validate_plan_refs(root, applicable_refs) if outcome in {"success", "partial", "unchanged"} else {
            "status": "not_required", "paths": 0, "findings": 0}

        # 提交前写入本次摘要，实际提交结果记录在本地执行明细。
        attempt = state.get("git_attempt", 0) + 1
        with file_lock(child(root, ".atlas/journal/history.lock"), "操作日志正在写入", wait=True):
            state = read_json(task_file)
            state["git_attempt"] = attempt
            _save(root, state)
        record(root, task_id, "任务结束", outcome, summary, terminal=False,
               results={"resources": {"status": outcome, "plans": len(refs)}, "validation": validation},
               event_key="finalize-prepared")

        git = {"status": "disabled" if refs else "not_started"}
        if outcome in {"success", "partial", "unchanged"} and _auto_commit_enabled(applicable_refs):
            import atlas_fs as fs
            aggregate = {"task_id": task_id, "kind": state.get("kind", "task"), "plan_id": task_id,
                         "plans": applicable_refs,
                         "operations": [operation for ref in applicable_refs for operation in ref.get("operations", [])]}
            task_work = child(root, f".atlas/work/tasks/{task_id}")
            extra = [summary_path(root, task_id, state.get("kind")).relative_to(root).as_posix()]
            try:
                git = fs.git_commit(root, aggregate, task_work, extra_paths=extra)
            except (AtlasError, OSError, ValueError, subprocess.SubprocessError) as exc:
                git = {"status": "failed", "message": str(exc), **getattr(exc, "details", {})}
                record(root, task_id, "Git 提交", "failed", "资料已验证，但本地提交失败；可沿原任务重试",
                       terminal=False, results={"git": git}, summary_update=False,
                       event_key=f"git-failed:{attempt}")
                with file_lock(child(root, ".atlas/journal/history.lock"), "操作日志正在写入", wait=True):
                    saved = read_json(task_file)
                    saved["active"] = True
                    saved["git_result"] = git
                    saved["finalization"] = {"completed": False, "outcome": "partial", "summary": summary,
                                             "git": git, "validation": validation}
                    _save(root, saved)
                raise AtlasError(str(exc), task_id=task_id, git=git,
                                 resources={"status": outcome}, validation=validation) from exc

        recycle = {"status": "not_required", "moved": [], "errors": []}
        prior_recycle = [ref.get("result", {}).get("recycle") for ref in applicable_refs
                         if not ref.get("auto_commit")]
        prior_recycle = [row for row in prior_recycle if row]
        if len(prior_recycle) == 1:
            recycle = prior_recycle[0]
        elif prior_recycle:
            recycle = {"status": "per_plan", "plans": prior_recycle}
        if git.get("status") == "committed" and any(ref.get("kind") != "favorite" for ref in applicable_refs):
            try:
                from atlas_backups import recycle_backups
                from atlas_store import Library
                config = Library(root, unconfigured=True).config
                marker = child(root, ".atlas/journal/history/backup-sweep.json")
                first_sweep = state_of(marker) == MISSING

                def notify(phase, row):
                    record(root, task_id, phase, "success" if row.get("status") == "moved" else "started",
                           row.get("source", ""), results={"recycle": row}, summary_update=False)

                recycle = recycle_backups(root, config,
                                           plan_ids=None if first_sweep else [row["plan_id"] for row in applicable_refs],
                                           notify=notify)
                if first_sweep and not recycle.get("errors") and "reason" not in recycle:
                    atomic_write(marker, json_text({"completed": True, "task_id": task_id}).encode("utf-8"),
                                 child(root, ".atlas/work/history"))
            except (AtlasError, OSError, ValueError, subprocess.SubprocessError) as exc:
                recycle = getattr(exc, "details", {}).get("recycle") or {
                    "status": "partial", "moved": [], "errors": [{"message": str(exc)}]}

        try:
            record(root, task_id, "任务收尾", outcome, summary, terminal=True,
                   results={"git": git, "validation": validation, "recycle": recycle}, summary_update=False,
                   event_key="finalized")
        except HistoryWriteError as exc:
            raise HistoryWriteError(f"任务已收尾，但本地结果记录未完成：{exc}", task_id=task_id,
                                    git=git, validation=validation) from exc
        _finish_state(root, task_id, outcome=outcome, summary=summary, git=git,
                      validation=validation, recycle=recycle)
        return {"status": "completed", "task_id": task_id, "outcome": outcome,
                "git": git, "validation": validation, "recycle": recycle}
    except HistoryWriteError:
        raise
    except (AtlasError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        if isinstance(exc, AtlasError):
            raise
        raise AtlasError(f"管理任务收尾失败：{exc}", task_id=task_id) from exc


def unfinished(root, *, exclude=None):
    result = []
    for path in safe_direntries(child(root, ".atlas/journal/tasks")):
        if path.suffix != ".json" or path_kind(path) != "file":
            continue
        state = read_json(path)
        if state.get("task_id") != exclude and (state.get("active") or state.get("pending_event")):
            result.append({"kind": "unfinished_task", "path": path.relative_to(root).as_posix(),
                           "task_id": state["task_id"], "message": "任务尚未结束，请结合计划恢复记录核实；不据此推定执行失败"})
    return result


def _read_summary(path):
    if path_kind(path) != "file":
        return None
    first = path.read_text(encoding="utf-8").splitlines()[:1]
    prefix = "<!-- atlas-task-summary:"
    if not first or not first[0].startswith(prefix) or not first[0].endswith(" -->"):
        return None
    try:
        value = json.loads(first[0][len(prefix):-4])
    except (ValueError, TypeError):
        return None
    return value if isinstance(value, dict) else None


def _legacy_events(path):
    if path_kind(path) != "file":
        return []
    rows = []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.startswith("<!-- atlas-event:") and line.rstrip().endswith(" -->"):
                raw = line[len("<!-- atlas-event:"):].rstrip()[:-4]
                _, _, payload = raw.partition(" ")
                try:
                    event = json.loads(payload)
                except (ValueError, TypeError):
                    continue
                if isinstance(event, dict):
                    rows.append(event)
    return rows


def _legacy_task_summaries(events):
    grouped = {}
    for event in events:
        key = event.get("task_id") or event.get("event_id") or "legacy"
        grouped.setdefault(key, []).append(event)
    rows = []
    for task_id, events in grouped.items():
        events.sort(key=lambda row: row.get("time", ""))
        last = next((row for row in reversed(events) if row.get("phase") in {"任务结束", "任务收尾"}), events[-1])
        phases = list(dict.fromkeys(row.get("phase", "操作") for row in events))
        rows.append({"task_id": task_id, "created_at": events[0].get("time"),
                     "updated_at": events[-1].get("time"), "outcome": last.get("outcome"),
                     "summary": _bounded(last.get("summary", "")), "event_count": len(events),
                     "phases": phases[:8], "phase_count": len(phases)})
    rows.sort(key=lambda row: row.get("created_at") or "")
    return rows


def query_date(root, date):
    """按日期返回新旧任务摘要。"""
    if not isinstance(date, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        raise AtlasError("日期应使用 YYYY-MM-DD")
    try:
        datetime.strptime(date, "%Y-%m-%d")
    except ValueError as exc:
        raise AtlasError("日期无效") from exc
    summaries = []
    recorded = set()
    for path in safe_direntries(child(root, ".atlas/journal/tasks")):
        if path.suffix != ".json" or path_kind(path) != "file":
            continue
        try:
            state = read_json(path)
        except (AtlasError, OSError, ValueError):
            continue
        task_id = state.get("task_id")
        if date in state.get("event_dates", []) and isinstance(task_id, str):
            row = _read_summary(summary_path(root, task_id, state.get("kind")))
            if row:
                summaries.append(row)
                recorded.add(task_id)
    # 跨设备复制后可能只保留摘要，以摘要日期范围补充本地执行日期。
    for folder in ("tasks", "trash"):
        for path in safe_direntries(child(root, f".atlas/logs/{folder}")):
            if path.suffix != ".md":
                continue
            row = _read_summary(path)
            span = row.get("event_date_range", []) if row else []
            if row and row.get("task_id") not in recorded and span and span[0] <= date <= span[-1]:
                summaries.append(row)
    daily = child(root, f".atlas/logs/{date[:4]}/{date[5:7]}/{date}.md")
    legacy = _legacy_task_summaries(_legacy_events(daily))
    return {"date": date, "tasks": sorted(summaries, key=lambda row: row.get("created_at") or ""),
            "legacy_tasks": legacy[:200], "legacy_task_count": len(legacy),
            "legacy_tasks_truncated": max(0, len(legacy) - 200)}


def task_details(root, task_id):
    state_file = task_path(root, task_id)
    state = read_json(state_file) if path_kind(state_file) == "file" else None
    details_file = detail_path(root, task_id)
    details = read_json(details_file).get("events", []) if path_kind(details_file) == "file" else []
    legacy = []
    for name in (state or {}).get("log_paths", []):
        if isinstance(name, str):
            legacy.extend(row for row in _legacy_events(child(root, name)) if row.get("task_id") == task_id)
    summary = _read_summary(summary_path(root, task_id, (state or {}).get("kind")))
    if state is None and summary is None:
        summary = _read_summary(summary_path(root, task_id, "trash"))
        if summary is None:
            logs = child(root, ".atlas/logs")
            for year in safe_direntries(logs):
                if not re.fullmatch(r"\d{4}", year.name) or path_kind(year) != "directory":
                    continue
                for month in safe_direntries(year):
                    if not re.fullmatch(r"\d{2}", month.name) or path_kind(month) != "directory":
                        continue
                    for path in safe_direntries(month):
                        if re.fullmatch(fr"{year.name}-{month.name}-\d{{2}}\.md", path.name):
                            legacy.extend(row for row in _legacy_events(path) if row.get("task_id") == task_id)
    return {"task": state, "summary": summary, "details": details,
            "legacy_events": legacy}


def resource_scope(snapshot, paths):
    if paths is None:
        return snapshot
    folders = {name.rsplit("/", 1)[0] for name in paths}
    return {identifier: row for identifier, row in snapshot.items() if row.get("path") in folders}


def observed_resources(root, *, paths=None):
    path = child(root, ".atlas/journal/history/observed-resources.json")
    return resource_scope(read_json(path), paths) if path_kind(path) == "file" else None


def remember_resources(root, snapshot, *, paths=None):
    try:
        with file_lock(child(root, ".atlas/journal/history.lock"), "操作日志正在写入", wait=True):
            if paths is not None:
                previous = observed_resources(root)
                if previous is None:
                    # 局部观察不能冒充全库基线；下次巡检仍负责建立完整记录。
                    return
                affected = resource_scope(previous, paths)
                snapshot = {**{key: row for key, row in previous.items() if key not in affected}, **snapshot}
            atomic_write(child(root, ".atlas/journal/history/observed-resources.json"), json_text(snapshot).encode("utf-8"),
                         child(root, ".atlas/work/history"))
    except (AtlasError, OSError) as exc:
        raise HistoryWriteError(f"无法保存观察基线：{exc}", logging="failed") from exc


def _inspection_summary(result, *, detailed):
    if detailed:
        return result
    git = result.get("git", {})
    git_summary = {key: value for key, value in git.items() if key != "changes"}
    git_summary["change_count"] = len(git.get("changes", []))
    counts = {}
    for row in result.get("findings", []):
        kind = row.get("kind", "finding")
        counts[kind] = counts.get(kind, 0) + 1
    return {key: result.get(key) for key in ("status", "library", "resources", "processor_drift", "git", "config")
            if key in result} | {"finding_count": len(result.get("findings", [])),
                                 "git": git_summary,
                                 "finding_kinds": counts,
                                 "observed_change_count": len(result.get("observed_changes", [])),
                                 "read_only": result.get("read_only", True),
                                 "logging": result.get("logging", {"status": "not_recorded"})}


def inspect_library(root, inspect_contents, task_id=None, *, detailed=False, log=False):
    from atlas_fs import apply_lock
    should_log = bool(task_id or log)
    lock = apply_lock(root) if should_log else nullcontext()
    with lock:
        task = (attach(root, task_id, "inspect", "巡检资料库") if task_id else
                begin(root, "inspect", "巡检资料库")) if should_log else None
        identifier = task["task_id"] if task else None
        try:
            result = inspect_contents(root)
            result["findings"].extend(unfinished(root, exclude=identifier))
            before = observed_resources(root)
            after = resource_snapshot(root)
            changes = resource_changes(before, after) if before is not None else []
            # 管理文件的 Git 变化不构成资源变化，也不引发新一轮重建。
            findings = list(result["findings"])
            findings.extend({"path": row["path"], "message": f"Git 工作区状态 {row['status']}（发现时的状态）"}
                            for row in result["git"].get("changes", []) if not row["path"].startswith(".atlas/"))
            outcome = "success" if findings or changes else "unchanged"
            result["findings"] = findings
            result["observed_changes"] = changes
            result["read_only"] = not should_log
            details = {"changes": changes, "findings": findings,
                       "results": {"resources": {"status": outcome, "count": result["resources"]}}}
            if should_log:
                if task_id:
                    record(root, identifier, "巡检结果", outcome, "记录发现时的变化，不推测外部修改时间", **details)
                else:
                    finish(root, identifier, outcome, "记录发现时的变化，不推测外部修改时间", **details)
                remember_resources(root, after)
                result["logging"] = {"status": "recorded", "task_id": identifier,
                                     "paths": [summary_path(root, identifier).relative_to(root).as_posix()]}
            else:
                result["logging"] = {"status": "not_recorded"}
            return _inspection_summary(result, detailed=detailed)
        except (AtlasError, OSError, ValueError) as exc:
            if should_log and not isinstance(exc, HistoryWriteError):
                record(root, identifier, "巡检失败", "failed", str(exc), terminal=not task_id)
            raise


def recycle_library(root, config, task_id=None):
    from atlas_fs import apply_lock
    from atlas_backups import recycle_backups
    with apply_lock(root):
        task = attach(root, task_id, "recycle", "集中核对历史执行备份") if task_id else begin(root, "recycle", "集中核对历史执行备份")
        identifier = task["task_id"]
        result = None
        try:
            def notify(phase, row):
                record(root, identifier, phase, "success" if row["status"] == "moved" else "started",
                       row["source"], results={"recycle": row})
            result = recycle_backups(root, config, notify=notify)
            outcome = "partial" if result["errors"] else "success" if result["moved"] else "unchanged"
            record(root, identifier, "回收结果", outcome, "未满足条件的备份继续保留",
                   terminal=not task_id, results={"recycle": result})
            return {**result, "task_id": identifier}
        except (AtlasError, OSError, ValueError, subprocess.SubprocessError) as exc:
            details = dict(getattr(exc, "details", {}))
            if result is not None:
                details["recycle"] = result
            if isinstance(exc, HistoryWriteError):
                raise HistoryWriteError(str(exc), **details) from exc
            try:
                record(root, identifier, "回收未完成", "partial", str(exc), terminal=not task_id,
                       results={"recycle": details["recycle"]} if "recycle" in details else {})
            except HistoryWriteError as log_exc:
                details.update(logging="failed", logging_message=str(log_exc))
            raise AtlasError(str(exc), **details) from exc
