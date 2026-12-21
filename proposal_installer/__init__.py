"""Install a self-contained skill from the wheel or a development checkout."""

import argparse
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

NAME = "technical-proposal-expert"
AGENTS = {"codex": ".agents", "claude": ".claude", "cursor": ".cursor"}
MARKER = ".proposal-install.json"
PYTHON = Path("Scripts/python.exe" if os.name == "nt" else "bin/python")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def payload():
    root = Path(__file__).resolve().parent / "skill"
    if not root.is_dir():  # uv run in an editable checkout
        root = root.parent.parent
    paths = [
        "SKILL.md",
        "requirements.txt",
        "scripts/bid.py",
        "scripts/bid_sources.py",
        "scripts/bid_rag.py",
        "scripts/bid_vectors.py",
        "scripts/bid_word.py",
        "scripts/index_materials.py",
    ]
    for folder in ("references", "knowledge", "examples"):
        for f in (root / folder).rglob("*.md"):
            rel = f.relative_to(root)
            if not any(p.startswith(".") or p.endswith(".bid") for p in rel.parts):
                paths.append(rel.as_posix())
    require(
        "references/bid-commands.md" in paths and "knowledge/README.md" in paths,
        "安装包缺少指引或知识库",
    )
    return root, sorted(paths)


def managed(root):
    marker = root / MARKER
    require(
        marker.is_file() and not marker.is_symlink(),
        "不是本工具安装的目录，请另选 --dest，保留已有文件",
    )
    data = json.loads(marker.read_text(encoding="utf-8"))
    require(data["name"] == NAME, "安装记录不匹配")
    for rel, expected in data["files"].items():
        path = root / rel
        require(
            path.resolve() == path
            and path.is_relative_to(root)
            and path.is_file()
            and checksum(path) == expected,
            f"文件缺失、被修改或为链接，已停止：{rel}",
        )
    env = root / ".venv"
    require(
        not env.is_symlink() and (env / ".proposal-env").is_file(), "缺少受管虚拟环境"
    )
    return data


def verify(root):
    data = managed(root)
    python = root / ".venv" / PYTHON
    require(python.is_file(), "项目 Python 不可用，请用 update 重建环境")
    # Test the actual script directory and round-trip a Chinese Word document.
    subprocess.run(
        [
            str(python),
            "-I",
            "-B",
            "-c",
            """
import io, sys, sqlite3
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]) / "scripts"))
import bid, openpyxl, pypdf
from docx import Document
doc, count = bid.build("## 标题\\n\\n中文测试")
buf = io.BytesIO()
doc.save(buf)
if count != 4 or Document(buf).paragraphs[-1].text != "中文测试":
    raise ValueError("Word 回读失败")
print("Python", sys.version.split()[0], "· Word 生成和回读、PDF、Excel、SQLite 正常")
""",
            str(root),
        ],
        check=True,
    )
    print(f"Skill {data['version']} · {len(data['files'])} 个受管文件通过校验")
    if not shutil.which("soffice"):
        print("提示：未找到 soffice，可生成 Word，暂不能自动核对页数。")


def deploy(root, update, wheels):
    source, names = payload()
    if update:
        old = managed(root)
        for name in names:
            dest = root / name
            require(
                dest.resolve() == dest and (name in old["files"] or not dest.exists()),
                f"检测到同名自定义文件或链接，已停止：{name}",
            )
    else:
        require(
            not root.exists(),
            "目录已存在。已受管目录请用 update，其他目录请改用 --dest",
        )
    if wheels:
        require(wheels.is_dir(), f"找不到离线依赖目录 {wheels}")
    root.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root.parent, prefix=".proposal-") as work:
        stage = Path(work) / "new"
        hashes = {}
        for rel in names:
            src, dest = source / rel, stage / rel
            require(src.resolve() == src, f"安装资源不允许符号链接 {rel}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            hashes[rel] = checksum(dest)
        (stage / MARKER).write_text(
            json.dumps(
                dict(name=NAME, version=version(NAME), files=hashes),
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        env = stage / ".venv"
        uv = ["uv", "--no-config", "--no-python-downloads"]
        if wheels:
            uv.append("--offline")
        subprocess.run(
            [*uv, "venv", "--relocatable", "--python", sys._base_executable, str(env)],
            check=True,
        )
        deps = ["--no-index", "--find-links", str(wheels)] if wheels else []
        subprocess.run(
            [
                *uv,
                "pip",
                "install",
                "--python",
                str(env / PYTHON),
                "--require-hashes",
                "--only-binary",
                ":all:",
                "--link-mode",
                "copy",
                *deps,
                "-r",
                str(stage / "requirements.txt"),
            ],
            check=True,
        )
        (env / ".proposal-env").touch()
        verify(stage)
        if not update:
            stage.rename(root)
            try:
                verify(root)
            except BaseException:
                root.rename(stage)
                raise
        else:
            # Swap only managed paths. Keep projects, custom cards and unrelated files in place.
            backup = Path(work) / "old"
            require(managed(root) == old, "安装状态已改变，请重试")
            moved, installed = [], []
            try:
                for rel in [*old["files"], MARKER, ".venv"]:
                    (backup / rel).parent.mkdir(parents=True, exist_ok=True)
                    (root / rel).rename(backup / rel)
                    moved.append(rel)
                for rel in [*names, MARKER, ".venv"]:
                    (root / rel).parent.mkdir(parents=True, exist_ok=True)
                    (stage / rel).rename(root / rel)
                    installed.append(rel)
                verify(root)
            except BaseException:
                for rel in reversed(installed):
                    (root / rel).rename(stage / rel)
                for rel in reversed(moved):
                    (backup / rel).rename(root / rel)
                raise


def main():
    parser = argparse.ArgumentParser(
        prog=NAME, description="安装或核验技术标 Skill，默认面向 Codex。"
    )
    parser.add_argument("--version", action="version", version=version(NAME))
    parser.add_argument("command", choices=("install", "update", "doctor"))
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--agent", choices=AGENTS, default="codex")
    target.add_argument("--dest", type=Path, help="完整 Skill 目录，不是父目录")
    parser.add_argument(
        "--wheelhouse", type=Path, help="仅使用此目录内的离线依赖，不访问索引"
    )
    args = parser.parse_args()
    path = args.dest or Path.home() / AGENTS[args.agent] / "skills" / NAME
    path = path.expanduser()
    try:
        require(not path.is_symlink(), "不能覆盖符号链接，请指定真实安装位置")
        root = path.resolve()
        if args.command == "doctor":
            verify(root)
        else:
            deploy(
                root,
                args.command == "update",
                args.wheelhouse.resolve() if args.wheelhouse else None,
            )
        print(f"完成：{root}")
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"未完成：{exc}\n")


if __name__ == "__main__":
    main()
