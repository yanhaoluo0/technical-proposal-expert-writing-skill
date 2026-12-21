"""内网安装入口，随离线包分发。"""

from pathlib import Path
import json
import platform
import shutil
import subprocess
import sys


def main():
    root = Path(__file__).resolve().parent
    info = json.loads((root / "bundle.json").read_text(encoding="utf-8"))
    expected = info["python"]
    if (
        sys.implementation.name != "cpython"
        or list(sys.version_info[:2]) != expected
        or platform.system() != info["os"]
        or platform.machine().lower() != info["arch"]
    ):
        sys.exit(
            f"本包需要 {info['os']} {info['arch']} CPython {expected[0]}.{expected[1]}，请在匹配环境重新打包。"
        )
    if not shutil.which("uv"):
        sys.exit("请先将 uv 可执行文件放入 PATH。")
    args = sys.argv[1:] or ["install"]
    cmd = [
        "uv",
        "--no-config",
        "--offline",
        "--no-python-downloads",
        "tool",
        "run",
        "--isolated",
        "--no-index",
        "--python",
        sys.executable,
        "--from",
        str(root / info["wheel"]),
        "technical-proposal-expert",
        *args,
        "--wheelhouse",
        str(root / "wheels"),
    ]
    sys.exit(subprocess.call(cmd))


if __name__ == "__main__":
    main()
