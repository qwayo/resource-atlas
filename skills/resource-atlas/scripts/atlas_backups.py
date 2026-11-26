"""核对 Git 中的确切内容后，回收已结束计划的重复执行备份。"""

from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
import re
import shutil
import subprocess
import uuid

from atlas_fs import (AtlasError, MISSING, absolute, atomic_write, checked, child, file_state,
                      git_failure, git_run, inventory, json_text, path_kind, read_json,
                      repo_here, safe_direntries, state_of, within)


def recycle_location(root, config):
    location = config.get("storage", {}).get("recycle_root")
    if location:
        target = checked(absolute(location))
    elif os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
        target = checked(absolute(base / "Resource Atlas" / "RecycleBin"))
    else:
        return None
    if within(target, root) or within(root, target):
        raise AtlasError("回收目录必须位于资料库之外，且不能是资料库的祖先目录", recycle_root=str(target))
    return target


def git_versions(root, name):
    """只接受可达提交内同一路径的原始字节；不运行 checkout、过滤器或工作树恢复。"""
    result = git_run(root, ["log", "--all", "--full-history", "--format=%H", "--", name])
    if result.returncode:
        raise AtlasError("无法核实备份的 Git 历史", git_error=git_failure(result))
    versions = {}
    for revision in dict.fromkeys(result.stdout.decode("ascii").splitlines()):
        if not re.fullmatch(r"[0-9a-f]{40,64}", revision):
            raise AtlasError("Git 返回了无效的提交标识")
        blob = git_run(root, ["cat-file", "blob", f"{revision}:{name}"])
        if blob.returncode == 0:
            fingerprint = file_state(blob.stdout)
            versions.setdefault(fingerprint["sha256"], {"commit": revision, "path": name, "fingerprint": fingerprint})
    return versions


def recycle_backups(root, config, *, plan_ids=None, notify=None):
    """调用者持有 apply 锁；notify 必须在移动前后可靠写入操作日志。"""
    result = {"status": "unchanged", "moved": [], "retained": [], "errors": []}
    base = child(root, ".atlas/backups")
    if path_kind(base) == "missing":
        return result
    if not repo_here(root):
        return {**result, "status": "retained", "reason": "没有可用的本库 Git 历史"}
    revisions = git_run(root, ["rev-list", "--all", "-n", "1"])
    if revisions.returncode:
        raise AtlasError("无法确认 Git 可达提交", git_error=git_failure(revisions))
    if not revisions.stdout.strip():
        return {**result, "status": "retained", "reason": "Git 尚无可达提交，现有备份全部保留"}
    destination_root = recycle_location(root, config)
    if destination_root is None:
        return {**result, "status": "retained", "reason": "尚未配置库外回收目录"}
    folders = [child(base, value) for value in plan_ids] if plan_ids is not None else safe_direntries(base)
    batch = destination_root / f"{root.name}-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:10]}"
    versions = {}
    manifest = {"library": str(root), "entries": []}

    def save_manifest():
        atomic_write(child(batch, "manifest.json"), json_text(manifest).encode("utf-8"))

    for folder in folders:
        plan_id = folder.name
        if path_kind(folder) == "missing":
            continue
        if not re.fullmatch(r"[0-9a-f]{64}", plan_id) or path_kind(folder) != "directory":
            result["retained"].append({"path": str(folder), "reason": "不是可确认的计划备份目录"})
            continue
        journal_path = child(root, f".atlas/journal/{plan_id}.json")
        try:
            journal = read_json(journal_path) if path_kind(journal_path) == "file" else {}
            if journal.get("plan_id") != plan_id or not journal.get("finished") or journal.get("pending") is not None:
                result["retained"].append({"path": str(folder), "reason": "计划未结束或缺少可确认的恢复记录"})
                continue
            replaced = child(folder, "replaced")
            rows = inventory(replaced)
            for name, fingerprint in rows.items():
                if fingerprint.get("kind") != "file":
                    continue
                source = child(replaced, name)
                if name not in versions:
                    versions[name] = git_versions(root, name)
                proof = versions[name].get(fingerprint["sha256"])
                if proof is None or proof["fingerprint"] != fingerprint:
                    result["retained"].append({"path": str(source), "reason": "Git 可达提交中没有逐字节一致的版本"})
                    continue
                target = child(batch, f"{plan_id}/replaced/{name}")
                if not within(source, base) or not within(target, destination_root):
                    raise AtlasError("备份回收路径越界")
                if state_of(target) != MISSING or state_of(source) != fingerprint:
                    raise AtlasError("备份或回收目标已变化", path=str(source))
                row = {"source": str(source), "destination": str(target), "git": proof, "status": "pending"}
                if notify:
                    notify("准备回收备份", row)
                manifest["entries"].append(row)
                save_manifest()
                checked(target.parent).mkdir(parents=True, exist_ok=True)
                # 重新检查路径和内容，移动单个常规文件，保留相对路径与可恢复清单。
                if state_of(checked(source)) != fingerprint or state_of(checked(target)) != MISSING:
                    raise AtlasError("移动前备份或目标已变化", path=str(source))
                shutil.move(str(source), str(target))
                if state_of(target) != fingerprint:
                    raise AtlasError("回收后的文件校验失败，请核对保留清单", manifest=str(batch / "manifest.json"))
                row["status"] = "moved"
                result["moved"].append(dict(row))
                save_manifest()
                if notify:
                    notify("备份已移入回收目录", row)
        except (AtlasError, OSError, subprocess.SubprocessError) as exc:
            from atlas_history import HistoryWriteError
            if isinstance(exc, HistoryWriteError):
                result["status"] = "partial"
                result["errors"].append({"path": str(folder), "message": str(exc), "stage": "logging"})
                if manifest["entries"]:
                    result["manifest"] = str(batch / "manifest.json")
                exc.details["recycle"] = result
                raise
            result["errors"].append({"path": str(folder), "message": str(exc)})
    result["status"] = "partial" if result["errors"] else "recycled" if result["moved"] else "retained" if result["retained"] else "unchanged"
    if manifest["entries"]:
        result["manifest"] = str(batch / "manifest.json")
    return result
