import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import bid_rag
import bid
import bid_sources


class RetrievalTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "sources").mkdir()
        (self.root / "work/text").mkdir(parents=True)
        (self.root / "review").mkdir()
        (self.root / "project.json").write_text("{}")
        self.manifest = self.root / "sources/manifest.json"
        self.manifest.write_text("{}")
        self.records = {}

    def put(self, key, text, role="reference"):
        rel = f"work/text/{key}.txt"
        path = self.root / rel
        path.write_bytes(text.encode())
        self.records[key] = dict(
            original=f"/private/secret/{key}.md", text=rel, role=role, active=True
        )
        self.manifest.write_text(json.dumps(self.records))
        return path

    def build(self):
        return bid_rag.rebuild(self.root, self.records, False)

    def test_roundtrip(self):
        p = self.put(
            "a",
            "# 前文\r\n条件A\r\n## 受理\r\n"
            + "甲" * 880
            + "工单重试"
            + "乙" * 1100
            + "\r\n## 下文\r\n判据",
        )
        self.build()
        api = bid_rag.Retrieval(self.root)
        result = api.search("工单重试", exact=True)
        self.assertTrue(result)
        h = api.fetch(result[0]["id"])
        self.assertNotIn("/private/secret", str(h))
        self.assertEqual(len(h["neighbors"]), 2)
        for item in [h] + h["neighbors"]:
            self.assertEqual(
                p.read_bytes()[item["byte_start"] : item["byte_end"]],
                item["body"].encode(),
            )
        self.assertEqual(h["start"], 4)
        for key in ["../foo", "catalog", "status", "A" * 1024]:
            with self.assertRaises(ValueError):
                api.fetch(key)
        with self.assertRaises(ValueError):
            api.fetch(h["id"], role="proof")

    def test_lexical(self):
        self.put("a", "## 可靠性\n恢复时间目标为十分钟，设备业务编号 D89。", "tender")
        self.put("b", "## 历史记录\nRTO 为五分钟。", "reference")
        self.put("c", "## 事件聚合\n对相同设备重复上报的事项采用时间窗口。")
        self.build()
        api = bid_rag.Retrieval(self.root)
        self.assertEqual(api.search("ｄ８９")[0]["source"], "a")
        self.assertEqual(api.search("RTO", role="tender")[0]["source"], "a")
        self.assertEqual(api.search("RTO", exact=True)[0]["source"], "b")
        self.assertFalse(api.search("RTO", exact=True, role="tender"))
        self.assertEqual(api.search("告警去重")[0]["source"], "c")
        self.assertFalse(api.search("重复上报", source="b"))
        self.assertFalse(api.search("nosuchterm"))
        self.assertEqual(len(api.search("RTO", limit=1, offset=1)), 1)
        with self.assertRaises(ValueError):
            api.search("X" * 513)

    def test_incremental_and_retire(self):
        path = self.put("a", "业务系统提交")
        self.put("b", "备用查询记录")
        self.assertEqual(self.build()["changed"], 2)
        api = bid_rag.Retrieval(self.root)
        key = api.search("业务系统")[0]["id"]
        other = api.search("备用查询")[0]["id"]
        self.assertEqual(self.build()["changed"], 0)
        path.write_text("新的工单")
        with self.assertRaises(ValueError):
            api.fetch(key)
        self.assertEqual(self.build()["changed"], 1)
        api = bid_rag.Retrieval(self.root)
        self.assertEqual(api.fetch(other)["body"], "备用查询记录")
        with self.assertRaises(ValueError):
            api.fetch(key)
        self.records["b"]["active"] = False
        self.manifest.write_text(json.dumps(self.records))
        with self.assertRaises(ValueError):
            api.search("备用查询")
        self.assertEqual(self.build()["removed"], 1)
        with self.assertRaises(ValueError):
            bid_sources.fetch(self.root, other)
        self.assertFalse(bid_sources.search(self.root, ["备用查询"]))

    def test_failed_rebuild(self):
        p = self.put("a", "原文")
        self.build()
        self.put("b", "新增")
        with patch.object(bid_rag, "split", side_effect=RuntimeError("interrupted")):
            with self.assertRaises(RuntimeError):
                self.build()
        with self.assertRaises(ValueError):
            bid_rag.Retrieval(self.root)
        self.build()
        self.assertEqual(len(bid_sources.search(self.root, ["原文"])), 1)
        self.assertEqual(p.read_text(), "原文")

    def test_real_cards_top_three(self):
        bid_rag.rebuild(self.root, {}, True)
        api = bid_rag.Retrieval(self.root)
        for question, filename in [
            ("恢复点目标", "高可用集群"),
            ("幂等投递", "Kafka"),
            ("网络分区", "Redis-Cluster"),
            ("消息过期", "MQTT"),
            ("写入延迟", "高可用集群"),
            ("主观下线", "Sentinel"),
            ("边缘自治", "OpenYurt"),
            ("会话过期", "Device-Shadow"),
            ("Topic Alias", "MQTT"),
            ("滑动窗口", "Flink"),
        ]:
            with self.subTest(question=question):
                hits = api.search(question, limit=3)
                self.assertTrue(any(filename in h["file"] for h in hits), hits)
                for hit in hits:
                    self.assertEqual(api.fetch(hit["id"])["body"], hit["body"])

    def test_task_evidence(self):
        p = self.put("a", "工单请求已提交。")
        self.build()
        t = dict(
            id="A",
            title="一、受理",
            weight=1,
            requirements=["R"],
            sources=["a"],
            require_citations=True,
        )
        plan = dict(
            title="测试",
            basis_confirmed=True,
            tasks=[t],
            length=dict(target=10, mode="max"),
            requirements={"R": {"text": "工单请求", "origin": "条款"}},
        )
        item = bid.inspect(self.root, plan, self.records)[0][0]
        self.assertIn("缺少经 fetch 核对的证据", item["issues"])
        hits = bid_rag.Retrieval(self.root).for_task(item["context"])
        t["citations"] = [dict(id=hits[0]["id"], quote="伪造句", claim="已提交")]
        item = bid.inspect(self.root, plan, self.records)[0][0]
        self.assertTrue(any("引文不符" in e for e in item["issues"]))
        t["citations"][0]["quote"] = "请求已提交"
        item = bid.inspect(self.root, plan, self.records)[0][0]
        self.assertEqual(item["issues"], ["缺正文"])
        p.write_text("工单已撤回")
        item = bid.inspect(self.root, plan, self.records)[0][0]
        self.assertTrue(any("证据无法核验" in e for e in item["issues"]))
