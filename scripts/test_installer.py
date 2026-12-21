"""使用本次构建的离线包验收安装器，无分发包时默认跳过。"""

import json
import os
import platform
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
BUNDLE = (
    ROOT
    / "dist"
    / f"technical-proposal-expert-{VERSION}-{platform.system()}-{platform.machine().lower()}-cp{sys.version_info.major}{sys.version_info.minor}.zip"
)


@unittest.skipUnless(
    BUNDLE.is_file() and shutil.which("uv"), "请先运行 scripts/build_offline.py"
)
class InstallerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dest = self.root / "测试 空格" / "technical-proposal-expert"
        with zipfile.ZipFile(BUNDLE) as z:
            z.extractall(self.root)
        self.launcher = self.root / BUNDLE.stem / "offline.py"
        self.env = dict(
            os.environ,
            UV_OFFLINE="1",
            UV_CACHE_DIR=str(self.root / "cache"),
            UV_NO_PYTHON_DOWNLOADS="1",
            UV_NO_INDEX="1",
        )

    def cli(self, command, ok=True):
        result = subprocess.run(
            [sys.executable, self.launcher, command, "--dest", self.dest],
            capture_output=True,
            text=True,
            env=self.env,
            cwd=self.root,
        )
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        return result.stderr

    def test_install_update(self):
        self.cli("install")
        self.cli("doctor")
        self.cli("install", False)
        custom = self.dest / "knowledge" / "新增卡片.md"
        custom.write_text("保留", encoding="utf8")
        self.cli("update")
        self.assertEqual(custom.read_text(encoding="utf8"), "保留")
        python = (
            self.dest
            / ".venv"
            / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        )
        bid = [python, self.dest / "scripts/bid.py", self.root / "example.bid"]
        subprocess.run(
            [*bid, "init", "--builtin"], check=True, capture_output=True, env=self.env
        )
        found = json.loads(
            subprocess.check_output([*bid, "search", "幂等"], env=self.env)
        )
        self.assertTrue(any("Kafka" in row["file"] for row in found))
        fetched = json.loads(
            subprocess.check_output([*bid, "fetch", found[0]["id"]], env=self.env)
        )
        self.assertEqual(fetched["body"], found[0]["body"])
        skill = self.dest / "SKILL.md"
        skill.write_text("本地修订", encoding="utf8")
        self.cli("doctor", False)
        self.cli("update", False)
        self.assertEqual(skill.read_text(encoding="utf8"), "本地修订")

    def test_missing_wheel(self):
        next((self.launcher.parent / "wheels").glob("lxml*.whl")).rename(
            self.root / "absent.whl"
        )
        self.cli("install", False)
        self.assertFalse(self.dest.exists())

    def test_legacy_directory(self):
        self.dest.mkdir(parents=True)
        original = self.dest / "SKILL.md"
        original.write_text("旧版", encoding="utf8")
        self.cli("install", False)
        self.cli("update", False)
        self.assertEqual(original.read_text(encoding="utf8"), "旧版")
