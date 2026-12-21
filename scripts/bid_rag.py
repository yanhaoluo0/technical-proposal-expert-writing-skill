"""Project-local, versioned search and bounded evidence retrieval."""

import hashlib
import json
from pathlib import Path
import re
import unicodedata

import tantivy as tv

KNOWLEDGE = Path(__file__).resolve().parents[1] / "knowledge"
INDEX = "work/rag-v1"
Q, Occur = tv.Query, tv.Occur
ALIASES = (
    ("恢复时间目标", "rto"),
    ("恢复点目标", "rpo"),
    ("故障转移", "主备切换", "故障切换", "failover"),
    ("告警去重", "重复告警", "事件聚合", "重复上报"),
    ("告警风暴", "报警风暴", "告警抑制"),
    ("高可用", "high availability"),
    ("幂等", "重复提交", "重复受理"),
)


def normalized(s):
    return unicodedata.normalize("NFKC", s).casefold()


def tokens(text):
    # Split Latin/numeric identifiers even when adjacent to Chinese text.
    for word in re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+", normalized(text)):
        if len(word) > 1 and word[0] >= "\u3400":
            yield from (word[i : i + 2] for i in range(len(word) - 1))
        else:
            yield word


def signature(path):
    s = path.stat()
    return [s.st_size, s.st_mtime_ns, s.st_ino]


def fingerprint(data):
    return hashlib.sha256(data).hexdigest()


def chunk_prefix(key, role, revision):
    return fingerprint(json.dumps([key, role, revision]).encode())[:32]


def guard(project):
    return [signature(project / n) for n in ("sources/manifest.json", "project.json")]


def schema():
    b = tv.SchemaBuilder()
    for field in ("id", "source", "role"):
        b.add_text_field(field, tokenizer_name="raw", index_option="basic")
    for field in ("heading", "content"):
        b.add_text_field(field)
    b.add_bytes_field("data", stored=True)
    return b.build()


def index_path(project):
    p = project / INDEX
    if p.resolve() != p:
        raise ValueError("检索目录不允许符号链接")
    return p


def path_for(project, key, role):
    if role == "builtin":
        root = KNOWLEDGE
        p = root / key
    else:
        root = project / "work/text"
        p = root / (key + ".txt")
    if p.resolve() != p or not p.is_relative_to(root) or root.is_symlink():
        raise ValueError("拒绝非受管的工作文件")
    return p


def info(searcher, address):
    return json.loads(searcher.doc(address).get_first("data"))


def lookup(searcher, sch, key):
    hits = searcher.search(
        Q.term_query(sch, "id", key, "basic"), limit=1, count=False
    ).hits
    return info(searcher, hits[0][1]) if hits else None


def add(writer, key, data, source=None, role=None):
    doc = tv.Document()
    doc.add_text("id", key)
    if source:
        doc.add_text("source", source)
        doc.add_text("role", role)
        doc.add_text("heading", " ".join(tokens(data["file"] + " " + data["title"])))
        doc.add_text("content", " ".join(tokens(data["body"])))
    doc.add_bytes(
        "data", json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
    )
    writer.add_document(doc)


def split(raw):
    """Track exact UTF-8 byte ranges. Long lines overlap, ordinary lines do not."""
    offset = 0
    title = ""
    begin = 0
    line0 = 1
    length = 0
    for n, b in enumerate(raw.splitlines(keepends=True), 1):
        line = b.decode("utf8")
        heading = re.match(
            r"^(?:#{1,6}\s+|第[一二三四五六七八九十百\d]+[章节]\s*)(.+)", line
        )
        if length and (heading or length + len(line) > 900):
            yield title, line0, n - 1, begin, offset
            length = 0
        if heading:
            title = heading[1].strip()[:160]
        if len(line) > 900:
            pos = 0
            start = offset
            while True:
                end = start + len(line[pos : pos + 900].encode())
                yield title, n, n, start, end
                if pos + 900 >= len(line):
                    break
                start += len(line[pos : pos + 820].encode())
                pos += 820
        else:
            if not length:
                begin, line0 = offset, n
            length += len(line)
        offset += len(b)
    if length:
        yield title, line0, n, begin, offset


def rebuild(project, records, builtin):
    project = Path(project).resolve()
    before = guard(project)
    path = index_path(project)
    path.mkdir(exist_ok=True)
    idx = tv.Index(schema(), path=str(path))
    writer = idx.writer(heap_size=96_000_000, num_threads=2)
    try:
        idx.reload()
        old = lookup(idx.searcher(), idx.schema, "catalog") or {}
        previous = old.get("files", {})
        files = {}
        roots = [
            (k, r["role"], Path(r["original"]).name)
            for k, r in records.items()
            if r["active"] and "text" in r and r["role"] != "style"
        ]
        if builtin:
            roots.extend(
                (p.relative_to(KNOWLEDGE).as_posix(), "builtin", p.name)
                for p in sorted(KNOWLEDGE.rglob("*.md"))
                if p.name != "README.md"
                and not any(s.startswith(".") for s in p.relative_to(KNOWLEDGE).parts)
            )
        changed = 0
        for key, role, name in roots:
            p = path_for(project, key, role)
            stamp = signature(p)
            identity = [role, name, stamp]
            if previous.get(key, {}).get("identity") == identity:
                files[key] = previous[key]
                continue
            changed += 1
            if key in previous:
                writer.delete_documents_by_term("source", key)
            raw = p.read_bytes()
            if stamp != signature(p):
                raise ValueError(f"{key} 在建库时被修改，请重试")
            revision = fingerprint(raw)
            prefix = chunk_prefix(key, role, revision)
            count = 0
            for title, start, end, a, b in split(raw):
                text = raw[a:b].decode()
                if not text.strip():
                    continue
                cid = f"{prefix}.{count}"
                add(
                    writer,
                    cid,
                    dict(
                        id=cid,
                        source=key,
                        role=role,
                        file=name,
                        title=title,
                        start=start,
                        end=end,
                        byte_start=a,
                        byte_end=b,
                        revision=revision,
                        stamp=stamp,
                        body=text,
                    ),
                    key,
                    role,
                )
                count += 1
            files[key] = dict(identity=identity, count=count)
        removed = previous.keys() - files.keys()
        for key in removed:
            writer.delete_documents_by_term("source", key)
        if guard(project) != before:
            raise ValueError("建库时资料清单已改变，请重试")
        stats = dict(
            documents=len(files),
            chunks=sum(f["count"] for f in files.values()),
            changed=changed,
            removed=len(removed),
        )
        for key, data in [
            ("catalog", dict(files=files)),
            ("status", dict(guard=before, **stats)),
        ]:
            writer.delete_documents_by_term("id", key)
            add(writer, key, data)
        writer.commit()
    except BaseException:
        writer.rollback()
        raise
    finally:
        writer.wait_merging_threads()
    return stats


def phrase(sch, field, words):
    return (
        Q.term_query(sch, field, words[0])
        if len(words) == 1
        else Q.phrase_query(sch, field, words)
    )


def query(sch, terms, exact, role, source):
    if isinstance(terms, str):
        terms = [terms]
    terms = list(dict.fromkeys(normalized(t.strip()) for t in terms if t.strip()))
    if not terms or sum(map(len, terms)) > 512 or len(terms) > 32:
        raise ValueError("请提供 1–32 个检索词，合计不超过 512 字符")
    parts = []

    def include(q, boost):
        parts.append((Occur.Should, Q.boost_query(q, boost)))

    all_words = []
    for term in terms:
        words = list(tokens(term))
        if not words:
            continue
        all_words.extend(words)
        include(phrase(sch, "content", words), 3.0)
        include(phrase(sch, "heading", words), 4.0)
    if not parts:
        raise ValueError("查询需包含中文、拉丁字母或数字")
    if not exact:
        for word in dict.fromkeys(all_words):
            include(Q.term_query(sch, "content", word), 1.0)
            include(Q.term_query(sch, "heading", word), 1.4)
        for group in ALIASES:
            if any(
                (
                    alias in all_words
                    if alias.isascii() and " " not in alias
                    else alias in term
                )
                for alias in group
                for term in terms
            ):
                for other in group:
                    if other not in terms:
                        # RPO/RTO are equivalent terms. Other aliases are only related concepts.
                        weight = 3.0 if other in ("rpo", "rto") else 0.55
                        include(phrase(sch, "content", list(tokens(other))), weight)
    clauses = [(Occur.Must, Q.boolean_query(parts))]
    for name, value in (("role", role), ("source", source)):
        if value:
            clauses.append((Occur.Must, Q.term_query(sch, name, value, "basic")))
    return Q.boolean_query(clauses)


class Retrieval:
    """Reuse one read snapshot for a batch. Reopen after writing."""

    def __init__(self, project):
        self.root = Path(project).resolve()
        path = index_path(self.root)
        if not path.is_dir() or not tv.Index.exists(str(path)):
            raise ValueError("请先执行 bid index 建立新版检索索引")
        self.marker = path / "meta.json"
        self.snapshot = signature(self.marker)
        self.idx = tv.Index.open(str(path))
        self.idx.config_reader("Manual")
        self.reader = self.idx.searcher()
        self.schema = self.idx.schema
        self.stats = lookup(self.reader, self.schema, "status")
        self.check()

    def check(self):
        if (
            not self.stats
            or self.stats["guard"] != guard(self.root)
            or signature(self.marker) != self.snapshot
        ):
            raise ValueError("项目资料已更新，请运行 bid index 并重新打开检索会话")

    def verified(self, row, read=False):
        p = path_for(self.root, row["source"], row["role"])
        if not p.exists() or signature(p) != row["stamp"]:
            raise ValueError(f"{row['source']} 工作副本已变更，请执行 bid index")
        if read:
            with p.open("rb") as f:
                f.seek(row["byte_start"])
                actual = f.read(row["byte_end"] - row["byte_start"])
            if actual != row["body"].encode() or signature(p) != row["stamp"]:
                raise ValueError("索引与证据内容不一致，请重建索引")
        del row["stamp"]
        return row

    def search(
        self,
        terms,
        role=None,
        limit=6,
        *,
        source=None,
        exact=False,
        offset=0,
        mode="auto",
    ):
        if not 1 <= limit <= 100 or not 0 <= offset <= 1000:
            raise ValueError("limit 范围 1–100，offset 范围 0–1000")
        self.check()
        if (
            not exact
            and mode != "lexical"
            and (mode != "auto" or (self.root / "work/vectors.json").exists())
        ):
            if not hasattr(self, "dense"):
                if __package__:
                    from .bid_vectors import Dense
                else:
                    from bid_vectors import Dense
                self.dense = Dense(self)
            return self.dense.search(terms, role, source, limit, offset, mode)
        q = query(self.schema, terms, exact, role, source)
        hits = self.reader.search(q, limit=limit, offset=offset, count=False).hits
        rows = [
            dict(self.verified(info(self.reader, addr)), score=score)
            for score, addr in hits
        ]
        self.check()
        return rows

    def fetch(self, chunk_id, *, neighbors=1, role=None, source=None):
        self.check()
        if (
            not re.fullmatch(r"[0-9a-f]{32}\.\d{1,10}", chunk_id)
            or not 0 <= neighbors <= 8
        ):
            raise ValueError("请传入 search 返回的切片 ID，邻段数 0–8")
        row = lookup(self.reader, self.schema, chunk_id)
        if (
            not row
            or role
            and row["role"] != role
            or source
            and row["source"] != source
        ):
            raise ValueError("无此切片、版本已失效或不在所选来源内，请重新检索")
        row = self.verified(row, True)
        prefix, num = chunk_id.split(".")
        num = int(num)
        adjacent = []
        for n in range(max(0, num - neighbors), num + neighbors + 1):
            if n == num:
                continue
            other = lookup(self.reader, self.schema, f"{prefix}.{n}")
            if (
                other
                and other["source"] == row["source"]
                and other["revision"] == row["revision"]
            ):
                adjacent.append(self.verified(other, True))
        self.check()
        return dict(row, neighbors=adjacent)

    def for_task(self, context):
        """Fuse separate searches without allowing common terms to monopolize the context."""
        task = context["task"]
        queries = task.get("queries")
        if queries is None:
            queries = [task.get("focus") or task["title"]]
            queries.extend(
                req["text"]
                for req in context["requirements"].values()
                if req.get("text")
            )
            queries = [q[:128] for q in queries[:5]]
        if (
            not isinstance(queries, list)
            or len(queries) > 8
            or not all(isinstance(q, str) for q in queries)
        ):
            raise ValueError("queries 应为至多 8 个问题组成的列表")
        ranks = {}
        by_id = {}
        matched = {}
        for q in dict.fromkeys(queries):
            if not list(tokens(q)):
                continue
            for rank, h in enumerate(
                self.search(
                    q,
                    role=task.get("search_role"),
                    source=task.get("search_source"),
                    limit=12,
                    mode=task.get("search_mode", "auto"),
                ),
                1,
            ):
                key = h["id"]
                ranks[key] = ranks.get(key, 0) + 1 / (60 + rank)
                matched.setdefault(key, []).append(q)
                by_id[key] = h
        result = []
        counts = {}
        seen = set()
        for key in sorted(ranks, key=lambda k: (-ranks[k], k)):
            h = by_id[key]
            source = h["source"]
            if counts.get(source, 0) >= 2 or (h["role"], h["body"]) in seen:
                continue
            seen.add((h["role"], h["body"]))
            counts[source] = counts.get(source, 0) + 1
            result.append(
                dict(self.fetch(key, neighbors=0), queries=matched[key], rrf=ranks[key])
            )
            if len(result) >= 6:
                break
        return result
