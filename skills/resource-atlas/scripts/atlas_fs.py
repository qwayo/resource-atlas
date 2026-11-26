"""资源操作的路径、指纹、文件与 Git 原语。"""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import tempfile
import unicodedata


MISSING = {"kind": "missing"}
DIRECTORY = {"kind": "directory"}
CATALOG_PATH = ".atlas/catalog.json"
PORTAL_ASSETS = {"index.html": "index.html", "app.js": ".atlas/portal/app.js", "styles.css": ".atlas/portal/styles.css",
                 "ui.js": ".atlas/portal/ui.js", "shared.css": ".atlas/portal/shared.css",
                 "favorite-state.mjs": ".atlas/portal/favorite-state.mjs"}
PORTAL_FILES = (CATALOG_PATH, "start-atlas.py", "stop-atlas.py", *PORTAL_ASSETS.values())
INTERNAL = frozenset({".atlas/config.yaml", ".atlas/state.json", ".atlas/.gitignore",
                      *(name for name in PORTAL_FILES if name.startswith(".atlas/"))})
RESERVED_ROOT = frozenset({".atlas", ".git", ".obsidian", ".gitignore", "readme.md", "index.md",
                           "index.html", "start-atlas.py", "stop-atlas.py"})
MAX_ENTRIES = 100_000
PLAN_VERSION = 1
REPORT = "report.md"
LEGACY_REPORT = "report.html"
RESOURCE_FILES = frozenset({"brief.md", REPORT, LEGACY_REPORT, "research.json", "original", "assets"})


class AtlasError(Exception):
    def __init__(self, message, **details):
        super().__init__(message)
        self.details = details


def json_text(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n"


def digest(data):
    encoded = json.dumps(data, ensure_ascii=False, allow_nan=False, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def file_state(data):
    return {"kind": "file", "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}


def file_digest(path):
    hasher = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            hasher.update(chunk)
            size += len(chunk)
    return {"kind": "file", "sha256": hasher.hexdigest(), "bytes": size}


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise AtlasError(f"JSON 包含重复字段 {key}")
        result[key] = value
    return result


def read_json(path, expected=None):
    checked(path)
    try:
        raw = path.read_bytes()
        if expected is not None and file_state(raw) != expected:
            raise AtlasError(f"读取 JSON 时文件已变化 {path}")
        return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_object)
    except (UnicodeError, ValueError) as exc:
        raise AtlasError(f"无法读取 JSON {path}：{exc}") from exc


def path_key(value):
    return unicodedata.normalize("NFC", str(value)).casefold()


def component(value):
    if not isinstance(value, str) or not value or value in {".", ".."}:
        raise AtlasError(f"路径项无效 {value!r}")
    if value != value.strip() or value.endswith(".") or re.search(r'[<>:"/\\|?*\x00-\x1f]', value):
        raise AtlasError(f"路径项含有不可移植的字符 {value!r}")
    basename = value.split(".", 1)[0].rstrip().upper()
    if re.fullmatch(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³]", basename):
        raise AtlasError(f"路径项是系统保留名称 {value!r}")
    return value


def relative(value):
    if not isinstance(value, str):
        raise AtlasError("库内路径必须是相对路径字符串")
    parts = value.split("/")
    for part in parts:
        component(part)
    return PurePosixPath(*parts)


def absolute(value):
    if not isinstance(value, (str, os.PathLike)) or not os.fspath(value):
        raise AtlasError("需要提供文件或目录路径")
    path = Path(value).expanduser()
    if (path.drive or path.root) and not path.is_absolute():
        raise AtlasError(f"路径必须完整指定驱动器及目录 {value}")
    if os.name == "nt" and path.anchor.startswith(("\\\\?\\", "\\\\.\\")):
        raise AtlasError(f"请使用普通驱动器或 UNC 路径 {value}")
    for part in path.parts[(1 if path.anchor else 0):]:
        component(part)
    return path.absolute()


def within(path, root):
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def is_link(info):
    return (stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, "st_file_attributes", 0) & 0x400))


def checked(path):
    """检查真实路径的每一层，含 Windows junction 和其他重解析点。"""
    if not path.is_absolute():
        raise AtlasError(f"需要绝对路径 {path}")
    for ancestor in (*reversed(path.parents), path):
        try:
            info = ancestor.lstat()
        except FileNotFoundError:
            return path
        if is_link(info):
            raise AtlasError(f"路径通过符号链接、junction 或其他重解析点 {ancestor}")
        if ancestor != path and not stat.S_ISDIR(info.st_mode):
            raise AtlasError(f"路径的上级是文件 {ancestor}")
    return path


def child(root, name):
    return checked(root.joinpath(*relative(name).parts))


def state_of(path):
    checked(path)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return MISSING
    if is_link(info):
        raise AtlasError(f"路径通过重解析点 {path}")
    if stat.S_ISDIR(info.st_mode):
        return DIRECTORY
    if not stat.S_ISREG(info.st_mode):
        raise AtlasError(f"路径不是常规文件或目录 {path}")
    return file_digest(path)


def inventory(path, limit=MAX_ENTRIES):
    """按真实结构列出输入及内容指纹，不跟随链接。"""
    rows = {}
    pending = [(path, "")]
    while pending:
        current, key = pending.pop()
        if len(rows) >= limit:
            raise AtlasError(f"目录扫描超过设置上限 {limit}：{path}")
        info = state_of(current)
        rows[key] = info
        if info == DIRECTORY:
            names = sorted(current.iterdir(), key=lambda item: path_key(item.name), reverse=True)
            seen = set()
            for item in names:
                component(item.name)
                portable_name = path_key(item.name)
                if portable_name in seen:
                    raise AtlasError(f"目录内存在大小写或 Unicode 形式冲突 {current}")
                seen.add(portable_name)
                entry = f"{key}/{item.name}" if key else item.name
                pending.append((item, entry))
    return rows


def safe_direntries(path):
    """枚举直接子项，不在探测时进入未知的链接。"""
    checked(path)
    try:
        return sorted(path.iterdir(), key=lambda item: path_key(item.name))
    except FileNotFoundError:
        return []


def path_kind(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return "missing"
    if is_link(info):
        return "link"
    if stat.S_ISDIR(info.st_mode):
        return "directory"
    return "file" if stat.S_ISREG(info.st_mode) else "special"


def catalog_snapshot(root, collection_dirs, limit=MAX_ENTRIES):
    reserved = RESERVED_ROOT | {path_key(name) for name in collection_dirs}
    snapshot = {}
    directories = 0
    for domain in safe_direntries(root):
        if path_key(domain.name) in reserved or path_kind(domain) != "directory":
            continue
        for resource in safe_direntries(domain):
            if path_kind(resource) != "directory":
                continue
            directories += 1
            if directories > limit:
                raise AtlasError(f"候选资源目录超过扫描上限 {limit}：{root}")
            brief = resource / "brief.md"
            kind = path_kind(brief)
            if kind != "missing":
                key = brief.relative_to(root).as_posix()
                snapshot[key] = state_of(brief) if kind == "file" else {"kind": kind}
    return snapshot


def snapshot(path, mode, *, limit=MAX_ENTRIES, collection_dirs=()):
    if mode == "catalog":
        return catalog_snapshot(path, collection_dirs, limit)
    if mode == "tree":
        return {name: entry for name, entry in inventory(path, limit).items() if entry != MISSING}
    if mode == "resource-extras":
        rows = {}
        for item in safe_direntries(path):
            if path_key(item.name) not in RESOURCE_FILES:
                for name, entry in inventory(item, limit - len(rows)).items():
                    key = f"{item.name}/{name}" if name else item.name
                    rows[key] = entry
        return rows
    if mode == "path":
        return {"": state_of(path)}
    if mode == "kind":
        checked(path.parent)
        return {"": {"kind": path_kind(path)}}
    raise AtlasError(f"未知指纹扫描范围 {mode}")


def make_guard(path, role, mode="path", *, limit=MAX_ENTRIES, collection_dirs=(), rows=None):
    if rows is None:
        rows = snapshot(path, mode, limit=limit, collection_dirs=collection_dirs)
    return {"path": str(path), "role": role, "mode": mode, "limit": limit,
            "collection_dirs": list(collection_dirs), "snapshot": rows}


def atomic_write(path, data, work=None, *, before=None):
    checked(path)
    parent = work or path.parent
    checked(parent).mkdir(parents=True, exist_ok=True)
    checked(path.parent).mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=parent, prefix="atlas-", suffix=".tmp", delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    if before is not None and state_of(path) != before:
        raise AtlasError(f"写入前目标已变化 {path}", temporary=str(temporary))
    os.replace(checked(temporary), checked(path))


def stage_copy(source, expected, work):
    checked(work).mkdir(parents=True, exist_ok=True)
    with (checked(source).open("rb") as input_stream,
          tempfile.NamedTemporaryFile(dir=work, prefix="atlas-", suffix=".tmp", delete=False) as output):
        path = Path(output.name)
        shutil.copyfileobj(input_stream, output, length=1024 * 1024)
        output.flush()
        os.fsync(output.fileno())
    if state_of(path) != expected:
        raise AtlasError(f"复制时输入变化，保留临时文件供检查 {source}", temporary=str(path))
    return path


def git_run(root, args, *, stdin=None, overrides=(), pathspec_literals=True):
    checked(root)
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
    if pathspec_literals:
        env["GIT_LITERAL_PATHSPECS"] = "1"
    flags = ("-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}",
             "-c", "commit.gpgsign=false", "-c", "core.quotepath=false", "-c", "maintenance.auto=false")
    commands = ["git", "-C", str(root), *flags, *overrides, *args]
    return subprocess.run(commands, input=stdin, capture_output=True, env=env,
                          timeout=60, check=False)


def git_failure(result):
    return result.stderr.decode("utf-8", errors="replace").strip()


def repo_here(root):
    if path_kind(root / ".git") not in {"directory", "file"} or not shutil.which("git"):
        return False
    checked(root / ".git")
    result = git_run(root, ["rev-parse", "--show-toplevel"])
    return result.returncode == 0 and Path(os.fsdecode(result.stdout.rstrip(b"\r\n"))) == root


def git_filter_overrides(root):
    config = git_run(root, ["config", "--includes", "--name-only", "--get-regexp",
                            r"^filter\..*\.(clean|process|required)$"])
    if config.returncode not in {0, 1}:
        raise AtlasError("无法读取 Git 过滤器设置", git_error=git_failure(config))
    overrides = []
    for key in set(config.stdout.decode("utf-8", errors="strict").splitlines()):
        value = "false" if key.endswith(".required") else ""
        overrides.extend(("-c", f"{key}={value}"))
    return overrides


def git_status(root):
    if not repo_here(root):
        return {"available": bool(shutil.which("git")), "repository": False, "changes": []}
    filters = git_filter_overrides(root)
    result = git_run(root, ["status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all"],
                     overrides=filters)
    if result.returncode:
        raise AtlasError("无法读取 Git 状态", git_error=git_failure(result))
    records = os.fsdecode(result.stdout).split("\0")
    rows = [{"status": row[:2], "path": row[3:]} for row in records if row]
    return {"available": True, "repository": True, "changes": rows, "external_filters_disabled": bool(filters)}


def git_applicable_filters(root, names, settings):
    if not settings:
        return []
    configured = {entry.split("=", 1)[0][len("filter."):].rsplit(".", 1)[0] for entry in settings[1::2]}
    result = git_run(root, ["check-attr", "-z", "--stdin", "filter"], stdin=names, pathspec_literals=False)
    if result.returncode:
        raise AtlasError("无法核对本次路径的 Git 内容过滤器", git_error=git_failure(result))
    fields = os.fsdecode(result.stdout).rstrip("\0").split("\0")
    return [{"path": fields[index], "filter": fields[index + 2]}
            for index in range(0, len(fields) - 2, 3) if fields[index + 2] in configured]


def check_git_storage(root):
    base = checked(root / ".git")
    if path_kind(base) != "directory" or path_kind(base / "commondir") != "missing":
        raise AtlasError("资料已写入。Git 管理目录不完全位于资料库内，需在本地核对后手动提交")
    pending = [base]
    while pending:
        folder = pending.pop()
        with os.scandir(checked(folder)) as entries:
            for entry in entries:
                info = entry.stat(follow_symlinks=False)
                if is_link(info):
                    raise AtlasError("资料已写入。Git 管理目录含重解析点，需在本地核对后手动提交", path=entry.path)
                if stat.S_ISDIR(info.st_mode):
                    pending.append(Path(entry.path))


def _head_blob(root, name, overrides):
    result = git_run(root, ["ls-tree", "-z", "HEAD", "--", name], overrides=overrides)
    if result.returncode:
        raise AtlasError("无法核对计划路径在 HEAD 中的版本", path=name, git_error=git_failure(result))
    for row in result.stdout.split(b"\0"):
        if not row:
            continue
        metadata, _, _ = row.partition(b"\t")
        fields = metadata.split()
        if len(fields) == 3 and fields[1] == b"blob":
            return fields[2].decode("ascii")
    return None


def _worktree_blob(root, name, overrides):
    path = child(root, name)
    current = state_of(path)
    if current == MISSING:
        return None
    if current.get("kind") != "file":
        raise AtlasError("本次提交路径不是普通文件", path=name)
    result = git_run(root, ["hash-object", f"--path={name}", "--stdin"],
                     stdin=path.read_bytes(), overrides=overrides)
    if result.returncode:
        raise AtlasError("无法记录本次路径的暂存指纹", path=name, git_error=git_failure(result))
    return result.stdout.decode("ascii", errors="replace").strip()


def _index_blob(root, name):
    result = git_run(root, ["ls-files", "-s", "-z", "--", name])
    if result.returncode:
        raise AtlasError("无法检查路径当前的 Git 暂存", path=name, git_error=git_failure(result))
    rows = [row for row in result.stdout.split(b"\0") if row]
    if not rows:
        return None
    if len(rows) != 1:
        return "unmerged"
    metadata, _, _ = rows[0].partition(b"\t")
    fields = metadata.split()
    return fields[1].decode("ascii") if len(fields) == 3 and fields[2] == b"0" else "unmerged"


def _check_task_baselines(root, plans, overrides):
    """核对任务开始前已跟踪路径的 Git 基线。"""
    check_head = git_run(root, ["rev-parse", "--verify", "HEAD"])
    if check_head.returncode:
        return {"status": "unborn", "paths": 0, "preserved": []}
    baselines = {}
    for current in plans:
        plan_id = current.get("plan_id")
        for operation in current.get("operations", []):
            if operation.get("action") not in {"write", "copy", "archive"}:
                continue
            name = operation["path"]
            if name in baselines:
                continue
            before = operation.get("before", MISSING)
            if before.get("kind") == "file":
                baselines[name] = (before, operation, plan_id)

    checked_paths = []
    preserved = []
    for name, (before, operation, plan_id) in baselines.items():
        head = _head_blob(root, name, overrides)
        if head is None:
            continue
        backup = backup_path(root, plan_id, name) if isinstance(plan_id, str) else None
        if backup is not None and state_of(backup) == before:
            content = backup.read_bytes()
        else:
            local = child(root, name)
            if state_of(local) != before:
                raise AtlasError("无法取得本次管理任务开始前的文件内容，请保留恢复材料并核对",
                                 path=name, plan_id=plan_id)
            content = local.read_bytes()
        clean = git_run(root, ["hash-object", f"--path={name}", "--stdin"], stdin=content, overrides=overrides)
        if clean.returncode:
            raise AtlasError("无法核对任务开始前的 Git 文件指纹", path=name, git_error=git_failure(clean))
        if clean.stdout.decode("ascii", errors="replace").strip() != head:
            # 只有计划理由明确标出用户批准的保全重建时才接受旧指纹差异。
            if operation.get("reason", "").startswith("保全现有版本后重建。"):
                preserved.append(name)
            else:
                raise AtlasError("本次管理任务开始前，该已跟踪路径已有未提交改动；请先核对后重试",
                                 path=name, plan_id=plan_id)
        checked_paths.append(name)
    return {"status": "checked", "paths": len(checked_paths), "preserved": preserved}


def git_commit(root, plan, work, *, extra_paths=()):
    if not repo_here(root):
        raise AtlasError("自动提交已开启，但目标目录不是可用的 Git 工作树")
    check_git_storage(root)
    plans = plan.get("plans") if isinstance(plan, dict) and isinstance(plan.get("plans"), list) else [plan]
    changed = []
    for current in plans:
        for item in current.get("operations", []):
            if item["action"] in {"write", "copy", "archive"}:
                changed.append(item["path"])
            if item["action"] == "move-directory":
                for name, value in item["tree"].items():
                    if value["kind"] != "file":
                        continue
                    source, destination = f"{item['path']}/{name}", f"{item['destination']}/{name}"
                    # 回收站档案用于本地保全，只提交活动资料库一侧，不提交被忽略的副本。
                    if not source.startswith(".atlas/trash/"):
                        changed.append(source)
                    if not destination.startswith(".atlas/trash/"):
                        changed.append(destination)
    for name in extra_paths:
        if not (re.fullmatch(r"\.atlas/logs/\d{4}/\d{2}/\d{4}-\d{2}-\d{2}\.md", name)
                or re.fullmatch(r"\.atlas/logs/(?:tasks|trash)/[a-zA-Z0-9_-]{1,96}\.md", name)):
            raise AtlasError("额外提交范围只能包含本任务摘要或兼容的每日日志")
        child(root, name)
        changed.append(name)
    tracked = git_run(root, ["ls-files", "-z", "--cached"])
    if tracked.returncode:
        raise AtlasError("无法读取用户现有的 Git 索引", git_error=git_failure(tracked))
    tracked_paths = set(os.fsdecode(tracked.stdout).split("\0"))
    changed = list(dict.fromkeys(name for name in changed if name in tracked_paths or path_kind(child(root, name)) == "file"))
    if not changed:
        return {"status": "unchanged"}
    names = "\0".join(changed).encode("utf-8") + b"\0"
    git_options = git_filter_overrides(root)
    gitpath = ["--pathspec-from-file=-", "--pathspec-file-nul"]
    check_ignore = git_run(root, ["check-ignore", "-z", "--stdin"], stdin=names, pathspec_literals=False)
    if check_ignore.returncode not in {0, 1}:
        raise AtlasError("无法核对本次 Git 提交范围", git_error=git_failure(check_ignore))
    ignored = {name for name in os.fsdecode(check_ignore.stdout).split("\0") if name}
    if ignored & set(extra_paths):
        raise AtlasError("操作日志被 Git 忽略，请核对忽略规则后重试提交", paths=sorted(ignored & set(extra_paths)))
    task_id = plan.get("task_id") if isinstance(plan, dict) else None
    key = (task_id or plan.get("plan_id", "unknown"))[:12]
    kind = "task" if task_id else plan.get("kind", "task")
    known = [name for name in changed if name not in ignored]
    if not known:
        return {"status": "unchanged", "ignored": sorted(ignored)}
    names = "\0".join(known).encode("utf-8") + b"\0"
    filters = git_applicable_filters(root, names, git_options)
    if filters:
        raise AtlasError("资料已写入。本次变更使用外部 Git 内容过滤器，需在本地核对后手动提交", filters=filters)
    # 保留本次执行前已有的暂存，失败时也能从步骤记录分辨本次暂存。
    stage_marker = work / "git-staging.json"
    check_head = git_run(root, ["rev-parse", "--verify", "HEAD"])
    head = check_head.stdout.decode("ascii", errors="replace").strip() if not check_head.returncode else None
    first_attempt = state_of(stage_marker) == MISSING
    if first_attempt:
        staged = git_run(root, ["diff", "--cached", "--name-only", "-z", "--no-renames", "--no-ext-diff"])
        if staged.returncode:
            raise AtlasError("无法检查现有暂存", git_error=git_failure(staged))
        staged_names = set(os.fsdecode(staged.stdout).split("\0"))
        overlap = sorted(set(known) & staged_names)
        if overlap:
            raise AtlasError("本次写入的文件已有用户暂存，已保留暂存", paths=overlap)
    else:
        recorded = read_json(stage_marker)
        if recorded["head"] != head:
            committed = git_run(root, ["log", "-1", "--format=%s"])
            message = committed.stdout.decode("utf-8", errors="replace").strip()
            if message == f"Resource Atlas {kind} {key}":
                return {"status": "committed", "commit": head, "ignored": sorted(ignored)}
            raise AtlasError("自动提交开始后 HEAD 发生变化，请核对本次文件后重新规划")
        resource_paths = lambda paths: {name for name in paths if not name.startswith(".atlas/logs/")}
        if resource_paths(recorded["paths"]) != resource_paths(known):
            raise AtlasError("Git 忽略范围已变化，请重新核对提交范围")
        added = set(known) - set(recorded["paths"])
        if added:
            staged = git_run(root, ["diff", "--cached", "--name-only", "-z", "--no-renames", "--no-ext-diff"])
            if staged.returncode or added & set(os.fsdecode(staged.stdout).split("\0")):
                raise AtlasError("续跑新增路径已有用户暂存或暂存无法核对，请先核对")
            expected = recorded.setdefault("expected_blobs", {})
            expected.update({name: _worktree_blob(root, name, git_options) for name in added})
            recorded["paths"] = known
            atomic_write(stage_marker, json_text(recorded).encode("utf-8"), work)
        staged = git_run(root, ["diff", "--cached", "--name-only", "-z", "--no-renames", "--no-ext-diff"])
        if staged.returncode:
            raise AtlasError("无法检查重试前的用户暂存", git_error=git_failure(staged))
        staged_names = set(os.fsdecode(staged.stdout).split("\0"))
        overlap = set(known) & staged_names
        expected = recorded.get("expected_blobs", {})
        conflicts = sorted(name for name in overlap
                           if (name in expected and _index_blob(root, name) != expected.get(name))
                           or (name not in expected and name not in recorded["paths"]))
        if conflicts:
            raise AtlasError("续跑路径已有与本任务暂存不同的用户改动，已保留暂存", paths=conflicts)

    baseline = ({"status": "not_checked", "paths": 0, "preserved": []}
                if task_id is None or head is None else _check_task_baselines(root, plans, git_options))
    if first_attempt:
        expected_blobs = {name: _worktree_blob(root, name, git_options) for name in known}
        atomic_write(stage_marker, json_text({"head": head, "paths": known,
                                              "expected_blobs": expected_blobs}).encode("utf-8"), work)

    add = git_run(root, ["add", "-A", *gitpath], stdin=names, overrides=git_options)
    if add.returncode:
        raise AtlasError("资料已写入，Git 暂存失败", git_error=git_failure(add))
    staged = git_run(root, ["diff", "--cached", "--name-only", "-z", "--no-renames", "--no-ext-diff"])
    if staged.returncode:
        raise AtlasError("资料已写入，无法核对新暂存", git_error=git_failure(staged))
    changed_in_commit = set(known) & set(os.fsdecode(staged.stdout).split("\0"))
    if not changed_in_commit:
        return {"status": "unchanged", "ignored": sorted(ignored)}
    names = "\0".join(sorted(changed_in_commit)).encode("utf-8") + b"\0"
    commit = git_run(root, ["commit", "--only", "-q", "-m", f"Resource Atlas {kind} {key}",
                            *gitpath], stdin=names, overrides=git_options)
    if commit.returncode:
        raise AtlasError("资料已写入，Git 本地提交失败", git_error=git_failure(commit), paths=known)
    commit_id = git_run(root, ["rev-parse", "HEAD"]).stdout.decode("ascii").strip()
    return {"status": "committed", "commit": commit_id, "ignored": sorted(ignored),
            "baseline": baseline}


@contextmanager
def file_lock(lock, message, *, wait=False, **details):
    checked(lock.parent).mkdir(parents=True, exist_ok=True)
    checked(lock)
    with lock.open("a+b") as stream:
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK if wait else msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except OSError as exc:
            raise AtlasError(message, **details) from exc
        yield


@contextmanager
def apply_lock(root):
    with file_lock(root / ".atlas/apply.lock", "该资料库已有进行中的 apply", library=str(root)):
        yield


def trash_member(name, member):
    return re.fullmatch(r"\.atlas/trash/[0-9a-f]{32}/" + re.escape(member), name) is not None


def operation_path(root, operation):
    name = operation["path"]
    target = child(root, name)
    parts = relative(name).parts
    area = path_key(parts[0])
    trash_archive = operation.get("resource_transfer") == "restore" and trash_member(name, "archive")
    if area == ".atlas" and name not in INTERNAL and not trash_archive:
        raise AtlasError(f"计划不能直接修改内部路径 {name}")
    if area == ".git" and (name != ".git" or operation["action"] != "git-init"):
        raise AtlasError(f"计划不能直接修改 Git 内部路径 {name}")
    return target


def check_operation(root, operation):
    target = operation_path(root, operation)
    action = operation.get("action")
    after = operation.get("after")
    if action == "write" and after == file_state(operation["content"].encode("utf-8")):
        return target
    if action == "copy" and after.get("kind") == "file":
        checked(absolute(operation["source"]))
        return target
    if action == "move-directory" and after == MISSING and operation.get("before") == DIRECTORY:
        destination = move_destination(root, operation)
        if within(destination, target) or within(target, destination) or operation["tree"].get("") != DIRECTORY:
            raise AtlasError("计划中的原始目录移动范围无效")
        return target
    if ((action == "mkdir" and after == DIRECTORY)
            or (action == "git-init" and operation["path"] == ".git" and after == DIRECTORY)
            or (action == "archive" and after == MISSING and operation["before"].get("kind") == "file")):
        return target
    raise AtlasError(f"计划操作无效 {operation.get('path')}")


def move_destination(root, operation):
    name = operation["destination"]
    segments = relative(name).parts
    transfer = operation.get("resource_transfer")
    if transfer is not None:
        source = operation["path"]
        archive, active = (name, source) if transfer == "trash" else (source, name)
        active_parts = relative(active).parts
        if (transfer not in {"trash", "restore"} or not trash_member(archive, "archive")
                or len(active_parts) != 2 or path_key(active_parts[0]) in RESERVED_ROOT
                or operation["tree"].get("brief.md", MISSING)["kind"] != "file"):
            raise AtlasError("回收计划的档案位置无效")
        return child(root, name)
    if (len(segments) != 5 or path_key(segments[0]) in {".atlas", ".git", ".obsidian"}
            or segments[2] != "original" or not segments[3].startswith("adopted-")):
        raise AtlasError(f"现有目录只能移入新档案的原始内容目录 {name}")
    return child(root, name)


def operation_state(root, operation):
    target = operation_path(root, operation)
    current = state_of(target)
    if operation["action"] == "git-init" and current != MISSING and not repo_here(root):
        raise AtlasError("存在不完整的 Git 初始化，请核对 .git 后再重试", path=str(target))
    if operation["action"] == "move-directory":
        destination = move_destination(root, operation)
        saved = state_of(destination)
        if current == DIRECTORY and saved == MISSING:
            return current
        if current == MISSING and saved == DIRECTORY and inventory(destination, operation["limit"]) == operation["tree"]:
            return current
        raise AtlasError("旧档案和原始内容保存位置已变化", path=str(target), destination=str(destination))
    return current


def backup_path(root, plan_id, name):
    return child(root, f".atlas/backups/{plan_id}/replaced/{name}")


def step_overlay(base, keys, guard, after, actual, is_pending):
    mode = guard["mode"]
    if mode == "catalog":
        reserved = RESERVED_ROOT | {path_key(name) for name in guard["collection_dirs"]}
        if len(keys) == 3 and keys[-1] == "brief.md" and path_key(keys[0]) not in reserved:
            if not is_pending or actual.get("/".join(keys)) == after:
                base["/".join(keys)] = after
        return
    if mode == "kind":
        after = {"kind": after["kind"]}
    if mode in {"path", "kind"} and keys:
        if after != MISSING and (not is_pending or actual.get("") == DIRECTORY):
            base[""] = DIRECTORY
        return
    if mode == "resource-extras" and (not keys or path_key(keys[0]) in RESOURCE_FILES):
        return
    if mode == "tree":
        for depth in range(len(keys)):
            key = "/".join(keys[:depth])
            if not is_pending or actual.get(key) == DIRECTORY:
                base.setdefault(key, DIRECTORY)
    key = "/".join(keys)
    if not is_pending or actual.get(key, MISSING) == after:
        base[key] = after


def overlay_move(base, guard, path, source, destination, tree, actual, applied):
    if applied and within(path, source):
        base.clear()
        if guard["mode"] in {"path", "kind"}:
            base[""] = MISSING
    elif applied and within(source, path):
        prefix = source.relative_to(path).as_posix()
        if guard["mode"] not in {"path", "kind"}:
            for name in list(base):
                if name == prefix or name.startswith(prefix + "/"):
                    base.pop(name)
    if within(destination, path):
        prefix = destination.relative_to(path).parts
        for key, entry in tree.items():
            parts = prefix + relative(key).parts if key else prefix
            step_overlay(base, parts, guard, entry, actual, not applied)


def execute_step(root, plan_id, operation, work):
    before = operation["before"]
    target = operation_path(root, operation)
    actual = operation_state(root, operation)
    if actual == operation["after"]:
        return
    if actual != before:
        raise AtlasError("执行时目标已变化", path=operation["path"])
    action = operation["action"]
    if action == "git-init":
        result = git_run(root, ["init", "-q", "--template="])
        if result.returncode or not repo_here(root):
            raise AtlasError("Git 初始化失败，前面的资料保留", git_error=git_failure(result))
        return
    if action == "mkdir":
        target.mkdir(parents=True, exist_ok=True)
        return
    if action == "move-directory":
        saved = move_destination(root, operation)
        checked(saved.parent).mkdir(parents=True, exist_ok=True)
        if inventory(target, operation["limit"]) != operation["tree"] or state_of(saved) != MISSING:
            raise AtlasError("完整保全前旧目录或目标已变化", path=str(target), destination=str(saved))
        os.rename(checked(target), checked(saved))
        return
    if before.get("kind") == "file" and action != "archive":
        backup = backup_path(root, plan_id, operation["path"])
        saved = state_of(backup)
        if saved == MISSING:
            backup.parent.mkdir(parents=True, exist_ok=True)
            saved_copy = stage_copy(target, before, work)
            os.replace(checked(saved_copy), checked(backup))
        elif saved != before:
            raise AtlasError("恢复位置已有内容，请核对", path=str(backup))
    if state_of(target) != before:
        raise AtlasError("执行前目标已变化", path=operation["path"])
    if action == "archive":
        backup = backup_path(root, plan_id, operation["path"])
        if state_of(backup) != MISSING:
            raise AtlasError("回收位置已有内容，请核对", path=str(backup))
        backup.parent.mkdir(parents=True, exist_ok=True)
        if state_of(target) != before:
            raise AtlasError("归档前目标已变化", path=operation["path"])
        os.rename(checked(target), checked(backup))
    elif action == "write":
        atomic_write(target, operation["content"].encode("utf-8"), work, before=before)
    elif action == "copy":
        copy = stage_copy(absolute(operation["source"]), operation["after"], work)
        target.parent.mkdir(parents=True, exist_ok=True)
        if state_of(target) != before:
            raise AtlasError("复制后目标已变化", path=operation["path"], temporary=str(copy))
        os.replace(checked(copy), checked(target))
