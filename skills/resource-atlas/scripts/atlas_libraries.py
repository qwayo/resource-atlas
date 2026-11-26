"""保存在本机配置目录的资料库位置登记。"""

from __future__ import annotations

import os
from pathlib import Path

from atlas_fs import AtlasError, MISSING, absolute, atomic_write, checked, file_lock, file_state, path_kind


LEGACY_REGISTRY = Path(__file__).resolve().parents[1] / "libraries.txt"


def registry_path():
    location = os.environ.get("RESOURCE_ATLAS_CONFIG_DIR")
    if not location:
        if os.name == "nt":
            location = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "Resource Atlas"
        else:
            location = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "resource-atlas"
    return Path(location) / "libraries.txt"


def location_key(value):
    return os.path.normcase(os.path.normpath(value))


def read_entries(path):
    checked(path)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return [], MISSING
    try:
        contents = raw.decode("utf-8-sig")
    except UnicodeError as exc:
        raise AtlasError("资料库位置文件需使用 UTF-8", registry=str(path)) from exc
    entries = {}
    for line in contents.splitlines():
        value = line.strip()
        if value:
            entries.setdefault(location_key(value), value)
    return list(entries.values()), file_state(raw)


def read_registry():
    entries, before = read_entries(registry_path())
    return read_entries(LEGACY_REGISTRY)[0] if before == MISSING else entries


def write_entries(path, entries, before):
    contents = "".join(f"{entry}\n" for entry in entries)
    atomic_write(path, contents.encode("utf-8"), before=before)


def migrate_registry(source):
    source = absolute(source)
    registry = registry_path()
    with file_lock(registry.with_suffix(".lock"), "资料库位置文件正被另一操作使用，请稍后重试", wait=True):
        legacy, legacy_before = read_entries(source)
        if legacy_before == MISSING:
            raise AtlasError("未找到要迁移的资料库位置文件", path=str(source))
        entries, before = read_entries(registry)
        existing = {location_key(value) for value in entries}
        added = [value for value in legacy if location_key(value) not in existing]
        if added or before == MISSING:
            write_entries(registry, [*entries, *added], before)
    return {"status": "migrated" if added or before == MISSING else "already_migrated",
            "registry": str(registry), "source": str(source), "added": len(added)}


def registered_root(value):
    if not Path(value).expanduser().is_absolute():
        raise AtlasError("资料库位置文件中每行应为完整的根目录路径", path=value)
    root = checked(absolute(value))
    if root == root.parent or path_kind(root) not in {"missing", "directory"}:
        raise AtlasError("库根必须是盘符下的目录", path=value)
    return root


def register_root(root):
    value = str(root)
    registry = registry_path()
    with file_lock(registry.with_suffix(".lock"), "资料库位置文件正被另一操作使用，请稍后重试", wait=True):
        entries, before = read_entries(registry)
        if before == MISSING:
            entries, _ = read_entries(LEGACY_REGISTRY)
        known = location_key(value) in {location_key(entry) for entry in entries}
        if not known:
            entries.append(value)
        if not known or before == MISSING:
            write_entries(registry, entries, before)
    return {"status": "already_registered" if known else "registered", "registry": str(registry), "library": value}
