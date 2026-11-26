"""Resource Atlas 的库级发现、收录、更新和索引计划。"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from html import unescape
import os
from pathlib import Path
import re
import shutil
import uuid
from urllib.parse import unquote, urlsplit

from atlas_bases import base_semantics, is_managed_base, read_base, unchanged_base
from atlas_catalog import build_catalog, catalog_text, compare_catalog, render_launcher
from atlas_content import (brief_generated, dump_yaml, image_valid, is_prompt,
                           load_yaml, new_brief, object_array, parse_brief, prepare_research,
                           primary_identity, read_utf8, reject_video, require_text, schema_one,
                           text_array, validate_asset, validate_metadata, validate_research)
from atlas_execution import execution_findings
from atlas_fs import (AtlasError, CATALOG_PATH, DIRECTORY, LEGACY_REPORT, MAX_ENTRIES, MISSING,
                      PLAN_VERSION, PORTAL_ASSETS, PORTAL_FILES, REPORT, RESERVED_ROOT, absolute,
                      atomic_write, catalog_snapshot, checked, child, component, digest, file_state,
                      git_status, inventory, json_text, make_guard, path_key, path_kind, read_json,
                      relative, repo_here, safe_direntries, snapshot, state_of, within)
from atlas_views import nav_files
from atlas_libraries import read_registry, register_root, registered_root, registry_path


SKILL = Path(__file__).resolve().parents[1]
CONFIG = ".atlas/config.yaml"
STATE = ".atlas/state.json"
INTAKE = "original/intake.json"
ASSET_MANIFEST = "assets/manifest.json"
GITIGNORE = "# Resource Atlas 本机文件\n/apply.lock\n/journal/\n/work/\n/backups/\n/trash/\n/local/\n"


def empty_state():
    return {"schema_version": 1, "generated": {}, "resources": {}}


def locate_library(value=None, *, required=True):
    if value:
        path = checked(absolute(value))
    else:
        here = absolute(Path.cwd())
        path = next((parent for parent in (here, *here.parents)
                     if path_kind(child(parent, CONFIG)) == "file"), None)
        if path is None:
            entries = read_registry()
            if len(entries) > 1:
                raise AtlasError("已登记多个资料库，请选择后通过 --library 指定根目录",
                                 status="library_selection_required", registry=str(registry_path()), libraries=entries)
            if entries:
                path = registered_root(entries[0])
    if path is None and required:
        raise AtlasError("尚未登记资料库，请通过 --library 提供 setup 的目标目录",
                         registry=str(registry_path()))
    if path is not None and (path == path.parent or path_kind(path) not in {"missing", "directory"}):
        raise AtlasError(f"库根必须是盘符下的目录 {path}")
    return path


def list_libraries():
    entries = read_registry()
    libraries = []
    for value in entries:
        row = {"path": value}
        try:
            root = registered_root(value)
            if path_kind(root) == "missing":
                row["status"] = "unavailable"
            elif path_kind(child(root, CONFIG)) == "missing":
                row["status"] = "uninitialized"
            else:
                library = Library(root)
                row.update(name=library.config["library_name"], status="configured")
        except (AtlasError, OSError, ValueError) as exc:
            row.update(status="error", message=str(exc))
        libraries.append(row)
    return {"registry": str(registry_path()), "libraries": libraries}


def register_library(value):
    root = registered_root(str(absolute(value)))
    Library(root)
    return register_root(root)


def overlay_config(base, custom):
    result = dict(base)
    for key, value in custom.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = overlay_config(result[key], value)
        else:
            result[key] = value
    return result


def validate_config(config):
    schema_one(config, "资料库配置")
    require_text(config.get("library_name"), "library_name")
    collection = component(config.get("collections_dir"))
    if path_key(collection) in RESERVED_ROOT:
        raise AtlasError("collections_dir 与资料库保留名称冲突")
    for domain in text_array(config.get("domains"), "domains"):
        if path_key(component(domain)) in RESERVED_ROOT | {path_key(collection)}:
            raise AtlasError(f"领域与资料库保留名称冲突 {domain}")
    text_array(config.get("types"), "types")
    for section, fields in {"git": ("enabled", "auto_commit"), "views": ("markdown", "obsidian")}.items():
        group = config.get(section)
        if not isinstance(group, dict) or any(type(group.get(name)) is not bool for name in fields):
            raise AtlasError(f"配置 {section} 的开关应为布尔值")
    if config["git"]["auto_commit"] and not config["git"]["enabled"]:
        raise AtlasError("启用 git.auto_commit 时需要 git.enabled 为 true")
    for section in ("research", "storage", "tools"):
        if not isinstance(config.get(section), dict):
            raise AtlasError(f"配置 {section} 应为对象")
    limit = config["research"].get("max_scan_files")
    if type(limit) is not int or limit < 1:
        raise AtlasError("research.max_scan_files 应为正整数")
    depth = config["research"].get("directory_depth")
    if type(depth) is not int or depth < 0:
        raise AtlasError("research.directory_depth 应为非负整数")
    for key in ("temp_root", "recycle_root"):
        location = config["storage"].get(key)
        if location is not None and (not isinstance(location, str) or not Path(location).is_absolute()):
            raise AtlasError(f"storage.{key} 应为空或绝对路径")
    viewer = config.get("viewer")
    if not isinstance(viewer, dict):
        raise AtlasError("配置 viewer 应为对象")
    port = viewer.get("port")
    if type(port) is not int or not 1 <= port <= 65535:
        raise AtlasError("viewer.port 应为 1 到 65535 之间的整数")
    page_size = viewer.get("page_size")
    if type(page_size) is not int or page_size < 1:
        raise AtlasError("viewer.page_size 应为正整数")
    if viewer.get("obsidian_vault") is not None:
        require_text(viewer["obsidian_vault"], "viewer.obsidian_vault")
    return config


def processor():
    names = ("scripts/atlas_content.py", "scripts/atlas_store.py", "scripts/atlas_views.py",
             "scripts/atlas_markdown.py", "scripts/atlas_bases.py")
    signatures = {name: state_of(SKILL / name) for name in names}
    return digest(signatures)


def fingerprint_field(value):
    return file_state(value.replace("\r\n", "\n").encode("utf-8"))["sha256"] if value is not None else None


def metadata_fingerprints(metadata):
    return {"metadata": digest(metadata),
            "metadata_except_fav": digest({key: value for key, value in metadata.items() if key != "fav"})}


def record_issue(kind, path, message, **details):
    return {"kind": kind, "path": path, "message": message, **details}


def generated_matches(library, name, current, previous):
    if current == previous.get("fingerprint"):
        return True
    return (current.get("kind") == "file" and is_managed_base(name, previous.get("role"))
            and unchanged_base(read_base(library.path(name), current), previous))


class Library:
    def __init__(self, root, *, unconfigured=False):
        self.root = root
        self.config_path = child(root, CONFIG)
        self.state_path = child(root, STATE)
        self.default_path = SKILL / "assets" / "default-config.yaml"
        default = load_yaml(read_utf8(self.default_path), str(self.default_path))
        self.config_before = state_of(self.config_path)
        if self.config_before == MISSING:
            if not unconfigured:
                raise AtlasError("资料库尚未初始化，请先创建 init-plan", library=str(root))
            self.config = validate_config(default)
        else:
            local = load_yaml(read_utf8(self.config_path, self.config_before), str(self.config_path))
            self.config = validate_config(overlay_config(default, local))
        self.state_before = state_of(self.state_path)
        self.state = read_json(self.state_path, self.state_before) if self.state_before != MISSING else empty_state()
        schema_one(self.state, "资料库处理记录")
        for name in ("generated", "resources"):
            if not isinstance(self.state.get(name), dict) or not all(isinstance(row, dict) for row in self.state[name].values()):
                raise AtlasError(f"资料库处理记录 {name} 无法识别")
        self.limit = self.config["research"]["max_scan_files"]
        self.collection_dirs = [self.config["collections_dir"]]
        self.version = processor()

    def path(self, name):
        return child(self.root, name)

    def catalog(self):
        snapshot = catalog_snapshot(self.root, self.collection_dirs, self.limit)
        records = {}
        problems = []
        for path, fingerprint in snapshot.items():
            folder = path.rsplit("/", 1)[0]
            try:
                if fingerprint["kind"] != "file":
                    raise AtlasError("简报不是可直接读取的常规文件")
                text = read_utf8(self.path(path), fingerprint)
                brief = parse_brief(text, path)
                records[folder] = {"path": folder, "brief": brief, "metadata": brief.metadata}
                if brief.metadata["domain"] != folder.split("/")[0]:
                    problems.append(record_issue("domain_mismatch", folder, "简报 domain 与实际领域目录不一致",
                                                 declared=brief.metadata["domain"]))
            except (AtlasError, OSError) as exc:
                problems.append(record_issue("invalid_brief", folder, str(exc)))
        return records, problems, snapshot


class Plan:
    def __init__(self, kind, library, summary, preserve=()):
        self.library = library
        self.state = {"schema_version": 1,
                      "generated": dict(library.state["generated"]),
                      "resources": dict(library.state["resources"])}
        self.data = {"schema_version": PLAN_VERSION, "kind": kind, "library": str(library.root),
                     "summary": summary, "operations": [], "guards": [], "warnings": [], "conflicts": [],
                     "config": library.config, "auto_commit": library.config["git"]["auto_commit"]}
        self._guards = {}
        self._operations = {}
        self._preserve = {relative(value.replace("\\", "/")).as_posix() for value in preserve}
        self._preserved = set()
        self.guard(library.config_path, "当前资料库配置", rows={"": library.config_before})
        self.guard(library.state_path, "当前资料库处理记录", rows={"": library.state_before})

    def guard(self, path, role, mode="path", *, rows=None):
        key = (path, mode)
        entry = self._guards.get(key)
        if entry is not None:
            if rows is not None and entry["snapshot"] != rows:
                raise AtlasError(f"计划生成期间输入变化 {path}")
            return entry["snapshot"]
        entry = make_guard(path, role, mode, limit=self.library.limit,
                           collection_dirs=self.library.collection_dirs, rows=rows)
        self._guards[key] = entry
        self.data["guards"].append(entry)
        return entry["snapshot"]

    def warn(self, kind, path, message, **details):
        self.data["warnings"].append(record_issue(kind, path, message, **details))

    def conflict(self, kind, path, message, **details):
        self.data["conflicts"].append(record_issue(kind, path, message, **details))

    def preserve(self, name, current):
        if name not in self._preserve:
            return False
        self._preserved.add(name)
        self.warn("preserve_and_rebuild", name, "保全该版本后按本计划重建，执行前核验当前指纹", actual=current)
        return True

    def add(self, action, name, reason, before, after, **details):
        key = path_key(name)
        if key in self._operations:
            raise AtlasError(f"多个操作的目标路径相同 {name}")
        operation = {"action": action, "path": name, "reason": reason, "before": before, "after": after, **details}
        self._operations[key] = operation
        self.data["operations"].append(operation)

    def projected_file(self, name):
        operation = self._operations.get(path_key(name))
        if operation:
            return operation["after"]["kind"] == "file"
        path = self.library.root.joinpath(*relative(name).parts)
        if self.data["kind"] == "restore":
            for move in self._operations.values():
                if move.get("resource_transfer") == "restore":
                    destination = self.library.path(move["destination"])
                    if within(path, destination):
                        entry = move["tree"].get(path.relative_to(destination).as_posix(), MISSING)
                        return entry["kind"] == "file"
        return self.guard(path, "入口关联文档的文件类型", "kind")[""]["kind"] == "file"

    def write(self, name, contents, reason, *, generated=None, expected=None, protected=False):
        before = state_of(self.library.path(name))
        after = file_state(contents.encode("utf-8"))
        semantics = None
        if before != MISSING and before["kind"] != "file":
            self.conflict("path_occupied", name, "目标位置已有目录或非普通文件")
            return
        if generated:
            known = self.state["generated"].get(name, {})
            expected = expected if expected is not None else known.get("fingerprint")
            protected = True
            if is_managed_base(name, generated):
                semantics = base_semantics(contents)
                if before["kind"] == "file":
                    existing = read_base(self.library.path(name), before)
                    if before == expected or (expected == known.get("fingerprint") and unchanged_base(existing, known)):
                        expected = before
                        if semantics is not None and base_semantics(existing) == semantics:
                            after = before
        if before != MISSING and protected and before != expected:
            if expected is not None or before != after:
                if not (generated and self.preserve(name, before)):
                    self.conflict("generated_conflict", name, "目标含有手动修改或尚未登记的内容",
                                  expected=expected, actual=before)
                    return
        if before != after:
            if name in self._preserved:
                reason = f"保全现有版本后重建。{reason}"
            self.add("write", name, reason, before, after, content=contents)
        else:
            self.guard(self.library.path(name), "保持的已有文件", rows={"": before})
        if generated:
            self.state["generated"][name] = {"role": generated, "fingerprint": after}
            if semantics is not None:
                self.state["generated"][name]["base_semantics"] = semantics

    def copy(self, name, source, fingerprint, reason):
        before = state_of(self.library.path(name))
        if before == fingerprint:
            self.guard(self.library.path(name), "保持的相同内容", rows={"": before})
        elif before != MISSING:
            self.conflict("copy_collision", name, "目标已有不同内容，请为新输入选择独立路径",
                          expected=fingerprint, actual=before)
        else:
            self.add("copy", name, reason, before, fingerprint, source=str(source))

    def mkdir(self, name, reason):
        before = state_of(self.library.path(name))
        if before == MISSING:
            self.add("mkdir", name, reason, before, DIRECTORY)
        elif before != DIRECTORY:
            self.conflict("path_occupied", name, "需要目录的位置存在文件")

    def archive(self, name, previous, reason="将已失效的生成文件保存在本次恢复目录"):
        before = state_of(self.library.path(name))
        expected = previous.get("fingerprint") if previous else None
        if before == MISSING:
            self.guard(self.library.path(name), "已不存在的派生文件", rows={"": before})
        elif before["kind"] == "file" and (generated_matches(self.library, name, before, previous or {})
                                          or self.preserve(name, before)):
            self.add("archive", name, reason, before, MISSING)
        else:
            self.conflict("generated_conflict", name, "已失效的派生文件有手动修改或尚未登记",
                          expected=expected, actual=before)
            return
        self.state["generated"].pop(name, None)

    def finish(self):
        for name in sorted(self._preserve - self._preserved):
            self.conflict("unused_preserve_path", name, "该目录或文件没有本次可选择保全并替换的生成内容")
        self.write(STATE, json_text(self.state), "登记资料处理状态和产物指纹")
        operations = self.data["operations"]
        for index, operation in enumerate(operations):
            if operation["action"] == "move-directory":
                source = self.library.path(operation["path"])
                dependent = [item for item in operations[index + 1:] if item["action"] == "copy"
                             and within(absolute(item["source"]), source)]
                targets = {item["path"] for item in dependent}
                tail = [item for item in operations[index + 1:] if item["path"] not in targets]
                self.data["operations"] = [*operations[:index], *dependent, operation, *tail]
                break
        self.data["plan_id"] = digest(self.data)
        return self.data


def write_plan(plan, output, html=None):
    root = absolute(plan["library"])
    output = checked(absolute(output))
    page = checked(absolute(html)) if html else None
    for destination in (output, page):
        if destination and within(destination, root):
            raise AtlasError("计划和预览必须存放在资料库外", path=str(destination))
        if destination and any(destination == absolute(guard["path"]) or
                               (guard["mode"] == "tree" and within(destination, absolute(guard["path"])))
                               for guard in plan["guards"]):
            raise AtlasError("计划输出路径与本次输入相交", path=str(destination))
    if page == output:
        raise AtlasError("JSON 计划与 HTML 预览需要不同的输出路径")
    preview = None
    if page:
        from atlas_render import render_setup
        preview = render_setup(plan).encode("utf-8")
    atomic_write(output, json_text(plan).encode("utf-8"))
    if page:
        atomic_write(page, preview)
    summaries = [{key: value for key, value in operation.items() if key in {"action", "path", "reason", "destination"}}
                 for operation in plan["operations"]]
    return {"status": "conflict" if plan["conflicts"] else "planned", "plan_id": plan["plan_id"],
            "kind": plan["kind"], "library": plan["library"], "plan": str(output), "html": str(page) if page else None,
            "summary": plan["summary"], "operations": summaries, "warnings": plan["warnings"], "conflicts": plan["conflicts"]}


def check_unique(records):
    ids = defaultdict(list)
    sources = defaultdict(list)
    for name, record in records.items():
        metadata = record["metadata"]
        ids[metadata["id"]].append(name)
        sources[primary_identity(metadata["source"])].append(name)
    findings = [record_issue("duplicate_id", sorted(paths)[0], "多个目录声明同一个资源 ID", id=identifier, paths=sorted(paths))
                for identifier, paths in ids.items() if len(paths) > 1]
    findings += [record_issue("duplicate_source", sorted(paths)[0], "多个档案声明相同的主要来源", paths=sorted(paths))
                 for paths in sources.values() if len(paths) > 1 and not any(set(paths) == set(x["paths"]) for x in findings)]
    return findings


def infer_summary(brief):
    matched = re.search(r"^## 简报\r?\n\r?\n([^\r\n]+)", brief.generated or "", flags=re.M)
    if matched:
        return unescape(re.sub(r"\\([\\`*_{}\[\]()#+!|~$-])", r"\1", matched[1]))
    for key in ("summary", "description"):
        value = brief.metadata.get(key)
        if isinstance(value, str) and value.strip():
            return " ".join(value.split())
    return ""


def view_entries(records):
    entries = []
    for name, record in records.items():
        metadata = record["metadata"]
        if metadata["domain"] != name.split("/")[0]:
            continue
        entries.append({"path": name, "metadata": metadata, "summary": infer_summary(record["brief"])})
    return entries


def refresh_views(plan, records, *, distribute=True):
    entries = view_entries(records)
    files = nav_files(plan.library.config, entries, include_stop=distribute or plan.projected_file("stop-atlas.py"))
    for name, text in files.items():
        plan.write(name, text, "从简报属性及摘要生成库内导航或集合", generated="navigation")
    for name, previous in sorted(plan.library.state["generated"].items()):
        if previous.get("role") == "navigation" and name not in files:
            plan.archive(name, previous)

    if distribute:
        for source_name, name in PORTAL_ASSETS.items():
            source = SKILL / "assets" / "portal" / source_name
            fingerprint = plan.guard(source, "资料库入口的共享模板")[""]
            plan.write(name, read_utf8(source, fingerprint), "分发资料库入口及共享界面资源", generated="portal")
        plan.write("start-atlas.py", render_launcher(SKILL), "生成当前资料库的网页服务启动器", generated="portal")
        plan.write("stop-atlas.py", render_launcher(SKILL, stop=True), "生成当前资料库的网页服务停止入口", generated="portal")
    catalog = build_catalog(plan.library.config, entries, plan.state["resources"], plan.projected_file)
    previous_catalog = None
    path = plan.library.path(CATALOG_PATH)
    expected = plan.state["generated"].get(CATALOG_PATH, {}).get("fingerprint")
    if expected and path_kind(path) == "file":
        try:
            previous_catalog = read_json(path, expected)
        except AtlasError:
            pass  # Plan.write 会根据指纹处理不可解析或手改的目录。
    plan.write(CATALOG_PATH, catalog_text(catalog, previous_catalog), "生成入口资源目录及文档路径", generated="portal")


def ensure_component(parent, value):
    checked(parent)
    for entry in safe_direntries(parent):
        if path_key(entry.name) == path_key(value) and entry.name != value:
            raise AtlasError(f"名称与已有路径的大小写或 Unicode 形式冲突 {value}", existing=str(entry))


def register_catalog(plan, problems, snapshot):
    plan.guard(plan.library.root, "现有资源目录及其简报", "catalog", rows=snapshot)
    for problem in problems:
        plan.data["warnings"].append(problem)


def init_plan(root, config_input=None, preserve=()):
    library = Library(root, unconfigured=True)
    prior_config = library.config if library.config_before != MISSING else None
    previous_dirs = list(library.collection_dirs)
    if config_input:
        config_input = checked(absolute(config_input))
        requested = read_utf8(config_input)
        library.config = validate_config(overlay_config(library.config, load_yaml(requested, str(config_input))))
        library.limit = library.config["research"]["max_scan_files"]
        library.collection_dirs = list(dict.fromkeys([*previous_dirs, library.config["collections_dir"]]))
    ensure_component(root, library.config["collections_dir"])
    collection_name = path_key(library.config["collections_dir"])
    if collection_name not in {path_key(name) for name in previous_dirs}:
        if path_kind(library.path(library.config["collections_dir"])) != "missing":
            raise AtlasError("新集合位置与现有目录或文件冲突，请选用不同名称")
    records, problems, snapshot = library.catalog()
    plan = Plan("init", library, "设置资料库配置与导航，并在本机登记根目录，可按配置初始化本地 Git。", preserve)
    if prior_config is None and os.name == "nt" and os.environ.get("RESOURCE_ATLAS_SKIP_SHORTCUTS") != "1":
        plan.data["create_portal_shortcuts"] = True
        plan.data["summary"] += "建库后在 .atlas/local 生成本机网页启停快捷方式。"
    top_level = safe_direntries(root)
    directories = [entry.name for entry in top_level if path_kind(entry) == "directory"]
    plan.data["current"] = {"根目录": "存在" if path_kind(root) == "directory" else "尚未创建",
                            "现有顶层目录": directories[:40], "顶层目录数": len(directories),
                            "可读取的资源简报": len(records), "配置状态": "已存在" if prior_config else "待创建"}
    if prior_config:
        plan.data["current"]["现有配置"] = prior_config
    if config_input:
        plan.guard(config_input, "用户提供的配置草稿", rows={"": file_state(requested.encode("utf-8"))})
    register_catalog(plan, problems, snapshot)
    plan.data["conflicts"].extend(check_unique(records))
    if library.config != prior_config:
        plan.write(CONFIG, dump_yaml(library.config), "写入本库实际配置")
    if library.config["git"]["enabled"]:
        git_path = library.path(".git")
        if shutil.which("git") and path_kind(git_path) == "missing":
            plan.add("git-init", ".git", "初始化本资料库的本地 Git 仓库", MISSING, DIRECTORY)
        elif not shutil.which("git"):
            plan.warn("git_unavailable", ".git", "当前环境缺少 Git，计划不会初始化本地仓库")
        elif not repo_here(root):
            plan.conflict("git_layout", ".git", "已有 Git 路径无法确认为本库工作树")
        else:
            plan.guard(git_path, "本库已有 Git 工作树")
    ignore_path = library.path(".atlas/.gitignore")
    if path_kind(ignore_path) != "file":
        plan.write(".atlas/.gitignore", GITIGNORE, "忽略本机执行记录和恢复副本")
    refresh_views(plan, records)
    return plan.finish()


def load_draft(plan, location):
    path = checked(absolute(location))
    fingerprint = state_of(path)
    draft = read_json(path, fingerprint)
    plan.guard(path, "研究和收录草稿", rows={"": fingerprint})
    if not isinstance(draft, dict) or draft.get("mode") not in {"light", "full"}:
        raise AtlasError("草稿 mode 应为 light 或 full")
    for key in ("originals", "assets"):
        object_array(draft.get(key, []), f"草稿 {key}")
    return draft


def supplied_path(value, label):
    path = Path(require_text(value, label))
    if not path.is_absolute():
        raise AtlasError(f"{label} 需要是绝对路径 {value}")
    return checked(absolute(path))


def source_tree(plan, path, *, role):
    snapshot = plan.guard(path, role, "tree")
    if not snapshot or snapshot.get("") == MISSING:
        raise AtlasError(f"原始内容路径不存在 {path}")
    reject_video(str(path))
    for name, info in snapshot.items():
        if name and info["kind"] == "file":
            reject_video(name)
    return snapshot


def content_profile(rows):
    return digest({key: value for key, value in rows.items() if value["kind"] == "file"})


def substitute_tree(plan, base, source, rows, reason):
    for name, fingerprint in rows.items():
        target = f"{base}/{name}" if name else base
        path = source.joinpath(*relative(name).parts) if name else source
        if fingerprint == DIRECTORY:
            plan.mkdir(target, reason)
        else:
            plan.copy(target, path, fingerprint, reason)


def combine_tree(before, prefix, rows):
    parent = relative(prefix)
    output = dict(before)
    for depth in range(len(parent.parts)):
        output["/".join(parent.parts[:depth])] = DIRECTORY
    for name, fingerprint in rows.items():
        output[f"{prefix}/{name}" if name else prefix] = fingerprint
    return output


def legacy_properties(plan, path):
    if path_kind(path) != "file":
        return None
    try:
        fingerprint = plan.guard(path, "用于识别原始资料属性的文件")[""]
        text = read_utf8(path, fingerprint)
        if text.startswith(("---\n", "---\r\n", "\ufeff---\n", "\ufeff---\r\n")):
            return parse_brief(text, str(path), validate=False)
    except (AtlasError, OSError) as exc:
        plan.warn("legacy_properties_unreadable", str(path), "原件会完整保留，原始属性无法导入", detail=str(exc))
    return None


def originals_for(plan, folder, draft, adopt=None, adopt_rows=None):
    library = plan.library
    resource = library.path(folder)
    existing = plan.guard(resource / "original", "档案已有原始内容", "tree")
    projected = {key: value for key, value in existing.items() if value != MISSING}
    ledger_path = resource / INTAKE
    ledger = {"schema_version": 1, "entries": []}
    if path_kind(ledger_path) != "missing" and not adopt:
        ledger = read_json(ledger_path, existing.get("intake.json"))
        schema_one(ledger, "原始内容记录")
        object_array(ledger.get("entries"), "原始内容记录 entries")
    rows = list(ledger["entries"])
    original_profiles = [row["fingerprint"] for row in rows if row.get("file_count", 1) and isinstance(row.get("fingerprint"), str)]

    if adopt:
        prefix = f"adopted-{uuid.uuid4().hex[:12]}/{component(adopt.name)}"
        saved = f"original/{prefix}"
        if within(adopt, library.root) and resource != adopt:
            source_name = adopt.relative_to(library.root).as_posix()
            plan.add("move-directory", source_name, "将旧档案目录完整移入新档案的原始内容目录",
                     DIRECTORY, MISSING, destination=f"{folder}/{saved}", tree=adopt_rows, limit=library.limit)
        else:
            substitute_tree(plan, f"{folder}/{saved}", adopt, adopt_rows, "完整保全接管前的目录结构和文件")
        profile = content_profile(adopt_rows)
        file_count = sum(entry["kind"] == "file" for entry in adopt_rows.values())
        if file_count:
            original_profiles.append(profile)
        rows.append({"kind": "adopted", "source_path": str(adopt), "saved_path": saved,
                     "fingerprint": profile, "tree_fingerprint": digest(adopt_rows), "file_count": file_count})
        projected = combine_tree(projected, prefix, adopt_rows)

    for number, entry in enumerate(draft.get("originals", []), start=1):
        source = supplied_path(entry.get("path"), "originals.path")
        if within(resource, source) or within(source, library.root / ".atlas"):
            raise AtlasError("原始输入与目标档案或执行备份重叠", path=str(source))
        if adopt and within(source, adopt):
            plan.warn("original_already_adopted", str(source), "该原始内容已包含在完整接管范围")
            continue
        source_rows = source_tree(plan, source, role="待逐字节保存的原始内容")
        profile = content_profile(source_rows)
        if any(row.get("source_path") == str(source) and row.get("fingerprint") == profile for row in rows):
            continue
        name = component(source.name)
        prefix = f"files/{name}"
        if any(path_key(key) == path_key(prefix) for key in projected):
            prefix = f"files-{profile[:12]}-{number}/{name}"
        note = entry.get("note", "")
        if not isinstance(note, str):
            raise AtlasError("originals.note 应为文本")
        saved = f"original/{prefix}"
        substitute_tree(plan, f"{folder}/{saved}", source, source_rows, "保存用户提供的原始内容")
        projected = combine_tree(projected, prefix, source_rows)
        file_count = sum(row["kind"] == "file" for row in source_rows.values())
        rows.append({"kind": source_rows[""]["kind"], "source_path": str(source), "saved_path": saved,
                     "note": note, "fingerprint": profile, "tree_fingerprint": digest(source_rows), "file_count": file_count})
        if file_count:
            original_profiles.append(profile)

    if rows:
        content = json_text({**ledger, "entries": rows})
        plan.write(f"{folder}/{INTAKE}", content, "登记原始内容位置、来源路径及指纹")
        projected[""] = DIRECTORY
        projected["intake.json"] = file_state(content.encode("utf-8"))
    return bool(rows), digest(projected), sorted(set(original_profiles))


def load_current_assets(plan, folder):
    path = plan.library.path(f"{folder}/assets")
    rows = plan.guard(path, "档案已有本地素材", "tree")
    return {key: value for key, value in rows.items() if value != MISSING}


def assets_for(plan, folder, draft, previous_research):
    initial = load_current_assets(plan, folder)
    projected = dict(initial)
    existing = previous_research.get("assets", []) if previous_research else []
    assets = {asset["path"]: asset for asset in existing}
    names = {path_key(name): name for name in initial}
    for entry in draft.get("assets", []):
        source = supplied_path(entry.get("path"), "assets.path")
        if within(source, plan.library.root / ".atlas"):
            raise AtlasError("资产来源不能引用资料库内部执行文件", path=str(source))
        source_state = plan.guard(source, "用户或作者提供的实物图片")[""]
        name = component(entry.get("name"))
        asset_path = f"assets/{name}"
        asset = {"path": asset_path, "model": entry.get("model") or "unknown", "origin": entry.get("origin"),
                 "source": entry.get("source")}
        validate_asset(asset)
        suffix = source.suffix.lower().replace(".jpeg", ".jpg")
        destination_suffix = Path(name).suffix.lower().replace(".jpeg", ".jpg")
        if source_state["kind"] != "file" or suffix != destination_suffix or not image_valid(source):
            raise AtlasError("图片的类型与文件实际签名或目标后缀不符", path=str(source))
        previous_name = names.get(path_key(name))
        if previous_name and previous_name != name:
            raise AtlasError("图片名与现有名称的大小写或 Unicode 形式冲突", path=asset_path)
        if asset_path in assets and name in projected and projected[name] != source_state:
            plan.conflict("copy_collision", f"{folder}/{asset_path}", "现有图片已使用此名称，请为新图片选择其他文件名")
            continue
        if asset_path in assets and name not in initial:
            raise AtlasError("同一草稿不能为图片指定多个来源", path=asset_path)
        plan.copy(f"{folder}/{asset_path}", source, source_state, "保存可离线使用的图片和模型来源记录")
        assets[asset_path] = {**asset, "size_bytes": source_state["bytes"], "sha256": source_state["sha256"]}
        names[path_key(name)] = name
        projected.update({"": DIRECTORY, name: source_state})
    for name, asset in assets.items():
        saved = projected.get(name.split("/", 1)[1])
        if not saved or saved["kind"] != "file":
            raise AtlasError("已登记的图片缺失，需要补齐后生成", path=f"{folder}/{name}")
        if asset.get("sha256") and asset["sha256"] != saved["sha256"]:
            raise AtlasError("已登记的图片有手动改动，请核对来源和文件名", path=f"{folder}/{name}")
    manifest_name = f"{folder}/{ASSET_MANIFEST}"
    if draft["mode"] == "light" and assets:
        manifest = json_text({"schema_version": 1, "assets": list(assets.values())})
        plan.write(manifest_name, manifest, "登记轻量档案图片的来源与模型")
        projected.update({"": DIRECTORY, "manifest.json": file_state(manifest.encode("utf-8"))})
    elif draft["mode"] == "full" and "manifest.json" in initial and previous_research is not None:
        # 升级后图片事实进入研究记录，保全此前的清单。
        plan.add("archive", manifest_name, "图片事实已进入研究记录，保全旧清单", initial["manifest.json"], MISSING)
        projected.pop("manifest.json", None)
    return list(assets.values()), digest(projected)


def artifact_record(plan, folder, metadata, text, mode, research, original_digest, asset_digest, profiles):
    brief = parse_brief(text)
    base = plan.library.path(folder)
    extras = plan.guard(base, "档案内额外资料的内容指纹", "resource-extras")
    return {"path": folder, "mode": mode, "status": research["status"], "gaps": research.get("gaps", []),
            "updated": date.today().isoformat(),
            **metadata_fingerprints(metadata), "user_text": fingerprint_field(brief.user_text),
            "generated_brief": fingerprint_field(brief.generated), "original": original_digest,
            "assets": asset_digest, "extras": digest(extras), "original_profiles": profiles, "processor": plan.library.version,
            "research": file_state(json_text(research).encode("utf-8")) if mode == "full" else None}


def previous_report(plan, folder, filename, previous_folder):
    generated = plan.state["generated"]
    name = f"{folder}/{filename}"
    previous = generated.get(name)
    if previous_folder and folder != previous_folder:
        old_name = f"{previous_folder}/{filename}"
        old = generated.get(old_name)
        if old:
            if plan.library.path(old_name) == plan.library.path(name):
                generated.pop(old_name)
            else:
                plan.archive(old_name, old)
            previous = previous or old
    return previous


def save_report(plan, folder, metadata, research, *, previous_folder=None, adopted_report=None):
    from atlas_markdown import render_report

    previous = previous_report(plan, folder, REPORT, previous_folder)
    expected = previous.get("fingerprint") if previous else adopted_report
    plan.write(f"{folder}/{REPORT}", render_report(metadata, research), "按简报属性和研究事实生成 Markdown 报告",
               generated="report", expected=expected)


def migrate_legacy_report(plan, folder, previous_folder):
    previous = previous_report(plan, folder, LEGACY_REPORT, previous_folder)
    plan.archive(f"{folder}/{LEGACY_REPORT}", previous, "将旧 HTML 报告保全在本次恢复目录")


def copy_meta(metadata):
    if not isinstance(metadata, dict):
        raise AtlasError("草稿 metadata 应为对象")
    return dict(metadata)


def collect_plan(root, location, adopt_location=None):
    library = Library(root)
    records, problems, snapshot = library.catalog()
    plan = Plan("collect", library, "收录一个资源，保存简报、来源和选定研究产物。")
    register_catalog(plan, problems, snapshot)
    draft = load_draft(plan, location)
    slug = component(draft.get("slug"))
    if any(marker in slug for marker in "★☆⭐🌟") or re.search(r"(?:^|[-_ ])\d+(?:[.,]\d+)?[km]?[-_ ]*(?:stars|星)$", slug, re.I):
        raise AtlasError("资源目录名应保持稳定，请把星标及 GitHub stars 保留在属性中")
    supplied = copy_meta(draft.get("metadata"))
    domain = component(supplied.get("domain"))
    if path_key(domain) in RESERVED_ROOT | {path_key(library.config["collections_dir"])}:
        raise AtlasError("领域路径与资料库保留名称冲突", domain=domain)
    ensure_component(root, domain)
    ensure_component(library.path(domain), slug)
    folder = f"{domain}/{slug}"
    target = library.path(folder)
    adopt = checked(absolute(adopt_location)) if adopt_location else None
    adopt_rows = None
    prior_brief = None
    if adopt:
        if state_of(adopt) != DIRECTORY or within(root, adopt):
            raise AtlasError("接管源应为独立的现有档案目录", path=str(adopt))
        if adopt != target and (within(adopt, target) or within(target, adopt)):
            raise AtlasError("迁移前后的档案路径不能互相嵌套")
        if within(adopt, root):
            prior_name = adopt.relative_to(root).as_posix()
            if path_key(prior_name.split("/")[0]) in RESERVED_ROOT | {path_key(library.config["collections_dir"])}:
                raise AtlasError("接管源与资料库内部目录重叠", path=str(adopt))
            if any(row.get("path") and within(adopt, library.path(row["path"])) for row in library.state["resources"].values()):
                raise AtlasError("接管源已有处理记录，请沿用现有档案的 update 入口", path=str(adopt))
            if any(within(library.path(name), adopt) for name in records if name != prior_name):
                raise AtlasError("接管源包含多个已经拥有简报的档案，请分别规划", path=str(adopt))
            # 不能搬走包含已管理产物的领域或旧集合。
            if any(within(library.path(name), adopt) for name in library.state["generated"]):
                raise AtlasError("接管源包含当前资料库生成的文件，请缩小到单个未接管资源", path=str(adopt))
            records.pop(prior_name, None)
        elif any(path_kind(parent / ".atlas") == "directory" and path_kind(parent / CONFIG) == "file"
                 for parent in adopt.parents):
            raise AtlasError("跨资料库请通过更新或选择未接管的原始输入来处理", path=str(adopt))
        if path_kind(adopt / ".atlas") == "directory" and path_kind(adopt / CONFIG) == "file":
            raise AtlasError("接管源自身是另一个资料库，请先选择单个资源档案", path=str(adopt))
        adopt_rows = source_tree(plan, adopt, role="首次接管的完整原目录")
        prior_brief = legacy_properties(plan, adopt / "brief.md")
    legacy = prior_brief.metadata if prior_brief else {}
    if not adopt and len(draft.get("originals", [])) == 1 and any(kind in {"文章", "文档"} for kind in supplied.get("types", [])):
        source = supplied_path(draft["originals"][0].get("path"), "originals.path")
        if source.suffix.lower() == ".md":
            article = legacy_properties(plan, source)
            if article:
                legacy = {key: value for key, value in article.metadata.items()
                          if key not in {"schema_version", "id", "domain", "types"}}
    metadata = {"schema_version": 1, "id": "ra-" + uuid.uuid4().hex, "created": date.today().isoformat(),
                "fav": False, "tags": [], **supplied, **legacy}
    if prior_brief:
        original_domain = legacy.get("domain")
        if original_domain and original_domain != domain:
            plan.warn("adopt_domain_change", folder, "迁入所选领域时简报的 domain 将改为目标领域",
                      previous=original_domain, proposed=domain)
        metadata["domain"] = domain
        metadata["schema_version"] = 1
    validate_metadata(metadata)
    reject_video(metadata["source"])

    candidates = []
    identity = primary_identity(metadata["source"])
    for name, record in records.items():
        existing = record["metadata"]
        reasons = []
        if existing["id"] == metadata["id"]:
            reasons.append("resource_id")
        if primary_identity(existing["source"]) == identity:
            reasons.append("primary_source")
        if reasons:
            candidates.append({"path": name, "id": existing["id"], "reasons": reasons})
        elif path_key(existing["title"]) == path_key(metadata["title"]):
            plan.warn("same_title", name, "存在同名资源，请核对来源和资源身份")
    if metadata["id"] in library.state["resources"] and not candidates:
        candidates.append({"path": library.state["resources"][metadata["id"]].get("path"),
                           "id": metadata["id"], "reasons": ["previous_resource_id"]})
    if candidates:
        return {"status": "reuse_candidate", "library": str(root), "candidates": candidates}
    from atlas_trash import recovery_candidates
    trashed = recovery_candidates(root, metadata)
    if trashed:
        return {"status": "restore_candidate", "library": str(root), "candidates": trashed}
    if target != adopt and state_of(target) != MISSING:
        raise AtlasError("目标档案目录已存在，请检查重名或显式规划接管", path=folder)
    if target != adopt:
        plan.guard(target, "新的单一档案位置", rows={"": MISSING})

    has_original, originals, profiles = originals_for(plan, folder, draft, adopt, adopt_rows)
    if profiles:
        for identifier, record in library.state["resources"].items():
            overlap = sorted(set(profiles) & set(record.get("original_profiles", [])))
            if overlap:
                candidates.append({"path": record.get("path"), "id": identifier, "reasons": ["input_fingerprint"]})
    if candidates:
        return {"status": "reuse_candidate", "library": str(root), "candidates": candidates}
    if profiles:
        trashed = recovery_candidates(root, metadata, profiles)
        if trashed:
            return {"status": "restore_candidate", "library": str(root), "candidates": trashed}
    assets, asset_digest = assets_for(plan, folder, draft, None)
    mode = draft["mode"]
    research = prepare_research(draft.get("research"), assets, metadata)
    generated = brief_generated(metadata, research, mode, has_original=has_original, has_assets=bool(assets))
    text = new_brief(metadata, generated, prior_brief)
    plan.write(f"{folder}/brief.md", text, "写入独立资源的简报和用户属性")
    if mode == "full":
        plan.write(f"{folder}/research.json", json_text(research), "保存研究事实、核对日期及来源")
        adopted_report = adopt_rows.get(REPORT) if adopt == target else None
        save_report(plan, folder, metadata, research, adopted_report=adopted_report)
    if adopt == target:
        retired = (LEGACY_REPORT,) if mode == "full" else (LEGACY_REPORT, REPORT, "research.json")
        for name in retired:
            fingerprint = adopt_rows.get(name, MISSING)
            if fingerprint["kind"] == "file":
                plan.archive(f"{folder}/{name}", {"fingerprint": fingerprint}, "保存在完整接管快照及执行恢复目录")
    records[folder] = {"path": folder, "metadata": metadata, "brief": parse_brief(text)}
    plan.state["resources"][metadata["id"]] = artifact_record(plan, folder, metadata, text, mode, research,
                                                              originals, asset_digest, profiles)
    plan.data["conflicts"].extend(check_unique(records))
    refresh_views(plan, records)
    return plan.finish()


def resource_name(value):
    path = relative(require_text(value, "resource").replace("\\", "/"))
    if len(path.parts) != 2 or path_key(path.parts[0]) in RESERVED_ROOT:
        raise AtlasError("资源目录应为库内的 领域/目录名")
    return path.as_posix()


def guarded_json(plan, name, reason):
    path = plan.library.path(name)
    state = plan.guard(path, reason)[""]
    return (read_json(path, state), state) if state != MISSING else (None, state)


def load_previous_research(plan, folder):
    research, fingerprint = guarded_json(plan, f"{folder}/research.json", "档案当前研究记录")
    if research is not None:
        return validate_research(research), fingerprint
    manifest, _ = guarded_json(plan, f"{folder}/{ASSET_MANIFEST}", "档案图片来源清单")
    if manifest is not None:
        schema_one(manifest, "本地图片清单")
        for entry in object_array(manifest.get("assets"), "本地图片清单 assets"):
            validate_asset(entry)
    return manifest, fingerprint


def check_brief_generated(plan, folder, brief, previous):
    name = f"{folder}/brief.md"
    actual = fingerprint_field(brief.generated)
    expected = previous.get("generated_brief") if previous else None
    if actual is None or expected is None:
        plan.conflict("untracked_generated", name, "简报生成区缺少边界或处理记录，请先核对现有档案")
        return False
    if actual != expected:
        if plan.preserve(name, state_of(plan.library.path(name))):
            return True
        plan.conflict("generated_conflict", name, "简报生成区有手动改动，请先处理冲突",
                      actual=actual, expected=expected)
        return False
    return True


def update_plan(root, resource, location, preserve=()):
    library = Library(root)
    folder = resource_name(resource)
    records, problems, snapshot = library.catalog()
    name = next((name for name in records if library.path(name) == library.path(folder)), None)
    if name is None:
        raise AtlasError("找不到有有效简报的档案，请 inspect 后核对路径或规划接管", resource=folder)
    folder = name
    brief = records[folder]["brief"]
    metadata = brief.metadata
    if metadata["domain"] != folder.split("/")[0]:
        raise AtlasError("简报中的领域须与实际档案目录一致", resource=folder, domain=metadata["domain"])
    plan = Plan("update", library, "更新现有资源的研究和受管理内容，保留简报属性与用户正文。", preserve)
    register_catalog(plan, problems, snapshot)
    plan.data["conflicts"].extend(check_unique(records))
    draft = load_draft(plan, location)
    previous = library.state["resources"].get(metadata["id"])
    if not check_brief_generated(plan, folder, brief, previous):
        return plan.finish()
    reject_video(metadata["source"])
    mode = draft["mode"]
    old_research, _ = load_previous_research(plan, folder)
    if mode == "light" and (previous.get("mode") == "full" or (old_research and "summary" in old_research)):
        raise AtlasError("现有完整研究需要使用 full 草稿更新", resource=folder)
    has_original, originals, profiles = originals_for(plan, folder, draft)
    assets, asset_digest = assets_for(plan, folder, draft, old_research)
    research = prepare_research(draft.get("research"), assets, metadata)
    generated = brief_generated(metadata, research, mode, has_original=has_original, has_assets=bool(assets))
    text = brief.replace_generated(generated)
    plan.write(f"{folder}/brief.md", text, "只更新简报生成区，保留原始 frontmatter 和用户正文")
    if mode == "full":
        plan.write(f"{folder}/research.json", json_text(research), "以本次已审核草稿更新研究记录")
        save_report(plan, folder, metadata, research, previous_folder=previous.get("path"))
        migrate_legacy_report(plan, folder, previous.get("path"))
    records[folder] = {"path": folder, "metadata": metadata, "brief": parse_brief(text)}
    plan.state["resources"][metadata["id"]] = artifact_record(plan, folder, metadata, text, mode, research,
                                                              originals, asset_digest, profiles)
    refresh_views(plan, records)
    return plan.finish()


def inspect_assets(base, assets):
    issues = []
    for asset in assets:
        name = validate_asset(asset)
        try:
            path = child(base, name)
            fingerprint = state_of(path)
            if fingerprint.get("kind") != "file" or not image_valid(path):
                issues.append(record_issue("bad_asset", name, "本地图片缺失、格式不符或不可读"))
            elif (asset.get("sha256") and asset["sha256"] != fingerprint["sha256"] or
                  asset.get("size_bytes") is not None and asset["size_bytes"] != fingerprint["bytes"]):
                issues.append(record_issue("asset_changed", name, "图片内容与来源清单中的测量或指纹不同"))
        except (AtlasError, OSError) as exc:
            issues.append(record_issue("bad_asset", name, str(exc)))
    return issues


def current_research_status(metadata, research):
    return "partial" if research.get("gaps") or (is_prompt(metadata, research) and not research.get("assets")) else research["status"]


def reindex_plan(root, preserve=(), *, catalog_only=False):
    library = Library(root)
    records, problems, snapshot = library.catalog()
    summary = ("依据简报刷新资料库入口、导航及集合。" if catalog_only else
               "以现有简报和研究记录重建资料库入口、导航、集合及已有完整报告。")
    plan = Plan("reindex", library, summary, preserve)
    register_catalog(plan, problems, snapshot)
    plan.data["conflicts"].extend(check_unique(records))
    for folder, record in records.items():
        meta = record["metadata"]
        brief = record["brief"]
        if meta["domain"] != folder.split("/")[0]:
            continue
        identifier = meta["id"]
        previous = library.state["resources"].get(identifier)
        if not previous:
            if not catalog_only:
                plan.warn("unprocessed_resource", folder, "已收录为可定位入口，研究处理仍需检查")
            continue
        inputs = metadata_fingerprints(meta)
        user_text = fingerprint_field(brief.user_text)
        if catalog_only:
            if previous.get("path") == folder:
                revised = {**previous, "user_text": user_text}
                if inputs["metadata_except_fav"] == previous.get("metadata_except_fav"):
                    revised["metadata"] = inputs["metadata"]
                plan.state["resources"][identifier] = revised
            continue
        revised = {**previous, **inputs, "path": folder, "user_text": user_text}
        if previous["mode"] != "full":
            plan.state["resources"][identifier] = revised
            continue
        try:
            research, fingerprint = guarded_json(plan, f"{folder}/research.json", "既有完整研究数据")
            if research is None:
                plan.warn("missing_research", folder, "现有研究记录缺失，保留报告并等待处理")
                continue
            validate_research(research)
            plan.guard(library.path(f"{folder}/assets"), "现有研究报告的离线访问素材", "tree")
            issues = inspect_assets(library.path(folder), research.get("assets", []))
            if issues:
                for problem in issues:
                    plan.warn(problem["kind"], f"{folder}/{problem['path']}", problem["message"])
                continue
            if not check_brief_generated(plan, folder, brief, previous):
                continue
            has_original = plan.guard(library.path(f"{folder}/{INTAKE}"), "档案的原始内容位置记录")[""] != MISSING
            prepared = prepare_research(research, research.get("assets", []), meta)
            if prepared["status"] != research["status"] or prepared.get("gaps") != research.get("gaps"):
                plan.warn("research_status_mismatch", folder, "研究完成状态和现有证据不一致，请规划更新事实记录")
                continue
            new_block = brief_generated(meta, prepared, "full", has_original=has_original, has_assets=bool(prepared["assets"]))
            text = brief.replace_generated(new_block)
        except (AtlasError, OSError) as exc:
            plan.warn("invalid_research", folder, str(exc))
            continue
        plan.write(f"{folder}/brief.md", text, "从研究记录刷新简报生成区")
        save_report(plan, folder, meta, prepared, previous_folder=previous.get("path"))
        migrate_legacy_report(plan, folder, previous.get("path"))
        record["brief"] = parse_brief(text)
        revised.update({"status": prepared["status"], "gaps": prepared.get("gaps", []), "research": fingerprint,
                        "generated_brief": fingerprint_field(record["brief"].generated), "processor": library.version})
        plan.state["resources"][identifier] = revised
    refresh_views(plan, records)
    return plan.finish()


def discover_unmanaged(library, records, problems):
    seen = set(records) | {row["path"] for row in problems}
    known_generated = set(library.state["generated"])
    skip_top = RESERVED_ROOT | {path_key(name) for name in library.collection_dirs}
    rows = []
    for path in safe_direntries(library.root):
        if path_key(path.name) in skip_top:
            continue
        kind = path_kind(path)
        if kind == "directory":
            direct = safe_direntries(path)
            if not direct:
                continue
            if any(entry.name == "brief.md" for entry in direct):
                rows.append(record_issue("unprocessed_input", path.name, "发现库根的未接管档案目录"))
                continue
            for entry in direct:
                name = entry.relative_to(library.root).as_posix()
                if name not in seen and name not in known_generated:
                    rows.append(record_issue("unprocessed_input" if path_kind(entry) != "link" else "skipped_link", name,
                                             "发现未登记的原始内容或候选资源"))
        elif kind == "link":
            rows.append(record_issue("skipped_link", path.name, "根目录链接或 junction 需人工核对"))
        elif kind == "file":
            rows.append(record_issue("unprocessed_input", path.name, "发现库根下未登记的文件"))
    return rows


def bundle_inputs(base, limit):
    fingerprints = {}
    for name in ("original", "assets"):
        rows = inventory(child(base, name), limit)
        fingerprints[name] = digest({key: value for key, value in rows.items() if value != MISSING})
    fingerprints["extras"] = digest(snapshot(base, "resource-extras", limit=limit))
    return fingerprints


def generated_findings(library, *, rebase=None, names=None):
    rows = []
    for name, record in library.state["generated"].items():
        if names is not None and name not in names:
            continue
        local = name
        try:
            current = state_of(library.path(local))
            if current == MISSING and rebase and record.get("role") == "report":
                parent, _, filename = name.rpartition("/")
                if parent in rebase:
                    local = f"{rebase[parent]}/{filename}"
                    current = state_of(library.path(local))
            if current == MISSING:
                rows.append(record_issue("missing_generated", local, "生成产物缺失"))
            elif not generated_matches(library, local, current, record):
                rows.append(record_issue("generated_conflict", local, "生成产物有手动修改或损坏"))
        except (AtlasError, OSError) as exc:
            rows.append(record_issue("unsafe_generated", local, str(exc)))
    return rows


def portal_findings(library, records, *, check_research=True):
    rows = []
    unavailable = []
    for name in PORTAL_FILES:
        try:
            if path_kind(library.path(name)) != "file":
                unavailable.append(name)
            elif name not in library.state["generated"]:
                rows.append(record_issue("untracked_generated", name, "入口文件缺少生成指纹"))
        except (AtlasError, OSError):
            unavailable.append(name)
    if unavailable:
        rows.append(record_issue("missing_portal", "index.html", "资料库入口缺少可用文件", files=unavailable))
    if CATALOG_PATH in unavailable:
        return rows
    try:
        actual = read_json(library.path(CATALOG_PATH))
    except (AtlasError, OSError) as exc:
        rows.append(record_issue("invalid_catalog", CATALOG_PATH, str(exc)))
        return rows

    def has_file(name):
        folder, filename = name.rsplit("/", 1)
        try:
            return path_kind(library.path(folder) / filename) == "file"
        except (AtlasError, OSError):
            return False

    expected = build_catalog(library.config, view_entries(records), library.state["resources"], has_file)
    return rows + compare_catalog(expected, actual, check_research=check_research)


def inspect(root, task_id=None, *, detailed=False, log=False):
    from atlas_history import inspect_library
    return inspect_library(root, inspect_contents, task_id, detailed=detailed, log=log)


def inspect_contents(root):
    library = Library(root, unconfigured=True)
    records, problems, _ = library.catalog()
    findings = list(problems) + check_unique(records)
    findings += discover_unmanaged(library, records, problems)
    found_ids = set()
    moves = {}
    processor_drift = 0
    for name, record in records.items():
        brief = record["brief"]
        metadata = brief.metadata
        identifier = metadata["id"]
        found_ids.add(identifier)
        previous = library.state["resources"].get(identifier)
        if not previous:
            findings.append(record_issue("unprocessed_resource", name, "存在有效简报，尚无处理记录", id=identifier))
            continue
        inputs = metadata_fingerprints(metadata)
        changes = []
        if previous.get("path") != name:
            changes.append("moved")
            if previous.get("path"):
                moves[previous["path"]] = name
        if inputs["metadata"] != previous.get("metadata"):
            changes.append("fav" if inputs["metadata_except_fav"] == previous.get("metadata_except_fav") else "metadata")
        if fingerprint_field(brief.user_text) != previous.get("user_text"):
            changes.append("user_text")
        actual = fingerprint_field(brief.generated)
        if actual != previous.get("generated_brief"):
            changes.append("generated_brief")
            findings.append(record_issue("generated_conflict", f"{name}/brief.md", "简报生成区有用户改动或缺失"))
        try:
            base = library.path(name)
            if path_kind(base / LEGACY_REPORT) != "missing":
                findings.append(record_issue("legacy_report", f"{name}/{LEGACY_REPORT}", "旧 HTML 报告需要按计划迁移"))
            for key, value in bundle_inputs(base, library.limit).items():
                if value != previous.get(key, digest({}) if key == "extras" else None):
                    changes.append(key)
            research_state = state_of(child(base, "research.json"))
            if previous.get("research") != (research_state if research_state != MISSING else None):
                changes.append("research")
        except (AtlasError, OSError) as exc:
            findings.append(record_issue("unreadable_input", name, str(exc)))
        if previous.get("processor") != library.version:
            processor_drift += 1
        if changes:
            kind = "fav_only" if changes == ["fav"] else "moved_resource" if "moved" in changes else "changed_resource"
            findings.append(record_issue(kind, name, "简报属性、输入或产物相比上次处理有变化", id=identifier,
                                         changes=changes, previous_path=previous.get("path")))
        if previous.get("status") == "partial":
            findings.append(record_issue("partial", name, "资源还有待补研究资料", id=identifier, gaps=previous.get("gaps", [])))
    for identifier, previous in library.state["resources"].items():
        if identifier not in found_ids:
            findings.append(record_issue("missing_resource", previous.get("path"), "处理记录中存在资源，当前未找到有效简报", id=identifier))
    findings += generated_findings(library, rebase=moves)
    if library.config_before != MISSING:
        findings += portal_findings(library, records)
    findings += execution_findings(root)
    try:
        git = git_status(root)
    except (AtlasError, OSError) as exc:
        git = {"available": bool(shutil.which("git")), "changes": [], "error": str(exc)}
    return {"status": "uninitialized" if library.config_before == MISSING else "inspected", "library": str(root),
            "resources": len(records), "findings": findings, "git": git,
            "processor_drift": processor_drift,
            "config": str(library.config_path) if library.config_before != MISSING else None}


def validate_bundle(base, previous=None, limit=MAX_ENTRIES, *, allow_unprocessed=False):
    issues = []
    status = None
    mode = None
    unprocessed = previous is None and allow_unprocessed
    try:
        brief = parse_brief(read_utf8(child(base, "brief.md")), str(base / "brief.md"))
        if not unprocessed and not brief.managed:
            issues.append(record_issue("unmanaged_brief", "brief.md", "缺少简报生成区边界"))
        if previous and fingerprint_field(brief.generated) != previous.get("generated_brief"):
            issues.append(record_issue("generated_conflict", "brief.md", "简报生成内容与处理记录不一致"))
        assets = []
        research_path = child(base, "research.json")
        report_path = base / REPORT
        legacy_report = path_kind(base / LEGACY_REPORT) != "missing"
        if legacy_report:
            issues.append(record_issue("legacy_report", LEGACY_REPORT, "旧 HTML 报告需要按计划迁移"))
        if (previous and previous.get("mode") == "full" or
                legacy_report or path_kind(research_path) != "missing" or path_kind(report_path) != "missing"):
            mode = "full"
            if path_kind(report_path) != "file":
                issues.append(record_issue("missing_report", REPORT, "完整研究需要 Markdown 报告"))
            else:
                try:
                    if not read_utf8(report_path).strip():
                        issues.append(record_issue("invalid_report", REPORT, "Markdown 报告文件是空的"))
                except (AtlasError, OSError) as exc:
                    issues.append(record_issue("invalid_report", REPORT, str(exc)))
            if path_kind(research_path) != "file":
                issues.append(record_issue("missing_research", "research.json", "完整研究需要研究事实和来源记录"))
            else:
                research = validate_research(read_json(research_path))
                assets = research.get("assets", [])
                status = current_research_status(brief.metadata, research)
                if status != research["status"]:
                    issues.append(record_issue("research_status_mismatch", "research.json", "状态与实际资料缺项不同"))
        else:
            mode = "light"
            manifest_path = child(base, ASSET_MANIFEST)
            if path_kind(manifest_path) == "file":
                manifest = read_json(manifest_path)
                schema_one(manifest, "图片清单")
                assets = object_array(manifest.get("assets"), "图片清单 assets")
            status = previous.get("status") if previous else (
                "partial" if "### 待补资料" in (brief.generated or "") else "complete")
        issues += inspect_assets(base, assets)
        ledger_path = child(base, INTAKE)
        if path_kind(ledger_path) == "file":
            ledger = read_json(ledger_path)
            schema_one(ledger, "原始内容记录")
            for entry in object_array(ledger.get("entries"), "原始内容记录 entries"):
                saved = relative(entry.get("saved_path"))
                if len(saved.parts) < 2 or saved.parts[0] != "original":
                    issues.append(record_issue("missing_original", str(saved), "档案的原始内容位置缺失或不在受控目录"))
                    continue
                original = child(base, saved.as_posix())
                kind = "directory" if entry.get("kind") == "adopted" else entry.get("kind")
                if path_kind(original) != kind or kind not in {"directory", "file"}:
                    issues.append(record_issue("missing_original", str(saved), "记录的原始文件或目录找不到"))
                    continue
                actual = inventory(original, limit)
                tree = entry.get("tree_fingerprint")
                if (tree is not None and digest(actual) != tree) or content_profile(actual) != entry.get("fingerprint"):
                    issues.append(record_issue("original_changed", str(saved), "原始内容的实际结构或文件指纹与摄入记录不同"))
    except (AtlasError, OSError) as exc:
        issues.append(record_issue("invalid_resource", str(base), str(exc)))
    if unprocessed:
        mode, status = "unknown", "unprocessed"
    return {"path": str(base), "mode": mode, "status": "invalid" if issues else status, "issues": issues}


def validate_links(library, name):
    path = library.path(name)
    rows = []
    for text in re.findall(r"\]\(([^\s)]+)\)", read_utf8(path)):
        parsed = urlsplit(text)
        if parsed.scheme or parsed.netloc or not parsed.path:
            rows.append(record_issue("invalid_link", name, "派生导航链接应使用库内相对路径", link=text))
            continue
        target = Path(os.path.abspath(path.parent / unquote(parsed.path)))
        if not within(target, library.root):
            rows.append(record_issue("escaped_link", name, "导航链接越过资料库边界", link=text))
            continue
        try:
            if path_kind(checked(target)) not in {"file", "directory"}:
                rows.append(record_issue("broken_link", name, "导航链接找不到有效目的地", link=text))
        except (AtlasError, OSError) as exc:
            rows.append(record_issue("invalid_link", name, str(exc), link=text))
    return rows


def validate(root=None, resource=None):
    if resource is not None:
        base = checked(absolute(resource))
        root = next((parent for parent in base.parents if path_kind(child(parent, CONFIG)) == "file"), None)
        previous = None
        if root:
            library = Library(root)
            relative_name = base.relative_to(root).as_posix()
            previous = next((row for row in library.state["resources"].values() if row.get("path") == relative_name), None)
        result = validate_bundle(base, previous, library.limit if root else MAX_ENTRIES, allow_unprocessed=root is not None)
        if root:
            for filename in (REPORT, LEGACY_REPORT):
                report = f"{relative_name}/{filename}"
                expected = library.state["generated"].get(report)
                if not expected:
                    continue
                try:
                    if state_of(library.path(report)) != expected["fingerprint"]:
                        result["issues"].append(record_issue("generated_conflict", filename, "报告与上次生成指纹不同"))
                except (AtlasError, OSError) as exc:
                    result["issues"].append(record_issue("invalid_report", filename, str(exc)))
        result["valid"] = not result["issues"]
        if not result["valid"]:
            result["status"] = "invalid"
        return result
    library = Library(root)
    records, problems, _ = library.catalog()
    issues = list(problems) + check_unique(records) + generated_findings(library) + portal_findings(library, records)
    for name in ("README.md", "INDEX.md"):
        if path_kind(library.path(name)) != "file" and not any(row["path"] == name for row in issues):
            issues.append(record_issue("missing_generated", name, "资料库根导航缺失"))
    for name, row in library.state["generated"].items():
        if row.get("role") == "navigation" and name.endswith(".md") and path_kind(library.path(name)) == "file":
            issues += validate_links(library, name)
    resources = [validate_bundle(library.path(name), library.state["resources"].get(record["metadata"]["id"]), library.limit,
                                 allow_unprocessed=True)
                 for name, record in records.items()]
    found = {record["metadata"]["id"] for record in records.values()}
    for identifier, row in library.state["resources"].items():
        if identifier not in found:
            issues.append(record_issue("missing_resource", row.get("path"), "处理记录中的资源档案缺失", id=identifier))
    valid = not issues and not any(row["issues"] for row in resources)
    return {"status": "valid" if valid else "invalid", "valid": valid, "library": str(root),
            "resources": resources, "issues": issues}
