"""收藏写入沿用计划的锁、指纹核对、恢复副本和操作日志。"""

import json
from pathlib import Path
import tempfile
from uuid import uuid4
import yaml

from atlas_catalog import catalog_text
from atlas_content import AtlasLoader, parse_brief
from atlas_execution import apply_plan, recover_pending_favorite
from atlas_fs import AtlasError, CATALOG_PATH, child, digest, file_lock, file_state, state_of
from atlas_store import Library, Plan, metadata_fingerprints, write_plan
from atlas_views import nav_files


def replace_favorite(brief, value):
    """仅替换 fav 标量，保留注释、BOM、换行与用户正文。"""
    header = next(yaml.compose_all(brief.text[:brief.header_end], Loader=AtlasLoader))
    node = next(node for key, node in header.value if key.value == "fav")
    updated = brief.text[:node.start_mark.index] + ("true" if value else "false") + brief.text[node.end_mark.index:]
    if parse_brief(updated).metadata != {**brief.metadata, "fav": value}:
        raise AtlasError("无法在保留其他属性的情况下修改收藏")
    return updated


def set_favorite(root, load_catalog, identifier, value, expected):
    if not any(row["id"] == identifier for row in json.loads(load_catalog().payload)["resources"]):
        raise KeyError(identifier)
    with file_lock(child(root, ".atlas/journal/favorite.lock"), "已有收藏正在保存", wait=True):
        recover_pending_favorite(root)
        return _set_favorite(root, load_catalog, identifier, value, expected)


def _set_favorite(root, load_catalog, identifier, value, expected):
    # 目录由 HTTP 服务验证登记范围；请求只接受资源 ID，不能指定文件路径。
    payload = load_catalog().payload
    catalog_before = file_state(payload)
    catalog = json.loads(payload)
    resource = next((row for row in catalog["resources"] if row["id"] == identifier), None)
    if resource is None:
        raise KeyError(identifier)
    library = Library(root)
    if (library.state["generated"].get(CATALOG_PATH, {}).get("fingerprint") != catalog_before
            or state_of(library.path(CATALOG_PATH)) != catalog_before):
        raise AtlasError("资料目录已变化或包含手工修改，请重新读取目录后重试")
    name = resource["documents"]["brief"]
    path = library.path(name)
    before = state_of(path)
    brief = parse_brief(path.read_bytes().decode("utf-8"), name)
    if state_of(path) != before or brief.metadata["id"] != identifier:
        raise AtlasError("资源已变化，请重新读取目录后重试")
    if brief.metadata["fav"] == value and resource["fav"] == value:
        return {"id": identifier, "fav": value}
    if brief.metadata["fav"] not in (expected, value):
        raise AtlasError("收藏状态已变化，请重新读取目录后重试")

    plan = Plan("favorite", library, f"{'收藏' if value else '取消收藏'}：{brief.metadata['title']}")
    # 网页的一次收藏操作不会提交 Git、升级入口模板或触发全库重建。
    plan.data["auto_commit"] = False
    # 相同秒内来回切换也属于新操作；仅中断续跑复用原计划标识。
    plan.data["request_id"] = uuid4().hex
    plan.write(name, replace_favorite(brief, value), "仅修改简报收藏属性", protected=True, expected=before)
    resource["fav"] = value
    catalog.pop("generated_at", None)
    catalog.pop("revision", None)
    catalog["revision"] = digest(catalog)
    plan.write(CATALOG_PATH, catalog_text(catalog, None), "同步网页收藏状态", generated="portal", expected=catalog_before)
    if library.config["views"]["markdown"]:
        entries = [{"path": row["path"], "metadata": row, "summary": row["summary"]} for row in catalog["resources"]]
        favorites = f"{library.config['collections_dir']}/favorites.md"
        plan.write(favorites, nav_files(library.config, entries)[favorites], "同步收藏集合", generated="navigation")
    previous = plan.state["resources"].get(identifier)
    fingerprints = metadata_fingerprints({**brief.metadata, "fav": value})
    if previous and previous.get("metadata_except_fav") == fingerprints["metadata_except_fav"]:
        plan.state["resources"][identifier] = {**previous, "metadata": fingerprints["metadata"]}
    data = plan.finish()
    if data["conflicts"]:
        raise AtlasError("收藏未保存：简报或收藏集合有未同步的修改，请先核对并重建入口")
    temporary = Path(library.config["storage"].get("temp_root") or tempfile.gettempdir())
    plan_path = temporary / "resource-atlas" / "favorites" / f"{data['plan_id']}.json"
    write_plan(data, plan_path)
    apply_plan(plan_path, data["plan_id"])
    return {"id": identifier, "fav": value}
