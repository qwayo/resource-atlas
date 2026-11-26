#!/usr/bin/env python3
"""Resource Atlas 确定性资料操作入口。"""

from __future__ import annotations

import argparse
from importlib import metadata, util
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

sys.dont_write_bytecode = True

from atlas_execution import apply_plan
from atlas_fs import AtlasError, MAX_ENTRIES, absolute, checked, is_link, path_key


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise AtlasError(message, usage=self.format_usage().strip())


def arguments():
    parser = JsonArgumentParser(description="Resource Atlas 资料库操作")
    commands = parser.add_subparsers(dest="command", required=True)
    doctor = commands.add_parser("doctor", help="检查本机运行依赖和库配置定位")
    doctor.add_argument("--library")
    libraries = commands.add_parser("libraries", help="列出已登记资料库及配置状态")
    registry = libraries.add_mutually_exclusive_group()
    registry.add_argument("--add", metavar="PATH", help="登记一个已初始化的资料库")
    registry.add_argument("--migrate", metavar="PATH", help="将旧 libraries.txt 的登记合并到本机配置目录")
    for name in ("init-plan", "collect-plan", "update-plan", "reindex-plan"):
        command = commands.add_parser(name)
        command.add_argument("--library")
        command.add_argument("--out", required=True)
        command.add_argument("--html")
        if name in {"init-plan", "update-plan", "reindex-plan"}:
            command.add_argument("--preserve-and-rebuild", action="append", metavar="RELPATH", default=[])
        if name == "reindex-plan":
            command.add_argument("--catalog-only", action="store_true", help="仅刷新入口与导航，不重建报告")
        if name == "init-plan":
            command.add_argument("--config")
        if name in {"collect-plan", "update-plan"}:
            command.add_argument("--draft", required=True)
        if name == "collect-plan":
            command.add_argument("--adopt")
        if name == "update-plan":
            command.add_argument("--resource", required=True)
    inspect = commands.add_parser("inspect")
    inspect.add_argument("--library")
    inspect.add_argument("--task-id")
    inspect.add_argument("--detail", action="store_true", help="展开巡检和 Git 明细")
    inspect.add_argument("--log", action="store_true", help="将巡检结果记入操作日志")
    log = commands.add_parser("log", help="按日期或任务查看操作日志")
    log.add_argument("--library")
    log_filter = log.add_mutually_exclusive_group(required=True)
    log_filter.add_argument("--date", metavar="YYYY-MM-DD")
    log_filter.add_argument("--task-id")
    task_start = commands.add_parser("task-start", help="研究或维护开始时记录任务，尚未生成计划也可记录")
    task_start.add_argument("--library")
    task_start.add_argument("--kind", choices=("setup", "collect", "update", "reindex", "inspect", "recycle"), required=True)
    task_start.add_argument("--summary", required=True)
    task_start.add_argument("--task-id", help="重试或续跑既有任务时使用")
    task_finish = commands.add_parser("task-finish", help="校验并收尾管理任务，按库设置提交一次")
    task_finish.add_argument("--library")
    task_finish.add_argument("--task-id", required=True)
    task_finish.add_argument("--outcome", choices=("success", "partial", "failed", "unchanged", "cancelled"), required=True)
    task_finish.add_argument("--summary", required=True)
    recycle = commands.add_parser("recycle-backups", help="按 Git 内容与续跑依赖核对并回收历史备份")
    recycle.add_argument("--library")
    recycle.add_argument("--task-id")
    search = commands.add_parser("search", help="按相关性查找资料库中的资源")
    search.add_argument("--library")
    search.add_argument("query", help="资源名称或用途关键词")
    search.add_argument("--limit", type=int, default=10, help="最多返回的条数，默认 10")
    serve = commands.add_parser("serve", help="启动本机资料库网页服务")
    serve.add_argument("--library")
    serve.add_argument("--port", type=int)
    serve.add_argument("--open", dest="open_browser", action="store_true", help="在后台启动或复用服务，并打开浏览器")
    stop = commands.add_parser("stop", help="停止当前资料库的本机网页服务")
    stop.add_argument("--library")
    shortcuts = commands.add_parser("portal-shortcuts", help="生成或修复本资料库的 Windows 网页启停快捷方式")
    shortcuts.add_argument("--library")
    measure = commands.add_parser("measure")
    measure.add_argument("--path", required=True)
    measure.add_argument("--depth", type=int, default=2)
    measure.add_argument("--max-files", type=int, default=MAX_ENTRIES)
    apply = commands.add_parser("apply")
    apply.add_argument("--plan", required=True)
    apply.add_argument("--approved", required=True)
    apply.add_argument("--task-id", help="关联研究开始时创建的管理任务")
    validate = commands.add_parser("validate")
    scope = validate.add_mutually_exclusive_group()
    scope.add_argument("--library")
    scope.add_argument("--resource")
    return parser.parse_args()


def show(data):
    result = json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    sys.stdout.buffer.write(result.encode("utf-8", errors="backslashreplace"))


def doctor(location):
    available = util.find_spec("yaml") is not None
    try:
        yaml_version = metadata.version("PyYAML") if available else None
    except metadata.PackageNotFoundError:
        yaml_version = None
    git = shutil.which("git")
    result = {"status": "ready" if available else "missing_dependency", "python": sys.version.split()[0],
              "pyyaml": {"available": available, "version": yaml_version},
              "git": {"available": git is not None, "path": git}, "library": None}
    viewer_available = util.find_spec("markdown_it") is not None
    result["viewer"] = {"available": viewer_available, "dependency": "markdown-it-py",
                        "message": None if viewer_available else "浏览入口需配置 requirements.txt 中的 markdown-it-py；收录命令仍可使用。"}
    if not available:
        result["message"] = "此入口需要 PyYAML，请在已有 Python 环境中配置后重试。"
        return result, 2
    from atlas_store import CONFIG, Library, locate_library
    try:
        root = locate_library(location, required=False)
        library = Library(root, unconfigured=True) if root else None
    except (AtlasError, OSError) as exc:
        return {**result, "status": "invalid_configuration", "message": str(exc), **getattr(exc, "details", {})}, 2
    if library:
        result["library"] = {"path": str(root), "config": str(root / CONFIG),
                             "initialized": library.config_before["kind"] == "file"}
    return result, 0


def measure(location, depth, limit):
    if depth < 0 or limit < 1:
        raise AtlasError("depth 应为非负整数，max-files 应为正整数")
    root = absolute(location)
    # 入口本身可报告为跳过；入口上级一律不能通过重解析点。
    checked(root.parent)
    issues = []
    displayed = {}
    counter = 0
    total_issues = 0
    capped = False
    stack = [(root, (), None)]

    def add_issue(name, kind, message):
        nonlocal total_issues
        total_issues += 1
        if len(issues) < 100:
            issues.append({"path": name, "kind": kind, "message": message})

    def mark_incomplete(parts):
        for count in range(min(len(parts), depth) + 1):
            name = "/".join(parts[:count]) or "."
            if name in displayed:
                displayed[name]["complete"] = False

    while stack:
        path, parts, entries = stack.pop()
        if entries is not None:
            entry = next(entries, None)
            if entry is not None:
                stack.append((path, parts, entries))
                stack.append((entry, (*parts, entry.name), None))
            continue
        name = "/".join(parts) or "."
        if counter >= limit:
            add_issue(name, "limit", f"达到扫描上限 {limit} 个条目")
            capped = True
            mark_incomplete(parts)
            break
        counter += 1
        row = {"path": name, "kind": "unknown", "size_bytes": 0, "file_count": 0, "complete": True}
        if len(parts) <= depth:
            displayed[name] = row
        try:
            info = path.lstat()
            if is_link(info):
                row["kind"] = "link"
                add_issue(name, "skipped_link", "跳过符号链接、junction 或其他重解析点")
                mark_incomplete(parts)
            elif stat.S_ISDIR(info.st_mode):
                row["kind"] = "directory"
                stack.append((path, parts, iter(sorted(path.iterdir(), key=lambda entry: path_key(entry.name)))))
            elif stat.S_ISREG(info.st_mode):
                row["kind"] = "file"
                for count in range(min(len(parts), depth) + 1):
                    ancestor = "/".join(parts[:count]) or "."
                    displayed[ancestor]["size_bytes"] += info.st_size
                    displayed[ancestor]["file_count"] += 1
            else:
                add_issue(name, "skipped_special", "跳过非普通文件")
                mark_incomplete(parts)
        except OSError as exc:
            add_issue(name, "unreadable", str(exc))
            mark_incomplete(parts)
    if capped:
        for path, parts, _ in stack:
            mark_incomplete(parts)
    totals = displayed.pop(".")
    return {"status": "measured" if not total_issues else "incomplete", "path": str(root), "kind": totals["kind"],
            "depth": depth, "max_entries": limit, "entries_seen": counter, "metric": "logical_file_bytes",
            "scope": "通过可访问的文件属性累计逻辑字节，depth 只控制输出层级。", "size_bytes": totals["size_bytes"],
            "file_count": totals["file_count"], "complete": not total_issues, "issue_count": total_issues,
            "entries": list(displayed.values()), "issues": issues}


def run(args):
    command = args.command
    if command == "doctor":
        return doctor(args.library)
    if command == "measure":
        return measure(args.path, args.depth, args.max_files), 0
    if command == "apply":
        result = apply_plan(args.plan, args.approved, task_id=args.task_id)
        create_shortcuts = result.pop("create_portal_shortcuts", False)
        code = 0
        if result["kind"] == "init":
            from atlas_store import register_library
            from atlas_libraries import registry_path
            try:
                result["registration"] = register_library(result["library"])
            except (AtlasError, OSError, ValueError) as exc:
                result["registration"] = {"status": "failed", "registry": str(registry_path()), "message": str(exc)}
                code = 2
        if create_shortcuts and os.name == "nt":
            from atlas_shortcuts import generate
            try:
                result["portal_shortcuts"] = generate(result["library"])
            except (AtlasError, OSError, ValueError, subprocess.SubprocessError) as exc:
                result["portal_shortcuts"] = {"status": "failed", "message": str(exc),
                                              **getattr(exc, "details", {})}
                code = 2
        return result, code
    if util.find_spec("yaml") is None:
        raise AtlasError("此命令依赖 PyYAML，可用 doctor 检查环境")
    from atlas_store import (collect_plan, init_plan, inspect, list_libraries, locate_library, register_library,
                             reindex_plan, update_plan, validate, write_plan)
    if command == "libraries":
        if args.migrate:
            from atlas_libraries import migrate_registry
            return migrate_registry(args.migrate), 0
        return register_library(args.add) if args.add else list_libraries(), 0
    if command == "validate":
        result = validate(resource=args.resource) if args.resource else validate(root=locate_library(args.library))
        return result, 0 if result["valid"] else 2
    root = locate_library(args.library)
    if command == "log":
        from atlas_history import query_date, task_details
        return (query_date(root, args.date) if args.date else task_details(root, args.task_id)), 0
    if command in {"task-start", "task-finish", "recycle-backups"}:
        import atlas_history as history
        if command in {"task-start", "task-finish"}:
            from atlas_fs import apply_lock
            with apply_lock(root):
                if command == "task-start":
                    return history.begin(root, args.kind, args.summary, args.task_id), 0
                from atlas_trash import recover_pending_locked
                recover_pending_locked(root)
                return history.finalize_locked(root, args.task_id, args.outcome, args.summary), 0
        from atlas_store import Library
        result = history.recycle_library(root, Library(root).config, args.task_id)
        return result, 2 if result["errors"] else 0
    if command == "search":
        from atlas_search import search
        return search(root, args.query, limit=args.limit), 0
    if command == "portal-shortcuts":
        from atlas_shortcuts import generate
        return generate(root), 0
    if command == "stop":
        from atlas_service import stop
        return stop(root), 0
    if command == "serve":
        if args.open_browser:
            from atlas_service import open_library
            return open_library(root, port=args.port), 0
        from atlas_server import serve
        serve(root, port=args.port)
        return {"status": "stopped", "library": str(root)}, 0
    if command == "inspect":
        return inspect(root, args.task_id, detailed=args.detail, log=args.log), 0
    if command == "init-plan":
        plan = init_plan(root, args.config, args.preserve_and_rebuild)
    elif command == "collect-plan":
        plan = collect_plan(root, args.draft, args.adopt)
        if plan.get("status") in {"reuse_candidate", "restore_candidate"}:
            return plan, 0
    elif command == "update-plan":
        plan = update_plan(root, args.resource, args.draft, args.preserve_and_rebuild)
    else:
        plan = reindex_plan(root, args.preserve_and_rebuild, catalog_only=args.catalog_only)
    result = write_plan(plan, args.out, args.html)
    return result, 2 if result["conflicts"] else 0


def main():
    try:
        data, code = run(arguments())
    except (AtlasError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        data = {"status": "error", "message": str(exc), **getattr(exc, "details", {})}
        code = 2
    show(data)
    return code


if __name__ == "__main__":
    if sys.version_info < (3, 10):
        show({"status": "unsupported_python", "message": "需要 Python 3.10 或更高版本。"})
        sys.exit(2)
    sys.exit(main())
