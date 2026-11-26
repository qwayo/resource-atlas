"""资料库内的可恢复档案，以及到期后的库外保全。"""

from datetime import datetime, timedelta
from errno import EXDEV
import math
import os
import re
from uuid import uuid4

import atlas_execution as execution
import atlas_fs as fs
import atlas_history as history
from atlas_backups import recycle_location
from atlas_content import parse_brief, primary_identity, read_utf8
from atlas_store import GITIGNORE, Library, Plan, check_unique, ensure_component, refresh_views, register_catalog


RETENTION = timedelta(days=30)
TRASH = ".atlas/trash"
JOURNAL = ".atlas/journal/trash"
REQUEST = f"{JOURNAL}/request.json"
EXPIRATION = f"{JOURNAL}/expiration"


def _identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{32}", value):
        raise fs.AtlasError("回收条目或任务标识无效")
    return value


def _entry_name(entry_id):
    return f"{TRASH}/{_identifier(entry_id)}"


def _operation_name(task_id):
    return f"{JOURNAL}/operations/{_identifier(task_id)}.json"


def _load(root, name):
    path = fs.child(root, name)
    return fs.read_json(path) if fs.path_kind(path) != "missing" else None


def _save(root, name, data):
    fs.atomic_write(fs.child(root, name), fs.json_text(data).encode("utf-8"))


def _entry(root, entry_id):
    folder = _entry_name(entry_id)
    if fs.path_kind(fs.child(root, f"{folder}/archive")) == "missing":
        return None
    row = _load(root, f"{folder}/entry.json")
    if row is None:
        return None
    if row["entry_id"] != entry_id or len(fs.relative(row["path"]).parts) != 2:
        raise fs.AtlasError("回收条目登记无效", entry_id=entry_id)
    return row


def _entries(root):
    for folder in fs.safe_direntries(fs.child(root, TRASH)):
        if re.fullmatch(r"[0-9a-f]{32}", folder.name):
            row = _entry(root, folder.name)
            if row is not None:
                yield row


def _public_entry(row, now):
    remaining = (datetime.fromisoformat(row["expires_at"]) - now).total_seconds()
    return {**{key: row[key] for key in ("entry_id", "id", "title", "path", "deleted_at", "expires_at")},
            "days_remaining": max(0, math.ceil(remaining / 86400)), "expired": remaining <= 0}


def _operations(root):
    folder = fs.child(root, f"{JOURNAL}/operations")
    for path in fs.safe_direntries(folder):
        if path.suffix == ".json" and re.fullmatch(r"[0-9a-f]{32}", path.stem):
            yield fs.read_json(fs.checked(path))


def list_trash(root):
    now = history.now()
    return {"entries": sorted((_public_entry(row, now) for row in _entries(root)),
                              key=lambda row: row["deleted_at"], reverse=True),
            "operations": sorted(_operations(root), key=lambda row: row["time"], reverse=True)}


def recovery_candidates(root, metadata, profiles=()):
    now = history.now()
    candidate = primary_identity(metadata["source"])
    matches = []
    for row in _entries(root):
        reasons = []
        if row["id"] == metadata["id"]:
            reasons.append("resource_id")
        if primary_identity(row["source"]) == candidate:
            reasons.append("primary_source")
        if set(profiles).intersection((row["processed"] or {}).get("original_profiles", [])):
            reasons.append("input_fingerprint")
        entry = _public_entry(row, now)
        if reasons and not entry["expired"]:
            matches.append({**entry, "reasons": reasons})
    return matches


def _visible_resource(root, identifier):
    catalog = fs.read_json(fs.child(root, fs.CATALOG_PATH))
    matches = [row for row in catalog["resources"] if row["id"] == identifier]
    if len(matches) > 1:
        raise fs.AtlasError("目录中有重复的资源 ID，请先核对", id=identifier)
    return matches[0] if matches else None


def _prepare(root, kind, entry_id, identifier=None):
    library = Library(root)
    records, problems, snapshot = library.catalog()
    archive = f"{_entry_name(entry_id)}/archive"
    if kind == "trash":
        visible = _visible_resource(root, identifier)
        if visible is None:
            raise KeyError(identifier)
        name = visible["path"]
        record = records.get(name)
        if record is None or record["metadata"]["id"] != identifier:
            raise fs.AtlasError("资源已变化，请重新读取目录")
        metadata = record["metadata"]
        row = {"entry_id": entry_id, "id": identifier, "path": name, "title": metadata["title"],
               "source": metadata["source"], "processed": library.state["resources"].get(identifier),
               "generated": {key: value for key, value in library.state["generated"].items()
                             if key.startswith(name + "/")}}
        origin, target = name, archive
    else:
        row = _entry(root, entry_id)
        if row is None:
            raise KeyError(entry_id)
        if _public_entry(row, history.now())["expired"]:
            raise fs.AtlasError("该档案已超过恢复期限", entry_id=entry_id)
        name, identifier = row["path"], row["id"]
        brief = parse_brief(read_utf8(library.path(f"{archive}/brief.md")), f"{archive}/brief.md")
        metadata = brief.metadata
        if metadata["id"] != identifier or metadata["domain"] != name.split("/")[0]:
            raise fs.AtlasError("回收条目中的身份或领域与登记不符", entry_id=entry_id)
        identity = primary_identity(metadata["source"])
        profiles = set((row["processed"] or {}).get("original_profiles", []))
        if (identifier in library.state["resources"]
                or any(other["metadata"]["id"] == identifier
                       or primary_identity(other["metadata"]["source"]) == identity for other in records.values())
                or any(profiles.intersection(state.get("original_profiles", []))
                       for state in library.state["resources"].values())):
            raise fs.AtlasError("相同资源已在资料库中，请先核对现有档案", entry_id=entry_id)
        records[name] = {"brief": brief, "metadata": metadata}
        origin, target = archive, name
        domain, slug = fs.relative(name).parts
        ensure_component(root, domain)
        ensure_component(library.path(domain), slug)

    plan = Plan(kind, library, f"{'移入回收站' if kind == 'trash' else '恢复档案'}：{row['title']}")
    plan.data["entry_id"] = entry_id
    register_catalog(plan, problems, snapshot)
    if fs.state_of(library.path(target)) != fs.MISSING:
        raise fs.AtlasError("档案目标位置已被占用", path=target)
    tree = plan.guard(library.path(origin), "回收档案的完整文件", "tree")
    if tree.get("brief.md", {}).get("kind") != "file":
        raise fs.AtlasError("回收档案缺少可核对的简报", path=origin)
    plan.guard(library.path(target), "空的档案目标位置", rows={"": fs.MISSING})
    if kind == "trash":
        records.pop(name)
        plan.state["resources"].pop(identifier, None)
        for key in row["generated"]:
            plan.state["generated"].pop(key, None)
        ignore = library.path(".atlas/.gitignore")
        before = fs.state_of(ignore)
        if before == fs.MISSING:
            plan.write(".atlas/.gitignore", GITIGNORE, "忽略本地回收档案")
        elif before["kind"] != "file":
            raise fs.AtlasError("资料库的 .atlas/.gitignore 应是普通文件")
        else:
            contents = ignore.read_bytes().decode("utf-8")
            rules = [line for line in contents.splitlines() if line in {"/trash/", "!/trash/"}]
            if not rules or rules[-1] != "/trash/":
                newline = "\r\n" if "\r\n" in contents else "\n"
                plan.write(".atlas/.gitignore", contents.rstrip("\r\n") + newline + "/trash/" + newline,
                           "忽略本地回收档案", expected=before, protected=True)
    else:
        if row["processed"]:
            plan.state["resources"][identifier] = row["processed"]
        plan.state["generated"].update({key: value for key, value in row["generated"].items()
                                       if key.startswith(name + "/")})
    plan.add("move-directory", origin, plan.data["summary"], fs.DIRECTORY, fs.MISSING,
             destination=target, tree=tree, limit=library.limit, resource_transfer=kind)
    for issue in check_unique(records):
        plan.conflict(issue["kind"], issue["path"], issue["message"])
    refresh_views(plan, records, distribute=False)
    data = plan.finish()
    if data["conflicts"]:
        raise fs.AtlasError("资料库有需先核对的修改，回收操作尚未写入", conflicts=data["conflicts"])
    return data, row


def _finish(root, result, summary):
    try:
        completion = history.finalize_locked(root, result["task_id"], "success", summary)
        return {**result, "git": completion["git"]}
    except history.HistoryWriteError:
        raise  # 保留请求，下一次操作补齐本地记录。
    except (fs.AtlasError, OSError) as exc:
        details = exc.details if isinstance(exc, fs.AtlasError) else {}
        return {**result, "git": details.get("git", {"status": "failed", "message": str(exc)})}


def _operation(row, kind, task_id, outcome):
    return {**{key: row[key] for key in ("entry_id", "id", "title", "path")}, "task_id": task_id,
            "kind": kind, "time": history.now().isoformat(), "outcome": outcome}


def _save_failure(root, entry, kind, task_id, exc):
    outcome = {**_operation(entry, kind, task_id, "failed"),
               "git": {"status": "not_started"}, "message": str(exc)}
    history.finish(root, task_id, "failed", str(exc))
    _save(root, _operation_name(task_id), outcome)


def recover_pending_locked(root, *, responding=False):
    request = _load(root, REQUEST)
    if not request:
        return None
    if (not isinstance(request, dict) or set(request) != {"plan", "entry", "task_id"}
            or not isinstance(request["plan"], dict) or not isinstance(request["entry"], dict)):
        raise fs.AtlasError("待恢复的回收请求格式无效")
    plan, row, task_id = request["plan"], request["entry"], _identifier(request["task_id"])
    recorded = plan["plan_id"]
    if (recorded != fs.digest({key: value for key, value in plan.items() if key != "plan_id"})
            or fs.absolute(plan["library"]) != root or plan["entry_id"] != row["entry_id"]):
        raise fs.AtlasError("待恢复的回收请求已变化", task_id=task_id)
    if fs.path_kind(history.task_path(root, task_id)) == "missing":
        history.begin(root, plan["kind"], plan["summary"], task_id)
    try:
        execution.apply_transfer_locked(root, plan, task_id, row["path"])
    except fs.AtlasError as exc:
        if exc.details.get("recovery", {}).get("status") != "stopped":
            raise
        _save_failure(root, row, plan["kind"], task_id, exc)
        _save(root, REQUEST, {})
        if responding:
            raise
        return None

    manifest = f"{_entry_name(row['entry_id'])}/entry.json"
    if plan["kind"] == "trash" and _load(root, manifest) is None:
        instant = history.now()
        _save(root, manifest, {**row, "deleted_at": instant.isoformat(), "expires_at": (instant + RETENTION).isoformat()})
    result = _operation(row, plan["kind"], task_id, "success")
    result = _finish(root, result, plan["summary"])
    _save(root, _operation_name(task_id), result)
    _save(root, REQUEST, {})
    return result


def _change(root, kind, value):
    with fs.apply_lock(root):
        recovered = recover_pending_locked(root)
        key = "id" if kind == "trash" else "entry_id"
        if recovered and recovered["kind"] == kind and recovered[key] == value:
            return recovered
        execution.recover_pending_favorite_locked(root)
        entry_id = uuid4().hex if kind == "trash" else value
        try:
            plan, entry = _prepare(root, kind, entry_id, identifier=value)
        except KeyError:
            previous = [row for row in _operations(root)
                        if row["kind"] == kind and row[key] == value and row["outcome"] == "success"]
            if previous:
                return max(previous, key=lambda row: row["time"])
            raise
        except fs.AtlasError as exc:
            entry = _visible_resource(root, value) if kind == "trash" else _entry(root, entry_id)
            if entry:
                task_id = uuid4().hex
                history.begin(root, kind, f"{'移入回收站' if kind == 'trash' else '恢复档案'}：{entry['title']}", task_id)
                _save_failure(root, {**entry, "entry_id": entry_id}, kind, task_id, exc)
            raise
        _save(root, REQUEST, {"plan": plan, "entry": entry, "task_id": uuid4().hex})
        return recover_pending_locked(root, responding=True)


def trash_resource(root, resource_id):
    return _change(fs.absolute(root), "trash", resource_id)


def restore_resource(root, entry_id):
    return _change(fs.absolute(root), "restore", _identifier(entry_id))


def retry_operation(root, task_id):
    root = fs.absolute(root)
    with fs.apply_lock(root):
        recover_pending_locked(root)
        path = _operation_name(task_id)
        row = _load(root, path)
        if row is None:
            raise KeyError(task_id)
        if row["git"]["status"] == "failed":
            summary = fs.read_json(history.task_path(root, task_id))["summary"]
            row = _finish(root, row, summary)
            _save(root, path, row)
        return row


def _expiration_jobs(root):
    for path in fs.safe_direntries(fs.child(root, EXPIRATION)):
        if path.suffix == ".json" and re.fullmatch(r"[0-9a-f]{32}", path.stem):
            row = fs.read_json(fs.checked(path))
            if row.get("pending"):
                yield path.stem, row


def _present_tree(path, expected):
    if fs.state_of(path) == fs.MISSING:
        return {}
    actual = fs.inventory(path, len(expected) + 1)
    if any(expected.get(name) != fingerprint for name, fingerprint in actual.items()):
        raise fs.AtlasError("到期保全期间目录内容发生变化", path=str(path))
    return actual


def _cross_volume(root, entry_id, source, target, job):
    marker = f"{EXPIRATION}/{entry_id}.json"
    if job["source"] != str(source) or job["target"] != str(target):
        raise fs.AtlasError("到期保全路径已变化，请核对已登记位置", entry_id=entry_id)
    tree = job["tree"]
    remaining = _present_tree(source, tree)
    received = _present_tree(target, tree)
    for name, expected in tree.items():
        if name in received:
            continue
        if name not in remaining:
            raise fs.AtlasError("到期保全文件在两个位置均未找到", path=name, entry_id=entry_id)
        path = fs.child(target, name) if name else target
        if expected == fs.DIRECTORY:
            path.mkdir(parents=True, exist_ok=True)
        else:
            work = fs.child(target.parent, f".atlas-expiry-work/{entry_id}")
            staged = fs.stage_copy(fs.child(source, name), expected, work)
            if fs.state_of(path) != fs.MISSING:
                raise fs.AtlasError("到期保全目标已变化", path=str(path))
            fs.checked(path.parent).mkdir(parents=True, exist_ok=True)
            os.rename(fs.checked(staged), fs.checked(path))
    if _present_tree(target, tree) != tree:
        raise fs.AtlasError("到期保全的副本未通过完整性校验", entry_id=entry_id)
    # 目标已逐字节核对。按原清单移出源内容，断点由独立的到期记录恢复。
    for name, expected in reversed(list(remaining.items())):
        path = fs.child(source, name) if name else source
        if expected == fs.DIRECTORY:
            fs.checked(path).rmdir()
        else:
            if fs.state_of(path) != expected or fs.state_of(fs.child(target, name)) != expected:
                raise fs.AtlasError("核对到期保全时文件内容已变化", path=str(path))
            fs.checked(path).unlink()
    _save(root, marker, {"pending": False, "source": str(source), "target": str(target)})


def _expire_one(root, library, destination, entry_id, job, now):
    source = fs.child(root, _entry_name(entry_id))
    target = fs.child(destination, f"{fs.component(root.name)}-trash-{entry_id}")
    if not fs.within(source, fs.child(root, TRASH)) or not fs.within(target, destination):
        raise fs.AtlasError("到期保全路径越界", entry_id=entry_id)
    if job is None:
        if fs.state_of(target) != fs.MISSING:
            raise fs.AtlasError("到期保全目标已存在", entry_id=entry_id)
        _save(root, f"{_entry_name(entry_id)}/retention.json", {"library": str(root), "started_at": now.isoformat()})
        tree = fs.inventory(source, library.limit + 4)
        try:
            os.rename(fs.checked(source), fs.checked(target))
            return
        except OSError as exc:
            if exc.errno != EXDEV and getattr(exc, "winerror", None) != 17:
                raise
            job = {"pending": True, "tree": tree, "source": str(source), "target": str(target)}
            _save(root, f"{EXPIRATION}/{entry_id}.json", job)
    _cross_volume(root, entry_id, source, target, job)


def purge_expired(root):
    root = fs.absolute(root)
    now = history.now()
    if (not _load(root, REQUEST) and not any(_public_entry(row, now)["expired"] for row in _entries(root))
            and not next(_expiration_jobs(root), None)):
        return {"moved": 0}
    with fs.apply_lock(root):
        recover_pending_locked(root)
        now = history.now()
        jobs = dict(_expiration_jobs(root))
        for row in _entries(root):
            if _public_entry(row, now)["expired"]:
                jobs.setdefault(row["entry_id"], None)
        if not jobs:
            return {"moved": 0}
        library = Library(root)
        destination = recycle_location(root, library.config)
        if destination is None:
            raise fs.AtlasError("请设置库外回收目录，到期档案继续保全")
        fs.checked(destination).mkdir(parents=True, exist_ok=True)
        moved = 0
        errors = []
        for entry_id, job in jobs.items():
            try:
                _expire_one(root, library, destination, entry_id, job, now)
                moved += 1
            except (fs.AtlasError, OSError) as exc:
                errors.append(exc)
        if errors:
            raise errors[0]
        return {"moved": moved}
