"""资料计划的执行、续跑、停止和收藏请求交接。"""

from __future__ import annotations

from pathlib import Path
import re
import subprocess

import atlas_backups as backups
import atlas_fs as fs
import atlas_history as history


_REQUEST = ".atlas/journal/favorite-request.json"
_PLAN_KINDS = {"init", "collect", "update", "reindex", "favorite"}
_PLAN_ID = re.compile(r"[0-9a-f]{64}")
_ERRORS = (fs.AtlasError, OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError, RecursionError)


def _is_plan_id(value):
    return isinstance(value, str) and _PLAN_ID.fullmatch(value) is not None


def _read_plan(plan_file, approved):
    plan_file = fs.checked(fs.absolute(plan_file))
    try:
        plan = fs.read_json(plan_file)
    except RecursionError as exc:
        raise fs.AtlasError("计划文件的 JSON 层级过深", path=str(plan_file)) from exc
    if not isinstance(plan, dict) or type(plan.get("schema_version")) is not int or plan["schema_version"] != fs.PLAN_VERSION:
        raise fs.AtlasError("计划文件的版本不受支持")
    recorded_id = plan.get("plan_id")
    contents = {key: value for key, value in plan.items() if key != "plan_id"}
    try:
        matches = _is_plan_id(recorded_id) and recorded_id == approved and recorded_id == fs.digest(contents)
    except (ValueError, RecursionError) as exc:
        raise fs.AtlasError("无法核对计划内容", path=str(plan_file)) from exc
    if not matches:
        raise fs.AtlasError("计划内容或批准标识不匹配，请核对当前计划")
    root = fs.checked(fs.absolute(plan.get("library")))
    if root == root.parent:
        raise fs.AtlasError("资料库不能使用盘符或文件系统根目录")
    if fs.within(plan_file, root):
        raise fs.AtlasError("请把应用计划存放在资料库外", path=str(plan_file))
    kind = plan.get("kind")
    if (not isinstance(kind, str) or kind not in _PLAN_KINDS or not isinstance(plan.get("summary"), str)
            or not isinstance(plan.get("config"), dict) or type(plan.get("auto_commit", False)) is not bool
            or not isinstance(plan.get("conflicts", []), list)):
        raise fs.AtlasError("计划类型、配置或摘要无效", plan_id=recorded_id)
    for field in ("operations", "guards"):
        if not isinstance(plan.get(field), list) or any(not isinstance(row, dict) for row in plan[field]):
            raise fs.AtlasError(f"计划字段 {field} 无效", plan_id=recorded_id)
    if any("resource_transfer" in row for row in plan["operations"]):
        raise fs.AtlasError("回收站操作须经本机资料库入口执行")
    scope = _favorite_scope(root, plan) if kind == "favorite" else None
    return plan_file, root, plan, scope


def _favorite_scope(root, plan):
    if plan.get("auto_commit"):
        raise fs.AtlasError("收藏计划不能自动提交 Git", plan_id=plan["plan_id"])
    collection = fs.component(plan["config"].get("collections_dir"))
    if fs.path_key(collection) in fs.RESERVED_ROOT:
        raise fs.AtlasError("收藏计划的集合位置无效", plan_id=plan["plan_id"])
    allowed = {fs.CATALOG_PATH, ".atlas/state.json", f"{collection}/favorites.md"}
    non_resources = fs.RESERVED_ROOT | {fs.path_key(collection)}
    briefs = set()

    def target(name, allowed_names):
        parts = fs.relative(name).parts
        if name in allowed_names:
            return
        if len(parts) != 3 or parts[-1] != "brief.md" or fs.path_key(parts[0]) in non_resources:
            raise fs.AtlasError("收藏计划包含超出收藏范围的路径", path=name)
        briefs.add(name)

    def fingerprint(state):
        return (state == fs.MISSING or (isinstance(state, dict) and set(state) == {"kind", "sha256", "bytes"}
                and state["kind"] == "file" and _is_plan_id(state["sha256"])
                and type(state["bytes"]) is int and state["bytes"] >= 0))

    names = set()
    for operation in plan["operations"]:
        if operation.get("action") != "write":
            raise fs.AtlasError("收藏计划只允许写入简报及其派生文件", path=operation.get("path"))
        name = operation.get("path")
        target(name, allowed)
        content = operation.get("content")
        key = fs.path_key(name)
        if (key in names or not fingerprint(operation.get("before")) or not isinstance(operation.get("reason"), str)
                or not isinstance(content, str) or operation.get("after") != fs.file_state(content.encode("utf-8"))):
            raise fs.AtlasError("收藏计划的写入步骤无效", path=name)
        names.add(key)
    for guard in plan["guards"]:
        path = fs.absolute(guard.get("path"))
        if guard.get("mode") != "path" or not fs.within(path, root):
            raise fs.AtlasError("收藏计划只能核对目标简报及其相关文件", path=str(path))
        target(path.relative_to(root).as_posix(), allowed | {".atlas/config.yaml"})
        snapshot = guard.get("snapshot")
        if (not isinstance(snapshot, dict) or set(snapshot) != {""} or not fingerprint(snapshot[""])
                or not isinstance(guard.get("role"), str) or type(guard.get("limit")) is not int
                or guard["limit"] < 1 or not isinstance(guard.get("collection_dirs"), list)):
            raise fs.AtlasError("收藏计划的核对依据无效", path=str(path))
    if len(briefs) != 1:
        raise fs.AtlasError("收藏计划必须对应一个资源简报", plan_id=plan["plan_id"])
    return tuple(briefs)


def _read_record(path):
    kind = fs.path_kind(fs.checked(path))
    if kind == "missing":
        return None
    if kind != "file":
        raise fs.AtlasError("执行记录不是常规文件", path=str(path))
    try:
        record = fs.read_json(path)
    except RecursionError as exc:
        raise fs.AtlasError("执行记录的 JSON 层级过深", path=str(path)) from exc
    if not isinstance(record, dict):
        raise fs.AtlasError("执行记录必须是对象", path=str(path))
    return record


def _journal_path(root, plan_id):
    return root / ".atlas" / "journal" / f"{plan_id}.json"


def _phase(record):
    if record is None:
        return "unattempted"
    if "state" in record:
        return record["state"]
    if record["finished"]:
        return "complete" if record.get("tail_finished", True) else "tail"
    return "writing" if record["completed"] or record["pending"] is not None else "unattempted"


def _read_journal(root, plan_id, count=None):
    path = _journal_path(root, plan_id)
    record = _read_record(path)
    if record is None:
        return None

    def invalid():
        return fs.AtlasError("执行记录与计划不一致或状态无效", journal=str(path), plan_id=plan_id)

    if not _is_plan_id(plan_id) or record.get("plan_id") != plan_id or type(record.get("finished")) is not bool:
        raise invalid()
    completed = record.get("completed")
    if not isinstance(completed, list) or any(type(step) is not int or step != index for index, step in enumerate(completed)):
        raise invalid()
    pending = record.get("pending")
    if "pending" not in record or (pending is not None and (type(pending) is not int or pending != len(completed))):
        raise invalid()
    finished = record["finished"]
    if (type(record.get("tail_finished", finished)) is not bool or (record.get("tail_finished") and not finished)
            or (finished and pending is not None)
            or (count is not None and (len(completed) + (pending is not None) > count
                                      or (finished and len(completed) != count)))):
        raise invalid()
    if "state" in record and (record["state"] not in ("stopping", "stopped") or finished or completed or pending is not None
                              or not isinstance(record.get("last_error"), str)):
        raise invalid()
    owner = record.get("task_owner")
    if ("task_owner" in record and owner not in ("plan", "external")) or (owner is not None and not record.get("task_id")):
        raise invalid()
    if "task_id" in record:
        history.task_path(root, record["task_id"])
    before = record.get("resource_before", {})
    if not isinstance(before, dict) or any(not isinstance(row, dict) for row in before.values()):
        raise invalid()
    for field in ("resources", "git", "recycle"):
        if field in record and (not isinstance(record[field], dict) or not isinstance(record[field].get("status"), str)):
            raise invalid()
    if "last_error" in record and not isinstance(record["last_error"], str):
        raise invalid()
    if "task_finalization" in record and type(record["task_finalization"]) is not bool:
        raise invalid()
    if _phase(record) == "tail" and (not isinstance(record.get("resources"), dict)
                                     or record["resources"].get("status") not in ("success", "unchanged")
                                     or not isinstance(record.get("git"), dict)):
        raise invalid()
    if "tail_result_ready" in record and (record["tail_result_ready"] is not True or _phase(record) != "tail"
                                         or not isinstance(record.get("recycle"), dict)
                                         or not isinstance(record["recycle"].get("errors"), list)):
        raise invalid()
    return record


def _read_favorite_journal(root, plan_id, count):
    record = _read_journal(root, plan_id, count)
    if _phase(record) in ("unattempted", "stopping", "stopped"):
        backup = fs.checked(root / ".atlas" / "backups" / plan_id)
        missing_record_paths = (fs.checked(root / ".atlas" / "work" / plan_id), history.task_path(root, plan_id))
        if fs.path_kind(backup) != "missing" or (record is None and any(fs.path_kind(path) != "missing" for path in missing_record_paths)):
            raise fs.AtlasError("执行记录缺失或与已有恢复材料不一致，不能确认收藏未尝试写入",
                                journal=str(_journal_path(root, plan_id)), plan_id=plan_id)
    return record


def _read_request(root):
    marker = root / _REQUEST
    request = _read_record(marker)
    if request is not None and (not _is_plan_id(request.get("plan_id")) or type(request.get("pending")) is not bool
                                or not isinstance(request.get("plan"), str) or not Path(request["plan"]).is_absolute()):
        raise fs.AtlasError("收藏请求记录无效，请核对操作日志", path=str(marker))
    return request


def _saved_favorite(root, request):
    plan_file, saved_root, plan, scope = _read_plan(request["plan"], request["plan_id"])
    if saved_root != root or scope is None:
        raise fs.AtlasError("收藏恢复计划与当前资料库或操作类型不一致", plan_id=request["plan_id"])
    return plan_file, plan, scope


def _save_request(root, request, *, pending):
    fs.atomic_write(fs.child(root, _REQUEST), fs.json_text({**request, "pending": pending}).encode("utf-8"))


def _verify_preconditions(root, plan, journal):
    operations = plan["operations"]
    completed = journal["completed"]
    pending = journal["pending"]
    guidance = "，请核对当前内容后续跑原计划" if completed or pending is not None else "，请重新规划"
    known = set()
    progressed = []
    for index, operation in enumerate(operations):
        target = fs.check_operation(root, operation)
        key = fs.path_key(operation["path"])
        if key in known:
            raise fs.AtlasError(f"计划多次写入同一路径 {operation['path']}")
        known.add(key)
        actual = fs.operation_state(root, operation)
        before, after = operation["before"], operation["after"]
        if index in completed:
            expected = [after]
        elif index == pending:
            expected = [before, after]
        else:
            expected = [before]
        if actual not in expected:
            raise fs.AtlasError("计划目标已变化" + guidance, path=operation["path"],
                             expected=expected, actual=actual)
        if index in completed or index == pending:
            progressed.append((target, operation, index == pending, actual == after))
            if before.get("kind") == "file" and actual == after and before != after:
                saved = fs.backup_path(root, plan["plan_id"], operation["path"])
                if fs.state_of(saved) != before:
                    raise fs.AtlasError("已执行步骤缺少应有的恢复副本", path=str(saved))
    for guard in plan["guards"]:
        path = fs.absolute(guard["path"])
        actual = fs.snapshot(path, guard["mode"], limit=guard["limit"],
                          collection_dirs=guard["collection_dirs"])
        expected = dict(guard["snapshot"])
        for target, operation, is_pending, applied in progressed:
            if operation["action"] == "move-directory":
                destination = fs.move_destination(root, operation)
                fs.overlay_move(expected, guard, path, target, destination, operation["tree"], actual, applied)
            elif fs.within(target, path):
                fs.step_overlay(expected, target.relative_to(path).parts, guard, operation["after"], actual, is_pending)
        if guard["mode"] not in {"path", "kind"}:
            expected = {key: entry for key, entry in expected.items() if entry != fs.MISSING}
        if actual != expected:
            changed = sorted(key for key in actual.keys() | expected.keys()
                             if actual.get(key) != expected.get(key))
            raise fs.AtlasError("计划输入已变化" + guidance, input=guard["path"],
                             role=guard["role"], changed=changed[:30], changed_count=len(changed))


class _Execution:
    def __init__(self, root, plan, scope):
        self.root = root
        self.plan = plan
        self.plan_id = plan["plan_id"]
        self.operations = plan["operations"]
        self.scope = scope
        self.favorite = plan["kind"] == "favorite"
        self.path = _journal_path(root, self.plan_id)
        self.work = fs.checked(root / ".atlas" / "work" / self.plan_id)
        self.record = self._read()
        self.journal = self.record or {"plan_id": self.plan_id, "completed": [], "pending": None, "finished": False}
        self.task_finalization = self.journal.get("task_finalization", not self.favorite and self.phase == "unattempted")
        self.attempted_write = False
        self.task_started = False
        self.resources = self.journal.get("resources", {"status": "pending"})
        self.recycle = self.journal.get("recycle", {"status": "retained", "reason": "尚未完成任务收尾"})

    def _read(self):
        reader = _read_favorite_journal if self.favorite else _read_journal
        return reader(self.root, self.plan_id, len(self.operations))

    @property
    def phase(self):
        return _phase(self.journal)

    def _checkpoint(self, **fields):
        update = {**self.journal, **fields}
        if fields.get("tail_finished"):
            for key in ("last_error", "resource_before", "tail_result_ready"):
                update.pop(key, None)
        fs.atomic_write(self.path, fs.json_text(update).encode("utf-8"), self.work)
        self.journal = update

    def _task(self, requested):
        recorded = self.journal.get("task_id")
        if requested and recorded and requested != recorded:
            raise fs.AtlasError("恢复计划时需要沿用原任务标识", task_id=recorded)
        self.identifier = recorded or requested or self.plan_id
        self.owned = self.journal.get("task_owner") == "plan" if "task_owner" in self.journal else (
            recorded == self.plan_id if recorded else not requested)
        history.task_path(self.root, self.identifier)

    def _start_task(self):
        if self.favorite:
            self._favorite_task_state()
        if self.owned:
            history.begin(self.root, self.plan["kind"], self.plan["summary"], self.identifier)
        else:
            history.attach(self.root, self.identifier, self.plan["kind"], self.plan["summary"])
        self.task_started = True

    def _favorite_task_state(self):
        try:
            task = _read_record(history.task_path(self.root, self.identifier))
            if task is None:
                if self.phase in ("writing", "tail"):
                    raise fs.AtlasError("已有写入进度，但任务记录缺失")
            elif (task.get("task_id") != self.identifier or not isinstance(task.get("log_paths"), list)
                  or any(not isinstance(path, str) for path in task["log_paths"])
                  or type(task.get("attempt")) is not int or task["attempt"] < 1
                  or not isinstance(task.get("recorded_keys", {}), dict)):
                raise fs.AtlasError("任务记录与收藏计划不一致")
        except _ERRORS as exc:
            raise history.HistoryWriteError(f"无法确认收藏的原任务记录：{exc}", task_id=self.identifier) from exc
        return task

    def _progress_result(self):
        return {"status": "partial" if self.attempted_write or self.phase != "unattempted" else "failed",
                "completed_steps": len(self.journal["completed"]), "pending_step": self.journal["pending"]}

    def _preflight(self):
        try:
            if self.plan.get("conflicts"):
                raise fs.AtlasError("计划包含需先解决的冲突", conflicts=self.plan["conflicts"])
            _verify_preconditions(self.root, self.plan, self.journal)
        except _ERRORS as exc:
            resources = {**self._progress_result(), "new_mutations": False}
            logging = {"status": "not_started", "task_id": self.identifier}
            if not self.favorite or self.phase != "unattempted":
                try:
                    self._start_task()
                    history.record(self.root, self.identifier, "执行前核对", "failed", str(exc), terminal=self.owned,
                                   plan_id=self.plan_id, results={"resources": resources, "git": {"status": "not_started"}})
                    logging["status"] = "recorded"
                except _ERRORS as log_exc:
                    logging.update(status="failed", message=str(log_exc))
            raise fs.AtlasError(str(exc), **{**getattr(exc, "details", {}), "plan_id": self.plan_id,
                                           "resources": resources, "logging": logging}) from exc

    def _run_steps(self):
        root, plan, identifier = self.root, self.plan, self.identifier
        current = history.resource_snapshot(root, paths=self.scope)
        resuming = self.phase == "writing"
        if "resource_before" not in self.journal:
            if resuming:
                history.record(root, identifier, "恢复核对", "observed",
                               "旧恢复记录没有执行前属性快照，仅记录本次可核实的变化", plan_id=self.plan_id,
                               event_key=f"{self.plan_id}:baseline")
            self._checkpoint(resource_before=current)
        before = self.journal["resource_before"]
        observed = history.observed_resources(root, paths=self.scope) if not resuming else None
        if observed is not None:
            changes = history.resource_changes(observed, current)
            if changes:
                history.record(root, identifier, "执行前观察", "observed", "发现此前记录之后的外部属性变化",
                               changes=changes, event_key=f"{self.plan_id}:observe")
        for index, operation in enumerate(self.operations):
            was_completed = index < len(self.journal["completed"])
            if not was_completed:
                self._checkpoint(pending=index)
                self.attempted_write = True
                fs.execute_step(root, self.plan_id, operation, self.work)
                self._checkpoint(completed=[*self.journal["completed"], index], pending=None)
            if not self.task_finalization and operation["action"] != "mkdir":
                # 文件步骤与日志分别落盘。续跑可补齐日志，稳定键避免重复记录。
                summary = "续跑核对已完成步骤，补记结果" if was_completed else "已执行并保留步骤恢复记录"
                history.record(root, identifier, "文件变更", "success", summary, plan_id=self.plan_id,
                               event_key=f"{self.plan_id}:file:{index}",
                               files=[{key: operation[key] for key in ("action", "path", "reason")}])
        if self.task_finalization and self.operations:
            files = [{key: operation[key] for key in ("action", "path", "reason")}
                     for operation in self.operations if operation["action"] != "mkdir"]
            history.record(root, identifier, "文件变更", "success", f"已核对 {len(files)} 项文件操作",
                           plan_id=self.plan_id, event_key=f"{self.plan_id}:files", files=files)
        after = history.resource_snapshot(root, paths=self.scope)
        self.resources = {"status": "success" if self.operations else "unchanged", "operations": len(self.operations)}
        history.record(root, identifier, "资源处理", self.resources["status"], "本计划文件操作已完成",
                       plan_id=self.plan_id, event_key=f"{self.plan_id}:resources",
                       changes=history.resource_changes(before, after, [name for item in self.operations
                                                        for name in (item["path"], item.get("destination")) if name]),
                       results={"resources": self.resources})
        history.remember_resources(root, after, paths=self.scope)
        self.git = {"status": "disabled"}
        if self.task_finalization:
            _verify_preconditions(root, plan, self.journal)
            self.git = {"status": "pending" if plan.get("auto_commit") else "disabled"}
            self._checkpoint(resources=self.resources, git=self.git, finished=True, tail_finished=False)
            return
        if plan.get("auto_commit"):
            _verify_preconditions(root, plan, self.journal)
            current_task = fs.read_json(history.task_path(root, identifier))
            try:
                self.git = fs.git_commit(root, plan, self.work, extra_paths=current_task["log_paths"])
            except _ERRORS as exc:
                self.git = {"status": "failed", "message": str(exc)}
                raise
        history.record(root, identifier, "Git 提交", "success" if self.git["status"] == "committed" else "unchanged",
                       "本地提交结果；后续日志追加留待后续提交", results={"git": self.git}, event_key=f"{self.plan_id}:git")
        self._checkpoint(resources=self.resources, git=self.git, finished=True, tail_finished=False)

    def _recycle_backups(self):
        if self.favorite:
            return {"status": "retained", "errors": [], "reason": "本次仅修改收藏，恢复副本继续保留"}

        def notify(phase, row):
            history.record(self.root, self.identifier, phase, "success" if row["status"] == "moved" else "started",
                           row["source"], results={"recycle": row}, summary_update=False)

        marker = fs.child(self.root, ".atlas/journal/history/backup-sweep.json")
        first = fs.state_of(marker) == fs.MISSING
        recycle = backups.recycle_backups(self.root, self.plan["config"],
                                          plan_ids=None if first else [self.plan_id], notify=notify)
        if first and not recycle["errors"] and "reason" not in recycle:
            fs.atomic_write(marker, fs.json_text({"completed": True, "task_id": self.identifier}).encode("utf-8"), self.work)
        return recycle

    def _finish_tail(self):
        if not self.journal.get("tail_result_ready"):
            if self.task_finalization and self.plan.get("auto_commit"):
                self.recycle = {"status": "retained", "errors": [], "reason": "留待管理任务收尾核对"}
            else:
                self.recycle = self._recycle_backups()
            # 先登记收尾结果。若最终日志或结果读取中断，续跑只补齐该结果和交接。
            self._checkpoint(recycle=self.recycle, tail_result_ready=True)
        results = {"resources": self.resources, "git": self.journal["git"], "recycle": self.recycle}
        outcome = "partial" if self.recycle["errors"] else self.resources["status"]
        details = {"plan_id": self.plan_id, "results": results, "event_key": f"{self.plan_id}:finished"}
        if self.task_finalization:
            history.mark_plan_applied(self.root, self.identifier, self.plan_id,
                                      {**self.resources, "recycle": self.recycle})
            if self.owned:
                final = history.finalize_locked(self.root, self.identifier, outcome, self.plan["summary"])
                self.git = results["git"] = final["git"]
                self.recycle = results["recycle"] = final.get("recycle", self.recycle)
            else:
                history.record(self.root, self.identifier, "计划完成", outcome, "资料已处理，继续本次管理任务的验证与交付",
                               **details)
        elif self.owned:
            history.finish(self.root, self.identifier, outcome, "资料处理与收尾结果分别记录", **details)
        else:
            history.record(self.root, self.identifier, "计划完成", outcome, "资料已处理，继续本次管理任务的验证与交付",
                           **details)
        try:
            task = fs.read_json(history.task_path(self.root, self.identifier))
            paths = task["log_paths"]
            if not isinstance(paths, list) or any(not isinstance(path, str) for path in paths):
                raise fs.AtlasError("操作日志路径无效")
            summary_path = history.summary_path(self.root, self.identifier, task.get("kind"))
            if fs.path_kind(summary_path) == "file":
                paths = [summary_path.relative_to(self.root).as_posix(), *paths]
        except _ERRORS as exc:
            raise history.HistoryWriteError(f"无法读取计划结果的日志记录：{exc}", task_id=self.identifier) from exc
        result = {"status": "applied", "kind": self.plan["kind"], "plan_id": self.plan_id, "library": str(self.root),
                  "operations": len(self.operations), "journal": str(self.path),
                  "backup": str(self.root / ".atlas" / "backups" / self.plan_id), **results,
                  "logging": {"status": "recorded", "task_id": self.identifier, "paths": paths}}
        self._checkpoint(tail_finished=True, git=results["git"], recycle=self.recycle)
        return result

    def _report_failure(self, exc):
        try:
            saved = self._read()
        except _ERRORS:
            saved = None
        if saved is not None:
            # 写入记录失败也可能已落盘，错误信息只能追加到重新读取的进度。
            self.journal = saved
        details = getattr(exc, "details", {})
        git = details.get("git", getattr(self, "git", self.journal.get("git", {"status": "not_started"})))
        self.recycle = details.get("recycle", self.recycle)
        resources = self.resources if self.resources["status"] != "pending" else self._progress_result()
        logging = {"status": ("recorded" if self.task_started else "not_started"), "task_id": self.identifier}
        if isinstance(exc, history.HistoryWriteError):
            logging["status"] = "failed"
        elif self.task_started and not self.journal.get("tail_result_ready") and self.phase != "complete":
            log_details = {"results": {"resources": resources, "git": git, "recycle": self.recycle}, "plan_id": self.plan_id}
            if self.phase == "writing" and "resource_before" in self.journal:
                pending = self.journal["pending"]
                attempted = len(self.journal["completed"]) + (pending is not None)
                try:
                    log_details["changes"] = history.resource_changes(
                        self.journal["resource_before"], history.resource_snapshot(self.root, paths=self.scope),
                        [op["path"] for op in self.operations[:attempted]])
                    if pending is not None:
                        operation = self.operations[pending]
                        if operation["action"] != "mkdir" and fs.operation_state(self.root, operation) == operation["after"]:
                            log_details["files"] = [{"action": operation["action"], "path": operation["path"],
                                                     "reason": "失败后核实该步骤已写入"}]
                except _ERRORS:
                    log_details["summary_note"] = "失败后无法完整核实属性变化，请保留恢复记录继续检查"
            try:
                outcome = "partial" if self.journal["completed"] else "failed"
                if self.owned:
                    history.finish(self.root, self.identifier, outcome, str(exc), **log_details)
                else:
                    history.record(self.root, self.identifier, "计划未完成", outcome, str(exc), **log_details)
            except _ERRORS as log_exc:
                logging.update(status="failed", message=str(log_exc))
        if saved is not None and self.phase != "complete":
            fields = {"last_error": str(exc)}
            if "recycle" in details:
                fields["recycle"] = self.recycle
            try:
                self._checkpoint(**fields)
            except _ERRORS:
                pass
        error_type = history.HistoryWriteError if isinstance(exc, history.HistoryWriteError) else fs.AtlasError
        return error_type(str(exc), **{**details, "journal": str(self.path), "plan_id": self.plan_id,
                                       "completed": len(self.journal["completed"]), "resources": resources,
                                       "git": git, "recycle": self.recycle, "logging": logging})

    def run(self):
        tail_only = self.phase == "tail"
        if not tail_only:
            self._preflight()
        try:
            if not self.journal.get("tail_result_ready"):
                owner = {"task_id": self.identifier, "task_owner": "plan" if self.owned else "external"}
                if self.favorite and any(self.journal.get(key) != value for key, value in owner.items()):
                    self._checkpoint(**owner)
                self._start_task()
                self.journal.update(owner)
                if self.task_finalization:
                    history.add_plan_ref(self.root, self.identifier, self.plan)
                    self._checkpoint(task_finalization=True)
                history.record(self.root, self.identifier, "应用计划", "started",
                               "继续收尾" if tail_only else self.plan["summary"], plan_id=self.plan_id)
            elif self.favorite:
                self._favorite_task_state()
            if not tail_only:
                self._run_steps()
            return self._finish_tail()
        except _ERRORS as exc:
            raise self._report_failure(exc) from exc

    def already_applied(self, task_id=None):
        owner = self.journal.get("task_id")
        if task_id and task_id != owner and not self.favorite:
            history.attach(self.root, task_id, self.plan["kind"], self.plan["summary"])
            history.record(self.root, task_id, "应用计划", "unchanged", "该计划已经完成，资源未重复写入", plan_id=self.plan_id)
        results = self.journal
        if self.task_finalization and owner:
            recorded = _read_record(history.task_path(self.root, owner)) or {}
            results = {**results, **recorded.get("finalization", {})}
        return {"status": "already_applied", "kind": self.plan["kind"], "plan_id": self.plan_id, "library": str(self.root),
                "git": results.get("git"), "journal": str(self.path), "recycle": results.get("recycle")}

    def stop_if_unattempted(self, exc):
        if self.attempted_write or self.phase != "unattempted":
            return False
        saved = self._read()
        if _phase(saved) != "unattempted" or (saved is None and self.record is not None):
            return False
        if saved is not None:
            self.journal = saved
        self._checkpoint(state="stopping", last_error=str(exc), task_id=self.identifier,
                         task_owner="plan" if self.owned else "external")
        self.finish_stopping()
        return True

    def finish_stopping(self):
        if self.phase != "stopping":
            return
        if self._favorite_task_state() is None:
            self._start_task()
        history.record(self.root, self.identifier, "计划停止", "cancelled",
                       f"确认尚未尝试资料写入，已停止此计划：{self.journal['last_error']}",
                       plan_id=self.plan_id, terminal=self.owned, event_key=f"{self.plan_id}:stopped",
                       results={"resources": {"status": "failed", "completed_steps": 0},
                                "git": {"status": "not_started"}, "recycle": self.recycle})
        if self.task_finalization:
            history.mark_plan_abandoned(self.root, self.identifier, self.plan_id)
        self._checkpoint(state="stopped")


def _apply_favorite(execution, request, plan_file, task_id, *, recovering=False):
    root, plan_id = execution.root, execution.plan_id
    if execution.phase in ("stopping", "stopped"):
        if request is not None:
            execution._task(None)
            execution.finish_stopping()
            _save_request(root, request, pending=False)
        if recovering:
            return
        raise fs.AtlasError("该计划已停止，不能再次执行，请重新规划", plan_id=plan_id)
    if execution.phase == "complete":
        result = execution.already_applied()
        if request is not None:
            _save_request(root, request, pending=False)
        return result

    execution._task(task_id)
    if request is None:
        request = {"plan_id": plan_id, "plan": str(plan_file)}
        _save_request(root, request, pending=True)
    try:
        result = execution.run()
    except _ERRORS as exc:
        try:
            if execution.stop_if_unattempted(exc):
                _save_request(root, request, pending=False)
                if recovering:
                    return
                if isinstance(exc, fs.AtlasError):
                    exc.details["recovery"] = {"status": "stopped"}
        except _ERRORS as stop_exc:
            if recovering:
                raise stop_exc from exc
            if isinstance(exc, fs.AtlasError):
                exc.details["recovery"] = {"status": "pending", "message": str(stop_exc)}
        raise
    _save_request(root, request, pending=False)
    return result


def recover_pending_favorite(root):
    """完成旧收藏及其交接，或确认没有待恢复请求。"""
    root = fs.checked(fs.absolute(root))
    with fs.apply_lock(root):
        from atlas_trash import recover_pending_locked
        recover_pending_locked(root)
        recover_pending_favorite_locked(root)


def recover_pending_favorite_locked(root):
    request = _read_request(root)
    if request is not None and request["pending"]:
        plan_file, plan, scope = _saved_favorite(root, request)
        _apply_favorite(_Execution(root, plan, scope), request, plan_file, None, recovering=True)


def apply_transfer_locked(root, plan, task_id, active):
    """回收请求已持久化，由持有资料库锁的入口续跑。"""
    execution = _Execution(root, plan, (f"{active}/brief.md",))
    execution._task(task_id)
    if execution.phase == "complete":
        return execution.already_applied()
    if execution.phase in ("stopping", "stopped"):
        execution.finish_stopping()
        raise fs.AtlasError("回收计划已停止，请重新读取资料库", recovery={"status": "stopped"})
    try:
        return execution.run()
    except fs.AtlasError as exc:
        if execution.stop_if_unattempted(exc):
            exc.details["recovery"] = {"status": "stopped"}
        raise


def apply_plan(plan_file, approved, *, task_id=None):
    """执行已核对的计划，沿用已落盘的执行进度和任务标识。"""
    plan_file, root, plan, scope = _read_plan(plan_file, approved)
    with fs.apply_lock(root):
        from atlas_trash import recover_pending_locked
        recover_pending_locked(root)
        if scope is not None:
            request = _read_request(root)
            if request is not None and request["pending"]:
                if request["plan_id"] != approved:
                    raise fs.AtlasError("已有另一份收藏计划待恢复，请先完成该请求", plan_id=request["plan_id"])
                plan_file, plan, scope = _saved_favorite(root, request)
                return _apply_favorite(_Execution(root, plan, scope), request, plan_file, task_id)
            execution = _Execution(root, plan, scope)
            if request is not None and request["plan_id"] == approved and execution.phase in ("unattempted", "writing", "tail"):
                raise fs.AtlasError("收藏请求已释放，但缺少可确认的终态，请核对执行记录", plan_id=approved)
            return _apply_favorite(execution, None, plan_file, task_id)

        execution = _Execution(root, plan, scope)
        if execution.phase in ("stopping", "stopped"):
            raise fs.AtlasError("该计划已停止，不能再次执行，请重新规划", plan_id=approved)
        if execution.phase == "complete":
            result = execution.already_applied(task_id)
        else:
            execution._task(task_id)
            result = execution.run()
        if plan["kind"] == "init" and plan.get("create_portal_shortcuts") is True:
            result["create_portal_shortcuts"] = True
        return result


def execution_findings(root):
    """只读解释执行状态；巡检在持有执行锁时调用。"""
    root = fs.checked(fs.absolute(root))
    findings = []

    def add(kind, path, message, **details):
        findings.append({"kind": kind, "path": path.relative_to(root).as_posix(), "message": message, **details})

    pending = None
    count = None
    marker = root / _REQUEST
    try:
        request = _read_request(root)
        if request is not None and request["pending"]:
            _, plan, _ = _saved_favorite(root, request)
            pending = request["plan_id"]
            count = len(plan["operations"])
    except _ERRORS as exc:
        add("invalid_favorite_request", marker, str(exc))

    folder = root / ".atlas" / "journal"
    if fs.path_kind(folder) == "missing":
        return findings
    try:
        paths = fs.safe_direntries(folder)
    except _ERRORS as exc:
        add("invalid_journal", folder, str(exc))
        return findings
    if pending is not None and _journal_path(root, pending) not in paths:
        paths.append(_journal_path(root, pending))
    for path in paths:
        if path.suffix != ".json" or path == marker:
            continue
        plan_id = path.stem
        try:
            record = (_read_favorite_journal(root, plan_id, count) if plan_id == pending
                      else _read_journal(root, plan_id))
            phase = _phase(record)
        except _ERRORS as exc:
            add("invalid_journal", path, str(exc))
            continue
        if phase == "stopping":
            add("stopping_apply", path, "计划已禁止执行，等待补齐停止日志和请求交接", plan_id=plan_id)
        elif record is not None and phase not in ("complete", "stopped"):
            message = ("计划的文件操作已结束，等待完成日志及收尾" if phase == "tail" else
                       "找到未结束的计划，请核对原因后重试同一批准范围")
            add("incomplete_apply", path, message, plan_id=plan_id, completed=len(record["completed"]),
                last_error=record.get("last_error"))
        if plan_id == pending:
            message = ("收藏计划已结束，等待释放请求标记" if phase in ("complete", "stopped") else
                       "找到待恢复的收藏请求，请先完成该计划或核实停止结果")
            add("pending_favorite", marker, message, plan_id=plan_id)
    return findings
