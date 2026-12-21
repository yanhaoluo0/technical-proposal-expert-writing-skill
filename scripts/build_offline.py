"""在联网、与内网目标平台匹配的环境生成离线分发包。"""

import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    subprocess.run(args, check=True, cwd=ROOT)


def main():
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf8"))[
        "project"
    ]["version"]
    arch = platform.machine().lower()
    system = platform.system()
    major, minor = sys.version_info[:2]
    if sys.implementation.name != "cpython":
        sys.exit("离线构建请使用 CPython")
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        locked = subprocess.check_output(
            [
                "uv",
                "export",
                "--locked",
                "--only-group",
                "runtime",
                "--no-annotate",
                "--no-header",
            ],
            cwd=ROOT,
            text=True,
        )
        if locked.strip() != (ROOT / "requirements.txt").read_text().strip():
            sys.exit("请先更新 requirements.txt，详见 README。")
        run("uv", "build", "--wheel", "--out-dir", stage)
        (wheel,) = stage.glob("*.whl")
        run(
            "uv",
            "run",
            "--no-project",
            "--isolated",
            "--python",
            sys.executable,
            "--with",
            "pip",
            "python",
            "-m",
            "pip",
            "download",
            "--disable-pip-version-check",
            "--only-binary=:all:",
            "--require-hashes",
            "--dest",
            stage / "wheels",
            "-r",
            "requirements.txt",
        )
        meta = dict(
            python=[major, minor],
            arch=arch,
            os=system,
            wheel=wheel.name,
            version=version,
        )
        (stage / "bundle.json").write_text(json.dumps(meta), encoding="utf8")
        shutil.copyfile(ROOT / "scripts/offline.py", stage / "offline.py")
        (stage / "使用说明.txt").write_text(
            f"技术标 Skill {version}，适用于 {system} {arch} CPython {major}.{minor}，请预装 uv。\n"
            "解压后运行 python offline.py install，默认安装到 Codex。\n"
            "可选 --agent claude、--agent cursor 或 --dest 完整安装目录。\n"
            "检查 python offline.py doctor，更新 python offline.py update，均带上原目标参数。\n"
            "无需 npm、pip 或外网。请将标书项目保存在独立目录，.venv 仅供运行环境使用。\n",
            encoding="utf8",
        )
        name = f"technical-proposal-expert-{version}-{system}-{arch}-cp{major}{minor}"
        dist = ROOT / "dist"
        dist.mkdir(exist_ok=True)
        out = dist / (name + ".zip")
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            for file in (
                wheel,
                stage / "bundle.json",
                stage / "offline.py",
                stage / "使用说明.txt",
                *sorted((stage / "wheels").glob("*.whl")),
            ):
                archive.write(file, Path(name) / file.relative_to(stage))
        print(out)


if __name__ == "__main__":
    main()
