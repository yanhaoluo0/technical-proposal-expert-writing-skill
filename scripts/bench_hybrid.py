"""Offline, single-process comparisons. Use only the synthetic corpus or shipped example cards."""

import argparse
import json
from pathlib import Path
import random
import time

from bid_rag import Retrieval
from bench_rag import timing, TOPICS


def evaluate(reader, mode, questions, field):
    ranks = []
    elapsed = []
    top = []
    precision = []
    for q, expected in questions:
        start = time.perf_counter()
        hits = reader.search(q, mode=mode, limit=10)
        elapsed.append((time.perf_counter() - start) * 1000)
        rank = next((n for n, h in enumerate(hits, 1) if expected in h[field]), 0)
        top.append(hits[0][field] if hits else None)
        precision.append(sum(expected in h[field] for h in hits) / 10)
        ranks.append(rank)
    return {
        "hit@" + str(k): round(sum(0 < r <= k for r in ranks) / len(ranks), 4)
        for k in (1, 3, 10)
    } | {
        "mrr@10": round(sum(1 / r if r else 0 for r in ranks) / len(ranks), 4),
        "precision@10": round(sum(precision) / len(precision), 4),
        "ranks": ranks,
        "top1": top,
        "elapsed_ms": timing(elapsed),
    }


def bench(reader, mode, n):
    rng = random.Random(618)
    samples = {
        k: [] for k in ("common", "phrase", "identifier", "filter", "miss", "multi")
    }
    identifiers = 0
    for i in range(-12, n):
        k = rng.randrange(1000000)
        a, b, c, e = rng.choice(TOPICS)
        kind = list(samples)[i % 6]
        query, role = {
            "common": ([rng.choice(["项目", "记录", "业务", "处理", "验收"])], None),
            "phrase": ([e], None),
            "identifier": ([f"req{k:07}"], None),
            "filter": ([b], "tender"),
            "miss": ([f"absent{k:07}"], None),
            "multi": ([a, b, c], None),
        }[kind]
        t = time.perf_counter()
        hits = reader.search(query, limit=10, role=role, mode=mode)
        ms = 1000 * (time.perf_counter() - t)
        if i < 0:
            continue
        samples[kind].append(ms)
        if kind == "miss":
            assert not hits
        else:
            assert hits and all(not role or role == h["role"] for h in hits)
            if kind == "identifier":
                assert query[0] in hits[0]["body"]
                identifiers += 1
        if (i + 1) % 60 == 0:
            print(mode, i + 1, flush=True)
    full = [t for k, s in samples.items() if k not in ("identifier", "miss") for t in s]
    return dict(
        search=timing(sum(samples.values(), [])),
        non_identifier=timing(full),
        by_kind={k: timing(s) for k, s in samples.items()},
        identifier_top1_hits=identifiers,
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--cards", type=Path)
    p.add_argument("--field", default="file", choices=["file", "title"])
    p.add_argument("--report", type=Path, required=True)
    modes = ["lexical", "hybrid", "fast", "quality"]
    p.add_argument("--modes", nargs="+", choices=[*modes, "dense"])
    p.add_argument("--requests", type=int, default=120)
    a = p.parse_args()
    if a.cards:
        modes.insert(1, "dense")
    elif "dense" in (a.modes or []):
        p.error("纯向量检索不保证编号精确匹配和空结果，请用 --cards 评测 dense")
    reader = Retrieval(a.root)
    config = json.loads((a.root / "work/vectors.json").read_text())
    result = dict(
        encoder=config["encoder"],
        documents=reader.stats["documents"],
        chunks=reader.stats["chunks"],
    )
    if a.cards:
        questions = json.loads(a.cards.read_text(encoding="utf8"))
        result["questions"] = questions
        result["field"] = a.field
    else:
        if result["chunks"] != 1000000 or a.requests < 60 or a.requests % 6:
            p.error("需要 100 万切片的 bench_rag 合成库，测试次数为 6 的倍数且至少 60")
        rng = random.Random(618)
        samples = []
        for i in range(-20, 1200):
            k = rng.randrange(10000) * 100 + rng.randrange(1, 99)
            key = reader.search(f"req{k:07}", limit=1, mode="lexical")[0]["id"]
            start = time.perf_counter()
            h = reader.fetch(key)
            if i >= 0:
                samples.append(1000 * (time.perf_counter() - start))
            assert len(h["neighbors"]) == 2
        result["fetch"] = timing(samples)
    for mode in a.modes or modes:
        metrics = (
            evaluate(reader, mode, questions, a.field)
            if a.cards
            else bench(reader, mode, a.requests)
        )
        result[mode] = metrics
        print(
            mode,
            {k: v for k, v in metrics.items() if k not in ("ranks", "top1", "by_kind")},
            flush=True,
        )
        a.report.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )


if __name__ == "__main__":
    main()
