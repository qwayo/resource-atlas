"""仅打包技能运行需要的文件；不将研究记录、原型、测试或实际资料库装进包。"""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import zipfile


def main():
    parser = argparse.ArgumentParser(description="打包 Resource Atlas 技能，已有输出不会被覆盖")
    output = parser.add_mutually_exclusive_group(required=True)
    output.add_argument("--out", help="输出 ZIP 安装包")
    output.add_argument("--skill-dir", help="导出可用于 skills add 的技能目录")
    args = parser.parse_args()
    here = Path(__file__).resolve().parents[1]
    published = here / "skills" / "resource-atlas"
    root = published if (published / "SKILL.md").is_file() else here
    target = Path(args.out or args.skill_dir).resolve()
    if target.exists():
        parser.error("输出已存在，请使用新文件名，或按回收约定先保存旧包")
    required = [root / "SKILL.md", root / "requirements.txt"]
    files = required[:]
    for dirname in ("references", "assets", "agents"):
        files.extend(p for p in (root / dirname).rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    files.extend((root / "scripts").glob("atlas*.py"))
    for path in required:
        if not path.is_file():
            parser.error("缺少 " + str(path))
    target.parent.mkdir(parents=True, exist_ok=True)
    files = sorted(set(files))
    if args.skill_dir:
        with TemporaryDirectory(dir=target.parent, prefix=".atlas-export-") as temporary:
            staged = Path(temporary) / "resource-atlas"
            for path in files:
                destination = staged / path.relative_to(root)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, destination)
            if target.exists():
                parser.error("输出已存在，请使用新目录")
            staged.rename(target)
    else:
        with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("resource-atlas/libraries.txt", "")
            for path in files:
                archive.write(path, "resource-atlas/" + path.relative_to(root).as_posix())
    print(str(target))


if __name__ == "__main__":
    main()
