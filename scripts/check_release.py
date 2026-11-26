"""校验技能版本、README 下载入口与 dist 安装包保持一致。"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import re
import sys
import zipfile

import yaml

REPO = Path(__file__).resolve().parents[1]
SKILL = REPO / "skills" / "resource-atlas" / "SKILL.md"
README = REPO / "README.md"
DIST = REPO / "dist"
VERSION = re.compile(r"\d+\.\d+\.\d+")

REQUIRED = (
    "resource-atlas/SKILL.md",
    "resource-atlas/requirements.txt",
    "resource-atlas/libraries.txt",
    "resource-atlas/agents/openai.yaml",
    "resource-atlas/assets/DESIGN.md",
    "resource-atlas/assets/default-config.yaml",
    "resource-atlas/assets/portal/index.html",
    "resource-atlas/assets/setup-plan.html",
    "resource-atlas/scripts/atlas.py",
    "resource-atlas/scripts/atlas_store.py",
)
FORBIDDEN = (
    "resource-atlas/tests/",
    "resource-atlas/docs/",
    "resource-atlas/prototypes/",
    "resource-atlas/.scratch/",
    "resource-atlas/assets/report.html",
    "resource-atlas/package_skill.py",
    "resource-atlas/scripts/package_skill.py",
)


def fail(message: str) -> None:
    print("错误：" + message, file=sys.stderr)
    raise SystemExit(1)


def frontmatter(text: str) -> dict:
    parts = text.split("---", 2)
    if len(parts) < 3:
        fail("SKILL.md 缺少 frontmatter")
    data = yaml.safe_load(parts[1]) or {}
    if not isinstance(data, dict):
        fail("SKILL.md frontmatter 必须是映射")
    return data


def skill_version(text: str) -> str:
    data = frontmatter(text)
    metadata = data.get("metadata") or {}
    version = metadata.get("version")
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        fail("SKILL.md 的 metadata.version 必须是用引号包裹的语义化版本号")
    return version


def zip_version(archive: zipfile.ZipFile) -> str:
    try:
        text = archive.read("resource-atlas/SKILL.md").decode("utf-8")
    except KeyError:
        fail("安装包缺少 resource-atlas/SKILL.md")
    return skill_version(text)


def verify_archive(archive: zipfile.ZipFile, version: str) -> None:
    names = archive.namelist()
    missing = [name for name in REQUIRED if name not in names]
    if missing:
        fail("安装包缺少文件：" + "、".join(missing))
    forbidden = [name for name in names if any(name == item or name.startswith(item) for item in FORBIDDEN)]
    if forbidden:
        fail("安装包含有不应分发的文件：" + "、".join(forbidden[:5]))
    if zip_version(archive) != version:
        fail("安装包 SKILL.md 的版本与源文件不一致")


def main() -> None:
    parser = argparse.ArgumentParser(description="校验 Resource Atlas 发布元数据")
    parser.add_argument("--archive", metavar="PATH", help="额外校验指定安装包")
    parser.add_argument("--tag", metavar="NAME", help="校验 Git tag 与技能版本号一致")
    args = parser.parse_args()

    version = skill_version(SKILL.read_text(encoding="utf-8"))
    if args.tag and args.tag != f"v{version}":
        fail(f"tag {args.tag} 与技能版本号不一致，应为 v{version}")
    readme = README.read_text(encoding="utf-8")
    if f"dist/resource-atlas-{version}.zip" not in readme:
        fail(f"README.md 未指向 dist/resource-atlas-{version}.zip")

    package = DIST / f"resource-atlas-{version}.zip"
    checksum = DIST / f"resource-atlas-{version}.sha256"
    if not package.is_file():
        fail(f"缺少 {package.relative_to(REPO)}")
    if not checksum.is_file():
        fail(f"缺少 {checksum.relative_to(REPO)}")
    actual = hashlib.sha256(package.read_bytes()).hexdigest()
    recorded = checksum.read_text(encoding="utf-8").strip().lower()
    if recorded != actual:
        fail(f"{checksum.relative_to(REPO)} 与实际安装包不一致")

    with zipfile.ZipFile(package) as archive:
        verify_archive(archive, version)
    if args.archive:
        with zipfile.ZipFile(args.archive) as archive:
            verify_archive(archive, version)

    print(f"版本 {version}：README、dist 安装包与校验和一致")


if __name__ == "__main__":
    main()
