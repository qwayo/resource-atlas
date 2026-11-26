"""从资源属性和处理结果生成可移动的导航及集合。"""

from collections import defaultdict
import json

from atlas_content import dump_yaml, md, md_link
from atlas_fs import path_key


def bullets(rows, empty="暂无资源。"):
    return [f"- {row}" for row in rows] if rows else [empty]


def markdown(heading, rows):
    return "\n".join([f"# {md(heading)}", "", *rows]) + "\n"


def resource_link(record, prefix):
    metadata = record["metadata"]
    link = md_link(metadata["title"], f"{prefix}/brief.md")
    kinds = "、".join(md(kind) for kind in metadata["types"])
    summary = f" · {md(record['summary'])}" if record.get("summary") else ""
    return f"{link} · {kinds}{summary}"


def base_view(kinds):
    order = ["formula.entry", "note.domain", "note.types", "note.fav", "note.created"]
    views = [
        {"type": "table", "name": "全部资源", "order": list(order)},
        {"type": "table", "name": "收藏", "filters": "note.fav == true", "order": list(order)},
    ]
    for kind in kinds:
        value = json.dumps(kind, ensure_ascii=False)
        views.append({"type": "table", "name": f"类型 · {kind}", "filters": f"list(note.types).contains({value})", "order": list(order)})
    return dump_yaml({
        "filters": {"and": ['file.path.endsWith("/brief.md")', 'note.schema_version == 1', 'note.id != null',
                            'file.folder.split("/").length == this.file.folder.split("/").length + 1',
                            'file.folder.split("/").slice(0, -2).join("/") == this.file.folder.split("/").slice(0, -1).join("/")']},
        "formulas": {"entry": "file.asLink(note.title)"},
        "properties": {"formula.entry": {"displayName": "简报"},
                       "note.domain": {"displayName": "领域"}, "note.types": {"displayName": "类型"},
                       "note.fav": {"displayName": "收藏"}, "note.created": {"displayName": "建档日期"}},
        "views": views,
    })


def nav_files(config, records, *, include_stop=False):
    collections = config["collections_dir"]
    views = config["views"]
    grouped = defaultdict(list)
    kinds = defaultdict(list)
    for record in sorted(records, key=lambda entry: (path_key(entry["metadata"]["title"]), path_key(entry["path"]))):
        grouped[record["metadata"]["domain"]].append(record)
        for kind in record["metadata"]["types"]:
            kinds[kind].append(record)
    domains = sorted(grouped, key=path_key)
    ordered_kinds = sorted(kinds, key=path_key)
    files = {}

    launch = "在资料库根目录运行 `python start-atlas.py` 打开网页入口。"
    if include_stop:
        launch += "运行 `python stop-atlas.py` 停止本机服务。"
    readme = ["资料库按主要领域保存资源档案。资源简报提供短说明、来源与档案导航。", "", launch, "",
              f"- {md_link('资料库索引', 'INDEX.md')}"]
    if views["markdown"] or views["obsidian"]:
        readme.append(f"- {md_link('集合入口', f'{collections}/README.md')}")
    files["README.md"] = markdown(config["library_name"], readme)
    index = [f"[资料库说明](README.md)", "", "## 领域", ""]
    index += bullets([f"{md_link(domain, f'{domain}/INDEX.md')} · {len(grouped[domain])} 个资源" for domain in domains])
    if views["markdown"] or views["obsidian"]:
        index += ["", "## 集合", "", f"- {md_link('按属性浏览', f'{collections}/README.md')}"]
    files["INDEX.md"] = markdown("资料库索引", index)

    for domain in domains:
        files[f"{domain}/README.md"] = markdown(domain, [
            f"此领域包含 {len(grouped[domain])} 个资源。", "",
            f"- [浏览领域资源](INDEX.md)", "- [资料库索引](../INDEX.md)",
        ])
        links = [resource_link(record, record["path"].split("/", 1)[1]) for record in grouped[domain]]
        files[f"{domain}/INDEX.md"] = markdown(f"{domain}资源索引", ["[资料库索引](../INDEX.md)", "", *bullets(links)])

    view_links = []
    if views["markdown"]:
        view_links += [md_link("按类型浏览", "by-type.md"), md_link("收藏", "favorites.md")]
        types = []
        for kind in ordered_kinds:
            types += [f"## {md(kind)}", "", *bullets([resource_link(row, f"../{row['path']}") for row in kinds[kind]]), ""]
        files[f"{collections}/by-type.md"] = markdown("按类型浏览", types or ["暂无资源。"])
        favorites = [row for group in grouped.values() for row in group if row["metadata"]["fav"]]
        files[f"{collections}/favorites.md"] = markdown("收藏", bullets([resource_link(row, f"../{row['path']}") for row in favorites]))
    if views["obsidian"]:
        view_links.append(md_link("Obsidian 资源视图", "resources.base"))
        files[f"{collections}/resources.base"] = base_view(ordered_kinds)
    if view_links:
        files[f"{collections}/README.md"] = markdown("资源集合", ["[资料库索引](../INDEX.md)", "", *bullets(view_links)])
    return files
