"""Run offline with BID_MODELS pointing to the verified local model pack."""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import bid_vectors as v
import bid_rag as rag


class SemanticTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root / "work/text").mkdir(parents=True)
        (self.root / "sources").mkdir()
        (self.root / "project.json").write_text("{}")
        self.manifest = self.root / "sources/manifest.json"
        self.records = {}
        for key, role, body in [
            ("a", "proof", "磁盘空间不足时如何扩容？"),
            ("b", "reference", "同一请求号重复提交时返回原始工单编号。"),
            ("c", "tender", "主备切换后先核对原提交状态。"),
            ("d", "reference", "性能测试涵盖压力和负载。"),
        ]:
            rel = f"work/text/{key}.txt"
            (self.root / rel).write_text(body, encoding="utf8")
            self.records[key] = dict(
                active=True, role=role, original=key + ".md", text=rel
            )
        self.refresh()
        self.pack = os.environ.get("BID_MODELS")

    def refresh(self):
        self.manifest.write_text(json.dumps(self.records))
        rag.rebuild(self.root, self.records, False)
        self.reader = rag.Retrieval(self.root)

    def test_missing(self):
        with self.assertRaises(ValueError):
            self.reader.search("性能测试", mode="quality")
        with self.assertRaises(ValueError):
            v.build(self.reader, self.root)
        self.assertTrue(self.reader.search("性能测试"))

    def test_mechanics(self):
        class Model:
            dim = 2

            def __init__(self, root, name):
                self.name = name

            def embed(self, texts, query=False):
                return v.np.array(
                    [[1, 0] if "工单" in text else [0, 1] for text in texts], dtype="f"
                )

        with patch.object(v, "Model", Model):
            result = v.build(self.reader, self.root, profile="hybrid")
            self.assertEqual(result["chunks"], 4)
            h = self.reader.search("工单", mode="dense", limit=1)[0]
            self.assertEqual(h["source"], "b")
            self.assertEqual(self.reader.search("工单", role="proof", source="b"), [])
            with patch.object(Model, "embed", side_effect=ValueError("中断")):
                with self.assertRaises(ValueError):
                    v.build(self.reader, self.root, encoder=v.STATIC, profile="hybrid")
            self.assertEqual(self.reader.search("工单", limit=1)[0]["id"], h["id"])
            self.records["b"]["active"] = False
            self.refresh()
            with self.assertRaises(ValueError):
                self.reader.search("工单")
            self.assertEqual(
                v.build(self.reader, self.root, profile="hybrid")["reused"], 3
            )
            self.assertEqual(self.reader.search("工单", source="b"), [])
            self.assertEqual(self.reader.search("工单", mode="lexical"), [])

    @unittest.skipUnless(os.environ.get("BID_MODELS"), "请指定本地模型包 BID_MODELS")
    def test_offline_models(self):
        with patch(
            "socket.socket.connect", side_effect=AssertionError("离线测试禁止连接")
        ):
            for encoder in (v.STATIC, v.BGE):
                v.build(self.reader, self.pack, encoder, "quality")
                self.reader = rag.Retrieval(self.root)
                for mode in ("hybrid", "fast", "quality", "dense"):
                    hits = self.reader.search(
                        "重复提交工单", role="reference", mode=mode
                    )
                    self.assertEqual(hits[0]["source"], "b")
                    self.assertEqual(len(hits), 2)
                    if mode in ("fast", "quality"):
                        self.assertIn("rerank", hits[0])
                context = dict(
                    task=dict(
                        title="工单", queries=["重复提交"], search_role="reference"
                    ),
                    requirements={},
                )
                self.assertTrue(
                    all(h["role"] == "reference" for h in self.reader.for_task(context))
                )
                self.assertFalse(self.reader.search("absent12345"))
                self.assertFalse(self.reader.search("完全无关查询", exact=True))
                self.assertIn("rerank", self.reader.search("工单")[0])
