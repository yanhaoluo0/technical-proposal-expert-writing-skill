import contextlib
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from docx import Document
from openpyxl import Workbook
from pypdf import PdfWriter

import bid
import bid_sources


class ProjectTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.base = Path(d.name)
        self.root = self.base / "项目.bid"
        self.src = self.base / "甲 招标"
        self.src.mkdir()
        self.run_cli("init")
        self.plan = dict(
            title="测试技术标",
            basis_confirmed=True,
            length=dict(mode="range", target=50, min=2, max=100),
            requirements={
                "R1": dict(text="工单", origin="用户粘贴"),
                "R2": dict(text="查询", origin="用户粘贴"),
            },
            decisions={"D1": "年"},
            tasks=[
                dict(
                    id="A",
                    title="一、工单",
                    weight=1,
                    requirements=["R1"],
                    decisions=["D1"],
                ),
                dict(id="B", title="二、查询", weight=1, requirements=["R2"]),
            ],
        )

    def run_cli(self, *argv, data="", fail=False):
        out = io.StringIO()
        if not isinstance(data, str):
            data = json.dumps(data)
        with (
            patch.object(sys, "argv", ["bid", str(self.root), *argv]),
            patch.object(sys, "stdin", io.StringIO(data)),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(out),
        ):
            if fail:
                with self.assertRaises(SystemExit):
                    bid.main()
                return out.getvalue()
            bid.main()
        return json.loads(out.getvalue())

    def approve(self, task, req, quote):
        stamp = self.run_cli("context", task)["stamp"]
        self.run_cli(
            "review",
            task,
            data={
                "pass": True,
                "notes": "模拟评审",
                "stamp": stamp,
                "evidence": {req: quote},
            },
        )

    def finish(self):
        self.run_cli("plan", data=self.plan)
        self.run_cli("save", "A", data="按工单办理。")
        self.approve("A", "R1", "工单")
        self.run_cli("save", "B", data="按原编号查询。")
        self.approve("B", "R2", "查询")

    def test_isolation(self):
        for name in ["甲", "乙"]:
            folder = self.src / name
            folder.mkdir()
            (folder / "资料.md").write_text("# 条款\n" + "测" * 400 + "幂等处理")
        (self.src / "链接").symlink_to(self.base)
        (self.src / "隐藏.doc").write_text("旧版")
        original = self.src / "甲/资料.md"
        original.chmod(0o444)
        mtime = original.stat().st_mtime_ns
        r = self.run_cli("import", "reference", str(self.src))
        self.assertEqual(len(r["added"]), 2)
        self.assertEqual(len(r["skipped"]), 2)
        self.assertEqual(len(self.run_cli("search", "幂等")), 2)
        for item in r["added"].values():
            (self.root / item["copy"]).write_text("副本修改")
            (self.root / item["text"]).write_text("副本修改")
        self.run_cli("index")
        self.assertFalse(self.run_cli("search", "幂等"))
        self.assertEqual(original.stat().st_mtime_ns, mtime)
        self.assertIn("幂等处理", original.read_text())
        self.assertEqual(len(list(self.src.rglob("*.json"))), 0)
        self.run_cli("import", "tender", str(self.base), fail=True)
        self.run_cli("import", "tender", str(self.root / "work"), fail=True)
        self.run_cli("import", "tender", str(self.src / "链接"), fail=True)

    def test_formats(self):
        doc = Document()
        doc.add_heading("响应范围")
        doc.add_table(1, 1).cell(0, 0).text = "工单指标"
        doc.save(self.src / "a.docx")
        wb = Workbook()
        wb.active["B2"] = "延迟"
        wb.save(self.src / "a.xlsx")
        pdf = PdfWriter()
        pdf.add_blank_page(200, 200)
        pdf.write(self.src / "a.pdf")
        (self.src / "a.txt").write_bytes("技术流程".encode("gbk"))
        (self.src / "损坏.docx").write_text("bad")
        r = self.run_cli("import", "tender", str(self.src))
        self.assertEqual(sum(bool(rec["issues"]) for rec in r["added"].values()), 2)
        self.assertIn("表", self.run_cli("search", "工单指标")[0]["body"])
        self.assertIn("B2", self.run_cli("search", "延迟")[0]["body"])
        self.assertTrue(self.run_cli("search", "技术流程"))
        r = self.run_cli("import", "style", str(self.src / "a.docx"))
        self.assertIn("Normal", self.run_cli("style", next(iter(r["added"]))))
        self.finish()
        self.run_cli("export", fail=True)

    def test_progress_and_review(self):
        self.finish()
        self.assertFalse(self.run_cli("status")["issues"])
        self.plan["decisions"]["D1"] = "月"
        change = self.run_cli("plan", data=self.plan)
        self.assertEqual([t["state"] for t in change["tasks"]], ["已过期", "通过"])
        self.assertEqual(change["tasks"][0]["suggested"], 50 - len("按原编号查询。"))
        self.run_cli("export", fail=True)
        stamp = self.run_cli("context", "A")["stamp"]
        report = {
            "pass": True,
            "notes": "测试",
            "stamp": stamp,
            "evidence": {"R1": "虚构内容"},
        }
        self.run_cli("review", "A", data=report, fail=True)
        self.run_cli("save", "A", data="待确认工单")
        report["evidence"]["R1"] = "工单"
        self.run_cli("review", "A", data=report, fail=True)
        report["stamp"] = self.run_cli("context", "A")["stamp"]
        self.run_cli("review", "A", data=report, fail=True)
        self.assertIn(
            "内部草稿",
            Document(self.run_cli("export", "--draft")["output"]).paragraphs[0].text,
        )

    def test_word(self):
        self.finish()
        a = self.run_cli("export")
        b = self.run_cli("export")
        self.assertNotEqual(a["output"], b["output"])
        self.assertEqual(a["count"], len("按工单办理。按原编号查询。"))
        self.assertEqual(
            [p.text for p in Document(a["output"]).paragraphs],
            ["测试技术标", "一、工单", "按工单办理。", "二、查询", "按原编号查询。"],
        )
        with ZipFile(a["output"]) as z:
            self.assertFalse(
                any(
                    p.startswith(("word/header", "word/footer", "word/media"))
                    for p in z.namelist()
                )
            )

    def test_length(self):
        self.plan["length"] = dict(mode="max", target=50000)
        self.run_cli("plan", data=self.plan)
        self.run_cli("save", "A", data="工单" + "字" * 49997)
        self.approve("A", "R1", "工单")
        self.run_cli("save", "B", data="查询")
        self.approve("B", "R2", "查询")
        self.assertEqual(self.run_cli("status")["total"], 50001)
        self.run_cli("export", fail=True)
        self.plan["length"] = dict(mode="about", target=50000)
        self.assertEqual(bid.validate(self.plan), (47500, 52500))

    def test_source_change(self):
        (self.src / "sample.txt").write_text("证据")
        key, rec = next(
            iter(self.run_cli("import", "proof", str(self.src))["added"].items())
        )
        self.plan["tasks"][0]["sources"] = [key]
        self.finish()
        (self.root / rec["text"]).write_text("更新")
        self.assertEqual(self.run_cli("status")["tasks"][0]["state"], "已过期")
        self.run_cli("retire", key)
        self.run_cli("export", fail=True)

    def test_builtin(self):
        self.assertFalse(self.run_cli("search", "幂等"))
        bid_sources.index(self.root, {}, True)
        self.assertTrue(
            any("Kafka" in r["file"] for r in self.run_cli("search", "幂等"))
        )

    @unittest.skipUnless(
        shutil.which("soffice") and sys.platform == "darwin",
        "本地预览需要 macOS 字体和 soffice",
    )
    def test_pages(self):
        self.plan["length"] = dict(mode="pages", pages=2, target=500)
        self.plan["word"] = dict(body_font="Songti SC", heading_font="Heiti SC")
        self.finish()
        self.assertEqual(self.run_cli("export")["pages"], 2)
        self.plan["length"]["pages"] = 1
        self.run_cli("plan", data=self.plan)
        self.assertIn("超出页数", self.run_cli("export", fail=True))
