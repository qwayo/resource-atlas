"""生成并核对资料库入口消费的目录数据。"""

from datetime import date, datetime, timezone

from atlas_fs import CATALOG_PATH, REPORT, digest, json_text, path_key


def date_value(value):
    if isinstance(value, str):
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError:
            pass
    return None


def build_catalog(config, entries, processed, has_file):
    resources = []
    for entry in sorted(entries, key=lambda row: (path_key(row["metadata"]["title"]), path_key(row["path"]))):
        metadata = entry["metadata"]
        identifier = metadata["id"]
        folder = entry["path"]
        previous = processed.get(identifier, {})
        mode = previous.get("mode")
        status = previous.get("status")
        if mode not in ("full", "light"):
            mode = "unknown"
        if mode == "unknown" or status not in ("complete", "partial"):
            status = "unprocessed"
        documents = {"brief": f"{folder}/brief.md"}
        report = f"{folder}/{REPORT}"
        if has_file(report):
            documents["report"] = report
        if mode == "full" and status == "complete" and (
            "report" not in documents or not has_file(f"{folder}/research.json")
        ):
            status = "partial"
        resources.append({
            "id": identifier, "path": folder, "title": metadata["title"], "domain": metadata["domain"],
            "types": metadata["types"], "summary": entry["summary"], "tags": metadata["tags"],
            "fav": metadata["fav"], "created": metadata["created"], "mode": mode, "status": status,
            "updated": date_value(metadata.get("updated")) or date_value(previous.get("updated")) or metadata["created"],
            "documents": documents,
        })
    viewer = config["viewer"]
    catalog = {
        "schema_version": 1,
        "name": config["library_name"],
        "domains": sorted({row["domain"] for row in resources}, key=path_key),
        "types": sorted({kind for row in resources for kind in row["types"]}, key=path_key),
        "obsidian": {"vaultName": viewer["obsidian_vault"]},
        "page_size": viewer["page_size"],
        "resources": resources,
    }
    catalog["revision"] = digest(catalog)
    return catalog


def catalog_text(catalog, previous):
    stamp = None
    if isinstance(previous, dict) and catalog == {key: value for key, value in previous.items() if key != "generated_at"}:
        stored_stamp = previous.get("generated_at")
        if isinstance(stored_stamp, str) and stored_stamp.strip():
            stamp = stored_stamp
    return json_text({**catalog, "generated_at": stamp or datetime.now(timezone.utc).isoformat(timespec="seconds")})


def differing_fields(expected, actual):
    return [key for key, value in expected.items()
            if key not in actual or type(actual[key]) is not type(value) or actual[key] != value]


def compare_catalog(expected, actual, *, check_research=True):
    findings = []

    def issue(kind, message, **details):
        findings.append({"kind": kind, "path": CATALOG_PATH, "message": message, **details})

    expected_ids = {row["id"]: row for row in expected["resources"]}
    expected_paths = {row["path"]: row for row in expected["resources"]}
    for row in expected["resources"]:
        if check_research and row["mode"] == "full" and "report" not in row["documents"]:
            issue("catalog_missing_detail", "完整研究缺少可用的 Markdown 报告", id=row["id"], resource=row["path"])
    if not isinstance(actual, dict) or not isinstance(actual.get("resources"), list):
        issue("invalid_catalog", "目录缺少有效的资源列表")
        return findings
    if not isinstance(actual.get("generated_at"), str) or not actual["generated_at"].strip():
        issue("invalid_catalog", "目录缺少有效的生成时间")
    header = {key: value for key, value in expected.items() if key != "resources"}
    fields = differing_fields(header, actual)
    if fields:
        issue("catalog_stale", "目录版本或库级展示属性过期", fields=fields)

    seen_ids = set()
    seen_paths = set()
    for index, row in enumerate(actual["resources"]):
        if not isinstance(row, dict) or not all(isinstance(row.get(key), str) and row[key] for key in ("id", "path")):
            issue("invalid_catalog", "目录条目需要有效的资源 ID 和相对目录", entry=index)
            continue
        identifier = row["id"]
        folder = row["path"]
        if identifier in seen_ids or path_key(folder) in seen_paths:
            issue("catalog_duplicate_resource", "目录重复列出资源 ID 或目录", id=identifier, resource=folder)
        seen_ids.add(identifier)
        seen_paths.add(path_key(folder))
        wanted = expected_ids.get(identifier)
        if wanted is None:
            issue("catalog_extra_resource", "目录列出的资源没有对应的有效简报", id=identifier, resource=folder)
        else:
            fields = differing_fields(wanted, row)
            if fields:
                issue("catalog_stale_resource", "目录中的资源属性或路径过期", id=identifier, resource=folder, fields=fields)

        expected_docs = expected_paths.get(folder, {}).get("documents", {})
        documents = row.get("documents")
        if not isinstance(documents, dict):
            documents = {}
        if "brief" not in documents:
            issue("catalog_broken_link", "目录条目缺少简报入口", id=identifier, resource=folder, document="brief")
        if "report" in expected_docs and "report" not in documents:
            issue("catalog_missing_detail", "目录条目缺少现有报告入口", id=identifier, resource=folder)
        for label, target in documents.items():
            if not isinstance(target, str) or expected_docs.get(label) != target:
                issue("catalog_broken_link", "目录文档位置失效或超出资料档案范围",
                      id=identifier, resource=folder, document=label)

    for identifier, row in expected_ids.items():
        if identifier not in seen_ids:
            issue("catalog_missing_resource", "目录遗漏有效的资源简报", id=identifier, resource=row["path"])
    return findings


def render_launcher(skill, *, stop=False):
    action = '"stop", "--library", str(library)' if stop else '"serve", "--library", str(library), "--open"'
    description = "停止当前资料库的本机网页服务。" if stop else "启动当前资料库的本地阅读与收藏入口。"
    return f'''#!/usr/bin/env python3
"""{description}"""

import os
from pathlib import Path
import subprocess
import sys


def main():
    library = Path(__file__).resolve().parent
    skill = Path(os.environ.get("RESOURCE_ATLAS_SKILL") or {str(skill)!r}).expanduser()
    cli = skill / "scripts" / "atlas.py"
    if not cli.is_file():
        raise SystemExit("找不到 Resource Atlas 技能。请设置 RESOURCE_ATLAS_SKILL 指向技能目录。")
    return subprocess.call([sys.executable, str(cli), {action}])


if __name__ == "__main__":
    raise SystemExit(main())
'''
