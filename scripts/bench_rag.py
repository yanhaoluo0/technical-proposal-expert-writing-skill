"""Reproducible local retrieval benchmark. The corpus contains no user data."""

import argparse
import json
import math
import platform
import random
from pathlib import Path
import subprocess
import sys
import time
import tempfile

import bid_rag

TOPICS = [
    ("工单受理", "业务请求号", "重复提交", "核实原事务结果"),
    ("故障恢复", "主备切换", "恢复时间目标", "核对日志位置"),
    ("设备告警", "事件聚合", "重复上报", "滑动时间窗口"),
    ("数据汇聚", "断点续传", "传输进度", "校验文件摘要"),
    ("报表导出", "异步任务", "分页查询", "记录统计口径"),
    ("实时采集", "乱序数据", "时间戳", "处理迟到事件"),
    ("资源管理", "调度策略", "节点容量", "调整任务优先级"),
    ("质量检查", "字段校验", "异常数据", "记录来源位置"),
    ("服务管理", "服务降级", "健康检查", "分批恢复流量"),
    ("接口设计", "调用超时", "幂等", "校验响应编号"),
]
SEGMENTS = [
    "演练记录分别列出发现时间、业务恢复时间和结果核对完成时间。各环节按同一时钟基准记录，避免把进程启动当作业务恢复。",
    "对于跨部门业务，由受理方负责记录原始事项，处置方反馈办理进度，双方依据业务标识复核最终结果。",
    "统计区间按自然月划分。若发生多次重叠的业务中断，则按合并区间计算时长，同时保留明细供复核。",
    "验收人员依据原始请求和处理记录逐条比对，异常项进入核查清单，未完成事项保留原因、责任人及复核日期。",
    "测试数据覆盖正常操作、输入缺失和网络中断等场景，记录处理结果、恢复状态以及实际资源消耗。按需增加样本并复测。",
    "在预定维护时段内安排业务验证，维护完成后由使用人员复核，确认历史数据和新增数据均可查询。",
]


def prepare(root, count):
    rng = random.Random(42)
    records = {}
    (root / "work/text").mkdir(parents=True)
    (root / "sources").mkdir()
    (root / "project.json").write_text(
        json.dumps(dict(kind="technical-proposal", version=1, builtin=False))
    )
    for d in ("sources/snapshots", "state", "review", "chapters", "output"):
        (root / d).mkdir()
    for n in range(count // 100):
        key = f"d{n:06}"
        rel = f"work/text/{key}.txt"
        records[key] = dict(
            active=True,
            role=("tender", "proof", "reference")[n % 3],
            original=key + ".md",
            text=rel,
        )
        with (root / rel).open("w", encoding="utf8") as f:
            for j in range(100):
                k = n * 100 + j
                a, b, c, e = rng.choice(TOPICS)
                f.write(
                    f"## 第{j + 1}节 {a}技术设计\n本项目条款 req{k:07} 涉及{b}和{c}，需{e}。区域{rng.randrange(1000)}，设备编号 dev{rng.randrange(10000)}。"
                )
                f.write("".join(rng.sample(SEGMENTS, rng.randint(2, 6))) + "\n")
    (root / "sources/manifest.json").write_text(json.dumps(records))
    print("Corpus ready", flush=True)
    return records


def sizes(path):
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def timing(samples):
    s = sorted(samples)
    return {
        k: round(s[math.ceil(len(s) * q) - 1], 3)
        for k, q in [("p50", 0.5), ("p95", 0.95), ("p99", 0.99), ("max", 1)]
    } | {"n": len(s)}


def run(root, count, repeats):
    reader = bid_rag.Retrieval(root)
    assert reader.stats["chunks"] == count, reader.stats
    rng = random.Random(618)
    samples = {
        k: [] for k in ("common", "phrase", "identifier", "filter", "miss", "multi")
    }
    ids = []
    correct = 0
    for i in range(-30, repeats):
        k = rng.randrange(count)
        a, b, c, e = rng.choice(TOPICS)
        kind = list(samples)[i % len(samples)]
        terms, role = {
            "common": ([rng.choice(["项目", "记录", "业务", "处理", "验收"])], None),
            "phrase": ([e], None),
            "identifier": ([f"req{k:07}"], None),
            "filter": ([b], "tender"),
            "miss": ([f"absent{k:07}"], None),
            "multi": ([a, b, c], None),
        }[kind]
        t = time.perf_counter()
        hits = reader.search(terms, limit=10, role=role, mode="lexical")
        elapsed = (time.perf_counter() - t) * 1000
        if i < 0:
            continue
        samples[kind].append(elapsed)
        if kind == "miss":
            assert not hits
        else:
            assert hits
            if role:
                assert all(h["role"] == role for h in hits)
            if kind == "identifier":
                assert terms[0] in hits[0]["body"]
                correct += 1

    # Select independent random non-boundary passages. No ID generation time in fetch.
    for _ in range(repeats + 20):
        k = rng.randrange(count // 100) * 100 + rng.randrange(1, 99)
        ids.append(reader.search(f"req{k:07}", limit=1, mode="lexical")[0]["id"])
    fetch = []
    docs = set()
    for i in range(-20, repeats):
        cid = ids[i + 20]
        t = time.perf_counter()
        hit = reader.fetch(cid, neighbors=1)
        elapsed = (time.perf_counter() - t) * 1000
        assert hit["id"] == cid and len(hit["neighbors"]) == 2
        if i >= 0:
            docs.add(hit["source"])
        if i >= 0:
            fetch.append(elapsed)
    cold = {}
    for cmd in (
        ["search", "主备切换", "--limit", "10", "--mode", "lexical"],
        ["fetch", ids[0]],
    ):
        times = []
        for i in range(30):
            t = time.perf_counter()
            subprocess.run(
                [sys.executable, Path(__file__).with_name("bid.py"), root, *cmd],
                check=True,
                stdout=subprocess.DEVNULL,
            )
            times.append(1000 * (time.perf_counter() - t))
        cold[cmd[0]] = timing(times)
    return dict(
        documents=reader.stats["documents"],
        chunks=count,
        platform=platform.platform(),
        python=platform.python_version(),
        tantivy=bid_rag.tv.__version__,
        text_bytes=sizes(root / "work/text"),
        index_bytes=sizes(root / bid_rag.INDEX),
        search_ms=timing(sum(samples.values(), [])),
        fetch_ms=timing(fetch),
        search_by_kind_ms={k: timing(v) for k, v in samples.items()},
        cli_process_ms=cold,
        identifier_top1_hits=correct,
        fetch_distinct_documents=len(docs),
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--chunks", type=int, default=1000000)
    p.add_argument("--requests", type=int, default=600)
    p.add_argument("--report", type=Path)
    p.add_argument("--keep", type=Path)
    p.add_argument("--reuse", type=Path)
    args = p.parse_args()
    if args.chunks < 100 or args.chunks % 100 or args.requests < 60:
        p.error("chunks 应为 100 的正整数倍，requests 至少 60")
    with tempfile.TemporaryDirectory() as tmp:
        root = args.reuse or args.keep or Path(tmp) / "bench.bid"
        if not args.reuse:
            root.mkdir()
            t = time.perf_counter()
            records = prepare(root, args.chunks)
            generated = time.perf_counter() - t
            t = time.perf_counter()
            print(bid_rag.rebuild(root, records, False), flush=True)
            built = time.perf_counter() - t
            print("Build seconds", built, flush=True)
        result = run(root, args.chunks, args.requests)
        if not args.reuse:
            result.update(
                generate_seconds=round(generated, 2), index_seconds=round(built, 2)
            )
        result["pass"] = (
            result["search_ms"]["p95"] <= 500 and result["fetch_ms"]["p95"] <= 100
        )
        output = json.dumps(result, ensure_ascii=False, indent=2)
        print(output)
        if args.report:
            with args.report.open("x", encoding="utf8") as f:
                f.write(output + "\n")
        if not result["pass"]:
            sys.exit(1)


if __name__ == "__main__":
    main()
