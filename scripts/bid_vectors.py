"""Offline semantic retrieval. No model hub, remote inference or executable model code."""

import bisect
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

import numpy as np
from tokenizers import Tokenizer

if __package__:
    from . import bid_rag as rag
else:
    import bid_rag as rag

STATIC = "potion-multilingual-128M"
BGE = "bge-small-zh-v1.5"
FAST = "mmarco-mMiniLMv2-L12-H384-v1"
QUALITY = "bge-reranker-base"
# Public model artifacts pinned to a revision and verified before use.
MODELS = {
    STATIC: (
        "minishlab",
        "73908c3438cf03b6a01bcb9611d62b23d0726f08",
        "19f1909063da3cfe3bd83a782381f040dccea475f4816de11116444a73e1b6a1",
        "model.safetensors",
        "14b5eb39cb4ce5666da8ad1f3dc6be4346e9b2d601c073302fa0a31bf7943397",
    ),
    BGE: (
        "Xenova",
        "75c43b069aac4d136ba6bc1122f995fedcfd2781",
        "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26",
        "onnx/model_quantized.onnx",
        "15b717c382bcb518ba457b93ea6850ede7f4f1cd8937454aa06972366cd19bcc",
    ),
    FAST: (
        "cross-encoder",
        "1427fd652930e4ba29e8149678df786c240d8825",
        "62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626",
        "onnx/model_qint8_arm64.onnx",
        "1825907d6c1a9001ff78124780bbde20a614a8c3df3b63409cf3c72c6fe5c8b4",
    ),
    QUALITY: (
        "Xenova",
        "280bcc27a84e0b898c251e06fddb25171bd9b101",
        "48564c5c7d3fa64d85d95e65414a542385f88b0f128fd8d4163fd7a57f2be05c",
        "onnx/model_quantized.onnx",
        "dd98f3e67837d23210a6b7550c08cced4f61845b940ac45be3565840a10f3244",
    ),
}


def checksum(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def files(root, name):
    _, _, tok, model, weight = MODELS[name]
    base = Path(root) / name
    result = []
    for filename, expected in [("tokenizer.json", tok), (Path(model).name, weight)]:
        path = base / filename
        if not path.is_file() or checksum(path) != expected:
            raise ValueError(f"本地模型文件缺失或摘要不符 {path}，请检查离线模型包")
        result.append(str(path))
    return result


def normalize(x):
    return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-12)


class Model:
    def __init__(self, root, name):
        tokenizer, path = files(root, name)
        self.name = name
        self.tokenizer = Tokenizer.from_file(tokenizer)
        if name == STATIC:
            from safetensors.numpy import load_file

            self.weights = load_file(path)["embeddings"]
            self.dim = self.weights.shape[1]
        else:
            import onnxruntime as ort

            opts = ort.SessionOptions()
            opts.intra_op_num_threads = min(4, os.cpu_count() or 1)
            opts.inter_op_num_threads = 1
            opts.log_severity_level = 3
            opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
            self.session = ort.InferenceSession(
                path, sess_options=opts, providers=["CPUExecutionProvider"]
            )
            self.tokenizer.enable_padding(pad_id=0 if name == BGE else 1)
            self.tokenizer.enable_truncation(max_length=512)
            self.dim = 512

    def forward(self, inputs):
        rows = self.tokenizer.encode_batch(inputs)
        fields = {
            "input_ids": "ids",
            "attention_mask": "attention_mask",
            "token_type_ids": "type_ids",
        }
        feed = {
            f.name: np.array(
                [getattr(row, fields[f.name]) for row in rows], dtype=np.int64
            )
            for f in self.session.get_inputs()
        }
        return self.session.run(None, feed)[0]

    def embed(self, texts, query=False):
        if self.name == STATIC:
            rows = self.tokenizer.encode_batch_fast(texts, add_special_tokens=False)
            vecs = [
                self.weights[r.ids].mean(axis=0)
                if r.ids
                else np.zeros(self.dim, dtype="f")
                for r in rows
            ]
            return normalize(np.stack(vecs))
        if query:
            texts = ["为这个句子生成表示以用于检索相关文章：" + s for s in texts]
        return normalize(self.forward(texts)[:, 0, :])


def vector_path(work, meta):
    if not re.fullmatch(r"vectors-[a-f0-9]{32}\.npy", meta["matrix"]):
        raise ValueError("非法向量文件名")
    p = work / meta["matrix"]
    if p.is_symlink():
        raise ValueError("向量文件不能使用符号链接")
    return p


def build(reader, models, encoder=BGE, profile="quality"):
    """Build flat cosine index in role/source order, publish metadata last."""
    if encoder not in (STATIC, BGE) or profile not in ("fast", "quality", "hybrid"):
        raise ValueError("未知向量配置")
    if profile != "hybrid":
        files(models, FAST if profile == "fast" else QUALITY)
    engine = Model(models, encoder)
    count = reader.stats["chunks"]
    if not count:
        raise ValueError("索引为空，请先导入资料")
    work = reader.root / "work"
    meta = work / "vectors.json"
    previous = json.loads(meta.read_text()) if meta.exists() else None
    old = vector_path(work, previous) if previous else None
    reuse = {}
    if (
        old
        and old.is_file()
        and previous.get("encoder") == encoder
        and previous.get("revision") == MODELS[encoder][1]
    ):
        cached = np.load(old, mmap_mode="r", allow_pickle=False)
        reuse = {e["prefix"]: e for e in previous["entries"]}
    catalog = rag.lookup(reader.reader, reader.schema, "catalog")["files"]
    target = work / f"vectors-{uuid.uuid4().hex}.npy"
    temp = target.with_suffix(".json")
    try:
        matrix = np.lib.format.open_memmap(
            target, mode="w+", dtype=np.float32, shape=(count, engine.dim)
        )
        entries = []
        start = 0
        reused = 0
        for key, doc in sorted(
            catalog.items(), key=lambda item: (item[1]["identity"][0], item[0])
        ):
            role, _, stamp = doc["identity"]
            path = rag.path_for(reader.root, key, role)
            raw = path.read_bytes()
            if rag.signature(path) != stamp:
                raise ValueError("工作副本变更，请先 index")
            prefix = rag.chunk_prefix(key, role, rag.fingerprint(raw))
            stop = start + doc["count"]
            if stop == start:
                continue
            if prefix in reuse and reuse[prefix]["count"] == doc["count"]:
                left = reuse[prefix]["start"]
                matrix[start:stop] = cached[left : left + doc["count"]]
                reused += doc["count"]
            else:
                texts = []
                for title, _, _, a, b in rag.split(raw):
                    body = raw[a:b].decode()
                    if body.strip():
                        texts.append((title + "\n" if title else "") + body)
                if len(texts) != doc["count"]:
                    raise ValueError("切片版本不一致，请重建索引")
                step = 128 if encoder == STATIC else 12
                for pos in range(0, len(texts), step):
                    batch = texts[pos : pos + step]
                    matrix[start + pos : start + pos + len(batch)] = engine.embed(batch)
            entries.append(
                dict(
                    source=key,
                    role=role,
                    start=start,
                    count=doc["count"],
                    prefix=prefix,
                )
            )
            start = stop
        if start != count:
            raise ValueError("向量数量不符")
        matrix.flush()
        del matrix
        if reuse:
            del cached
        reader.check()
        data = dict(
            encoder=encoder,
            revision=MODELS[encoder][1],
            profile=profile,
            models=str(Path(models).resolve()),
            matrix=target.name,
            snapshot=reader.snapshot,
            entries=entries,
            count=count,
        )
        temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
        temp.replace(meta)
    except BaseException:
        target.unlink(missing_ok=True)
        temp.unlink(missing_ok=True)
        raise
    if old and old != target:
        try:
            old.unlink(missing_ok=True)
        except OSError:
            pass
    return dict(
        encoder=encoder,
        profile=profile,
        chunks=count,
        reused=reused,
        bytes=target.stat().st_size,
    )


class Dense:
    def __init__(self, reader):
        self.reader = reader
        self.meta = reader.root / "work/vectors.json"
        if not self.meta.is_file():
            raise ValueError(
                "本项目尚未启用向量索引，请先执行 vectors --models 本地目录"
            )
        self.stamp = rag.signature(self.meta)
        conf = json.loads(self.meta.read_text(encoding="utf8"))
        if reader.snapshot != conf["snapshot"]:
            raise ValueError("向量索引已过期，请执行 vectors 更新")
        self.profile = conf["profile"]
        self.root = Path(os.environ.get("BID_MODELS") or conf["models"])
        self.engine = Model(self.root, conf["encoder"])
        self.matrix = np.load(
            vector_path(self.meta.parent, conf), mmap_mode="r", allow_pickle=False
        )
        if conf["revision"] != MODELS[self.engine.name][1] or self.matrix.shape != (
            reader.stats["chunks"],
            self.engine.dim,
        ):
            raise ValueError("向量版本或维度不匹配，请重建")
        self.entries = conf["entries"]
        self.starts = [e["start"] for e in self.entries]
        self.ranges = {}
        for e in self.entries:
            lo, hi = e["start"], e["start"] + e["count"]
            for key in (
                (e["role"], None),
                (e["role"], e["source"]),
                (None, e["source"]),
            ):
                self.ranges[key] = (self.ranges.get(key, (lo, hi))[0], hi)
        self.ranges[None, None] = (0, len(self.matrix))
        self.rerankers = {}

    def nearest(self, text, role, source, n):
        lo, hi = self.ranges.get((role, source), (0, 0))
        if lo == hi:
            return []
        vector = self.engine.embed([text], query=True)[0]
        scores = self.matrix[lo:hi] @ vector
        k = min(n, len(scores))
        idx = np.argpartition(scores, -k)[-k:]
        hits = []
        for i in idx[np.argsort(-scores[idx])]:
            pos = int(i) + lo
            doc = self.entries[bisect.bisect_right(self.starts, pos) - 1]
            key = f"{doc['prefix']}.{pos - doc['start']}"
            hits.append((key, float(scores[i])))
        return hits

    def rerank(self, text, rows, mode):
        name = FAST if mode == "fast" else QUALITY
        if name not in self.rerankers:
            self.rerankers[name] = Model(self.root, name)
        model = self.rerankers[name]
        model.tokenizer.enable_truncation(max_length=160 if name == FAST else 512)
        pairs = [(text, h["body"]) for h in rows]
        logits = []
        for i in range(0, len(rows), 8):
            logits.extend(model.forward(pairs[i : i + 8]).reshape(-1).tolist())
        for row, score in zip(rows, logits):
            row["rerank"] = score
        # Use rank fusion instead of mixing incomparable BM25 and logit scales.
        for rank, i in enumerate(sorted(range(len(rows)), key=lambda j: -logits[j])):
            rows[i]["score"] = 0.7 / (5 + rank) + 0.3 / (5 + i)
        rows.sort(key=lambda h: -h["score"])

    def search(self, terms, role, source, limit, offset, mode):
        if rag.signature(self.meta) != self.stamp:
            raise ValueError("向量索引已更新，请重新打开会话")
        if mode == "auto":
            mode = self.profile
        if mode not in ("hybrid", "quality", "fast", "dense"):
            raise ValueError("未知检索模式")
        terms = [terms] if isinstance(terms, str) else list(terms)
        text = " ".join(terms).strip()
        if (
            not text
            or not any(rag.tokens(text))
            or len(text) > 512
            or len(terms) > 32
            or limit + offset > 100
        ):
            raise ValueError("混合查询长度 1–512，最多 32 个词，分页上限 100")
        n = max(40, limit + offset)
        lex = (
            []
            if mode == "dense"
            else self.reader.search(terms, role, n, source=source, mode="lexical")
        )
        if mode != "dense" and re.fullmatch(r"(?i)[a-z]+[-_]?\d{4,}", text):
            return [
                dict(row, route="identifier") for row in lex[offset : offset + limit]
            ]
        dense = self.nearest(text, role, source, n)
        rows = {}
        scores = {}
        for i, h in enumerate(lex):
            key = h["id"]
            h["bm25"] = h["score"]
            rows[key] = h
            scores[key] = 1 / (20 + i)
        similarities = {}
        for i, (key, cosine) in enumerate(dense):
            similarities[key] = cosine
            scores[key] = scores.get(key, 0) + 1 / (20 + i)
        size = max(
            limit + offset, 12 if mode == "fast" else 20 if mode == "quality" else 0
        )
        ordered = sorted(scores, key=lambda k: -scores[k])[:size]
        results = []
        for key in ordered:
            row = rows.get(key)
            if row is None:
                row = self.reader.fetch(key, neighbors=0, role=role, source=source)
                row.pop("neighbors")
            results.append(
                dict(
                    row,
                    route=mode,
                    cosine=similarities.get(key),
                    fusion=scores[key],
                    score=scores[key],
                )
            )
        if results and mode in ("quality", "fast"):
            self.rerank(text, results, mode)
        self.reader.check()
        return results[offset : offset + limit]
