"""技术标项目 CLI。Skill 负责语义分析和独立评审，CLI 管理可验证状态。"""

import argparse
import hashlib
import io
import json
import os
import platform
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import uuid

import bid_rag
import bid_sources as sources
from bid_word import blocks, build

PLAN = "state/plan.json"
MANIFEST = "sources/manifest.json"


def load(path):
    return json.loads(path.read_text(encoding="utf8"))


def store(path, data):
    tmp = path.with_name(uuid.uuid4().hex + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(path)


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def validate(plan):
    check(plan["title"].strip() and "\n" not in plan["title"], "请提供题名")
    length = plan["length"]
    n = length["target"]
    check(type(n) is int and n > 0, "需要正整数目标字数")
    mode = length["mode"]
    bounds = {
        "about": ((95 * n + 99) // 100, 105 * n // 100),
        "min": (n, None),
        "max": (1, n),
        "range": (length.get("min"), length.get("max")),
        "pages": (1, None),
    }
    low, high = bounds[mode]
    check(
        type(low) is int
        and 0 < low <= n
        and (
            type(high) is int and high >= n or high is None and mode in ("min", "pages")
        ),
        "目标字数不在有效范围",
    )
    if mode == "pages" or "pages" in length:
        check(
            type(length.get("pages")) is int and length["pages"] > 0, "请填写页数上限"
        )
    check(type(plan.get("basis_confirmed", False)) is bool, "依据确认必须是布尔值")
    check(isinstance(plan.get("blockers", []), list), "缺口应为列表")
    check(isinstance(plan["requirements"], dict), "要求须以 ID 为键")
    ids = set()
    for t in plan["tasks"]:
        key = t["id"]
        check(
            re.fullmatch("[A-Za-z0-9_-]{1,64}", key) and key.lower() not in ids,
            "任务编号重复或非法",
        )
        ids.add(key.lower())
        check(
            type(t["weight"]) is int
            and t["weight"] > 0
            and t["title"].strip()
            and "\n" not in t["title"],
            "任务缺少正权重或标题",
        )
        check(1 <= t.get("level", 1) <= 4, "标题级别应为 1 至 4")
        for d in t.get("decisions", []):
            check(d in plan["decisions"], f"缺少决策 {d}")
        for r in t["requirements"]:
            check(r in plan["requirements"], f"缺少条款 {r}")
    check(ids, "请提供章节任务")
    return low, high


def read_task(root, plan, records, t, digests, reader):
    folder = root / "chapters" / t["id"]
    latest = max(folder.glob("*.md"), default=None)
    body = latest.read_text(encoding="utf8") if latest else ""
    req = {r: plan["requirements"][r] for r in t["requirements"]}
    decisions = {k: plan["decisions"][k] for k in t.get("decisions", [])}
    refs, errors = {}, []
    for key in t.get("sources", []):
        rec = records.get(key, {})
        if not rec.get("active"):
            errors.append(f"无有效来源 {key}")
        elif rec.get("text"):
            if key not in digests:
                digests[key] = sources.digest(root / rec["text"])
            refs[key] = digests[key]
        else:
            errors.append(f"无法读取 {key}")
    pinned = []
    for citation in t.get("citations", []):
        try:
            hit = reader.fetch(citation["id"], neighbors=0)
            if hit["role"] != "builtin" and hit["source"] not in t.get("sources", []):
                errors.append(f"证据未关联来源 {hit['source']}")
            if not citation["quote"].strip() or citation["quote"] not in hit["body"]:
                errors.append(f"引文不符 {hit['id']}")
            if not citation["claim"].strip():
                errors.append(f"未说明依据支持的结论 {hit['id']}")
            pinned.append(hit)
        except (ValueError, OSError) as exc:
            errors.append(f"证据无法核验 {exc}")
    if t.get("require_citations") and not pinned:
        errors.append("缺少经 fetch 核对的证据")
    context = dict(
        project=plan["title"],
        task=t,
        requirements=req,
        decisions=decisions,
        sources=refs,
        global_rules=plan.get("global_rules", {}),
    )
    stamp = hashlib.sha256(
        (json.dumps(context, ensure_ascii=False, sort_keys=True) + body).encode()
    ).hexdigest()
    paragraphs = list(blocks(body))
    prose = [v for k, v in paragraphs if k == "Normal"]
    count = len(re.sub(r"\s+", "", "".join(prose)))
    if not count:
        errors.append("缺正文")
    if any(
        k == "Title" or k != "Normal" and int(k[-1]) <= t.get("level", 1)
        for k, _ in paragraphs
    ):
        errors.append("正文中含同级或更高标题")
    if re.search(r"待确认|待补充|TODO|TBD|素材库/|/Users/|/home/|^\s*•", body, re.M):
        errors.append("存在占位符、内部路径或分点")
    for key, decision in decisions.items():
        if isinstance(decision, dict) and decision.get("status") in (
            "待确认",
            "冲突",
            "未批准",
        ):
            errors.append(f"决策未解决 {key}")
    for metric in t.get("metrics", []):
        values = re.findall(
            re.escape(metric["label"])
            + r"\s*([<>≤≥=约不低于超过至少至多 ]*\d+(?:\.\d+)?\s*"
            + re.escape(metric["unit"])
            + ")",
            body,
        )
        if not values or any(
            re.sub(r"\s", "", v) != metric["expected"] for v in values
        ):
            errors.append(f"指标口径不符 {metric['label']} {values}")
    for term in t.get("required_terms", []):
        if term not in body:
            errors.append(f"缺少统一表述 {term}")
    report = root / "review" / (t["id"] + ".json")
    review = load(report) if report.exists() else {}
    state = "待审" if body else "待写"
    if review:
        if review["stamp"] != stamp:
            state = "已过期"
        elif review["pass"] and not errors:
            state = "通过"
        else:
            state = "返工"
    return dict(
        id=t["id"],
        title=t["title"],
        count=count,
        state=state,
        issues=errors,
        stamp=stamp,
        context=context,
        pinned=pinned,
        body=body,
        review=review,
    )


def inspect(root, plan, records):
    low, high = validate(plan)
    digests = {}
    reader = (
        bid_rag.Retrieval(root)
        if any(t.get("citations") for t in plan["tasks"])
        else None
    )
    items = [read_task(root, plan, records, t, digests, reader) for t in plan["tasks"]]
    issues = list(plan.get("blockers", []))
    total = sum(i["count"] for i in items)
    if total < low or high and total > high:
        issues.append(f"正文 {total}，要求 {low} 至 {high or '不限'}")
    if not plan["requirements"]:
        issues.append("尚无招标要求")
    if not plan.get("basis_confirmed"):
        issues.append("招标依据未核对")
    for key, rec in records.items():
        if rec["active"] and rec["role"] in ("tender", "proof") and rec["issues"]:
            issues.append(f"{key} 存在资料缺口")
    matrix = {}
    for key, r in plan["requirements"].items():
        linked = [i for i in items if key in i["context"]["requirements"]]
        matrix[key] = {i["id"]: i["state"] for i in linked}
        if r.get("primary") and r["primary"] not in matrix[key]:
            issues.append(f"{key} 主答位置未关联")
        if not linked or not r.get("text") or not r.get("origin"):
            issues.append(f"{key} 缺原文、出处或响应位置")
        if r.get("attachment_required") and not r.get("attachment"):
            issues.append(f"{key} 缺证明附件")
    seen = {}
    warnings = []
    for item in items:
        for term in (
            "总的来说",
            "总之",
            "首先",
            "其次",
            "最后",
            "我们致力于",
            "这是一个",
            "可以",
            "能够",
        ):
            if term in item["body"]:
                warnings.append(f"{item['id']} 核对用词 {term}")
        if item["state"] != "通过":
            issues.append(item["id"] + " 未通过")
        for kind, paragraph in blocks(item["body"]):
            if kind == "Normal" and len(paragraph) >= 80:
                if paragraph in seen:
                    warnings.append(f"重复段落 {seen[paragraph]} / {item['id']}")
                seen[paragraph] = item["id"]
    # 以已定稿的实际篇幅重新分配未定稿预算，累计取整避免尾差。
    pending = [(i, t) for i, t in zip(items, plan["tasks"]) if i["state"] != "通过"]
    target = plan["length"]["target"]
    left = max(0, target - sum(i["count"] for i in items if i["state"] == "通过"))
    weight = sum(t["weight"] for _, t in pending)
    accumulated = 0
    for item, t in pending:
        start = left * accumulated // weight
        accumulated += t["weight"]
        item["suggested"] = left * accumulated // weight - start
    summary = dict(
        warnings=warnings,
        total=total,
        target=target,
        remaining=target - total,
        issues=issues,
        matrix=matrix,
        tasks=[
            {
                k: v
                for k, v in i.items()
                if k not in ("body", "review", "context", "stamp", "pinned")
            }
            for i in items
        ],
    )
    return items, summary


def page_count(data, work):
    from pypdf import PdfReader

    with tempfile.TemporaryDirectory(dir=work) as tmp:
        path = Path(tmp) / "bid.docx"
        path.write_bytes(data)
        env = os.environ.copy()
        if platform.system() == "Darwin" and not env.get("FONTCONFIG_FILE"):
            from xml.sax.saxutils import escape

            conf = Path(tmp) / "fonts.conf"
            conf.write_text(
                "<fontconfig><dir>/System/Library/Fonts</dir><dir>/Library/Fonts</dir>"
                "<dir>~/Library/Fonts</dir><cachedir>"
                + escape(tmp)
                + "/cache</cachedir></fontconfig>"
            )
            env["FONTCONFIG_FILE"] = str(conf)
        subprocess.run(
            [
                "soffice",
                "-env:UserInstallation=" + (Path(tmp) / "profile").as_uri(),
                "--headless",
                "--convert-to",
                "pdf",
                "--outdir",
                tmp,
                str(path),
            ],
            check=True,
            capture_output=True,
            timeout=180,
            env=env,
        )
        reader = PdfReader(path.with_suffix(".pdf"))
        from docx import Document

        expected = "".join(p.text for p in Document(io.BytesIO(data)).paragraphs)
        actual = "".join(p.extract_text() for p in reader.pages)
        check(
            re.sub(r"\s", "", actual) == re.sub(r"\s", "", expected),
            "PDF 回读不一致，请核查字体与渲染环境",
        )
        return len(reader.pages)


def export(root, plan, items, summary, draft):
    from docx import Document

    check(
        draft or not summary["issues"], "正式稿未通过核对，请查看 status 或导出 --draft"
    )
    title = ("【内部草稿】" if draft else "") + plan["title"]
    text = "# " + title + "\n\n"
    for t, item in zip(plan["tasks"], items):
        text += (
            "#" * (t.get("level", 1) + 1)
            + " "
            + t["title"]
            + "\n\n"
            + item["body"]
            + "\n\n"
        )
    doc, count = build(text, **plan.get("word", {}))
    check(count == summary["total"], "合稿字数不一致")
    buf = io.BytesIO()
    doc.save(buf)
    data = buf.getvalue()
    check(
        [p.text for p in Document(io.BytesIO(data)).paragraphs]
        == [v for _, v in blocks(text)],
        "Word 回读不一致",
    )
    pages = None
    if "pages" in plan["length"] and not draft:
        pages = page_count(data, root / "work")
        check(pages <= plan["length"]["pages"], f"超出页数上限，实测 {pages} 页")
    for num in range(1, 1000000):
        out = root / "output" / f"{'草稿' if draft else '技术标'}_v{num:03}.docx"
        try:
            with out.open("xb") as f:
                f.write(data)
            break
        except FileExistsError:
            continue
    else:
        raise ValueError("版本号已耗尽")
    return dict(output=str(out), count=count, pages=pages, issues=summary["issues"])


def execute(args):
    root = args.project.expanduser().resolve()
    cmd = args.command
    if cmd == "scan":
        return sources.scan(root, args.paths)[1]
    if cmd == "init":
        root.mkdir(mode=0o700, parents=True)
        for d in (
            "sources/snapshots",
            "work/text",
            "state",
            "review",
            "chapters",
            "output",
        ):
            (root / d).mkdir(parents=True)
        store(
            root / "project.json",
            dict(version=1, kind="technical-proposal", builtin=args.builtin),
        )
        store(root / MANIFEST, {})
        (root / ".gitignore").write_text("*\n")
    for directory in (
        "sources",
        "sources/snapshots",
        "work",
        "work/text",
        "state",
        "review",
        "chapters",
        "output",
    ):
        path = root / directory
        check(path.is_dir() and not path.is_symlink(), f"需要独立的受管目录 {path}")
    cfg = load(root / "project.json")
    check(
        cfg.get("kind") == "technical-proposal" and cfg["version"] == 1,
        "项目版本不兼容",
    )
    if cmd == "vectors":
        import bid_vectors

        old = root / "work/vectors.json"
        config = load(old) if old.exists() else {}
        models = args.models or os.environ.get("BID_MODELS") or config.get("models")
        if not models:
            raise ValueError("请指定 --models 本地模型目录")
        return bid_vectors.build(
            bid_rag.Retrieval(root),
            models,
            args.encoder or config.get("encoder", bid_vectors.BGE),
            args.profile or config.get("profile", "quality"),
        )
    if cmd == "search":
        return sources.search(
            root,
            args.terms,
            args.role,
            args.limit,
            source=args.source,
            exact=args.exact,
            offset=args.offset,
            mode=args.mode,
        )
    if cmd == "fetch":
        return sources.fetch(
            root,
            args.chunk_id,
            neighbors=args.neighbors,
            role=args.role,
            source=args.source,
        )
    records = load(root / MANIFEST)
    if cmd == "style":
        from docx import Document
        from docx.oxml.ns import qn

        rec = records[args.key]
        check(
            rec["role"] == "style"
            and rec["active"]
            and rec["copy"].lower().endswith(".docx"),
            "请选择有效的样式参考 Word 副本",
        )
        doc = Document(root / rec["copy"])
        sec = doc.sections[0]
        result = {
            "margins": [
                round(x.cm, 2) if x is not None else None
                for x in (
                    sec.left_margin,
                    sec.right_margin,
                    sec.top_margin,
                    sec.bottom_margin,
                )
            ]
        }
        for name in (
            "Normal",
            "Title",
            "Heading 1",
            "Heading 2",
            "Heading 3",
            "Heading 4",
        ):
            if name in doc.styles:
                style = doc.styles[name]
                fonts = style.element.find(".//" + qn("w:rFonts"))
                line = style.paragraph_format.line_spacing
                result[name] = dict(
                    east_asia=fonts.get(qn("w:eastAsia"))
                    if fonts is not None
                    else None,
                    points=style.font.size.pt if style.font.size else None,
                    fixed_or_min_pt=getattr(line, "pt", None),
                )
        return result
    if cmd in ("init", "import", "retire", "index"):
        result = {}
        if cmd == "import":
            added, result = sources.ingest(root, args.role, args.paths)
            records.update(added)
            result["added"] = added
        elif cmd == "retire":
            for k in args.keys:
                records[k]["active"] = False
        if cmd in ("import", "retire"):
            store(root / MANIFEST, records)
            if (root / PLAN).exists():
                plan = load(root / PLAN)
                if any(
                    r["role"] == "tender"
                    for r in (
                        added.values()
                        if cmd == "import"
                        else [records[k] for k in args.keys]
                    )
                ):
                    plan["basis_confirmed"] = False
                    store(root / PLAN, plan)
        result["index"] = sources.index(root, records, cfg["builtin"])
        if (root / "work/vectors.json").exists():
            result["vectors"] = (
                "向量版本待更新，请在本批导入或停用完成后运行 vectors，更新前仅允许显式 lexical 检索"
            )
        return {**cfg, **result}
    plan = json.load(sys.stdin) if cmd == "plan" else load(root / PLAN)
    validate(plan)
    for task in plan["tasks"]:
        check(not (root / "chapters" / task["id"]).is_symlink(), "章节不能使用符号链接")
    if cmd == "save":
        task = next((t for t in plan["tasks"] if t["id"] == args.task), None)
        check(task, "无此任务")
        body = sys.stdin.read().strip()
        check(any(k == "Normal" for k, _ in blocks(body)), "请输入完整正文")
        folder = root / "chapters" / args.task
        folder.mkdir(exist_ok=True)
        number = max((int(p.stem) for p in folder.glob("*.md")), default=0) + 1
        with (folder / f"{number:08}.md").open("x", encoding="utf8") as f:
            f.write(body + "\n")
    items, summary = inspect(root, plan, records)
    if cmd == "plan":
        store(root / PLAN, plan)
    if cmd in ("context", "review"):
        current = next((i for i in items if i["id"] == args.task), None)
        check(current, "无此任务")
        if cmd == "context":
            pos = items.index(current)
            current["adjacent"] = [
                dict(
                    id=i["id"],
                    title=i["title"],
                    summary=i["context"]["task"].get("summary", ""),
                )
                for i in items[max(0, pos - 1) : pos + 2]
                if i is not current
            ]
            current["warnings"] = [w for w in summary["warnings"] if args.task in w]
            if not args.no_search:
                current["retrieval"] = bid_rag.Retrieval(root).for_task(
                    current["context"]
                )
            return current
        report = json.load(sys.stdin)
        check(report["stamp"] == current["stamp"], "评审版本已变化")
        check(
            type(report["pass"]) is bool and report["notes"].strip(), "必须记录评审结论"
        )
        if report["pass"]:
            check(not current["issues"], current["issues"])
            for k in current["context"]["requirements"]:
                quote = report["evidence"].get(k, "").strip()
                check(quote and quote in current["body"], f"未找到 {k} 的正文依据")
        store(root / "review" / (args.task + ".json"), report)
        items, summary = inspect(root, plan, records)
    if cmd == "export":
        return export(root, plan, items, summary, args.draft)
    store(root / "review/status.json", summary)
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("project", type=Path)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("init").add_argument("--builtin", action="store_true")
    sub.add_parser("scan").add_argument("paths", nargs="+")
    imp = sub.add_parser("import")
    imp.add_argument("role", choices=sources.ROLES)
    imp.add_argument("paths", nargs="+")
    sub.add_parser("retire").add_argument("keys", nargs="+")
    sub.add_parser("style").add_argument("key")
    sub.add_parser("index")
    s = sub.add_parser("search")
    s.add_argument("terms", nargs="+")
    s.add_argument("--limit", type=int, default=6)
    s.add_argument("--role", choices=(*sources.ROLES, "builtin"))
    v = sub.add_parser("vectors")
    v.add_argument("--models", type=Path)
    v.add_argument(
        "--encoder", choices=("potion-multilingual-128M", "bge-small-zh-v1.5")
    )
    v.add_argument("--profile", choices=("fast", "hybrid", "quality"))
    s.add_argument(
        "--mode",
        default="auto",
        choices=("auto", "lexical", "dense", "hybrid", "fast", "quality"),
    )
    s.add_argument("--source")
    s.add_argument("--exact", action="store_true")
    s.add_argument("--offset", type=int, default=0)
    fetch = sub.add_parser("fetch")
    fetch.add_argument("chunk_id")
    fetch.add_argument("--neighbors", type=int, default=1)
    fetch.add_argument("--role", choices=(*sources.ROLES, "builtin"))
    fetch.add_argument("--source")
    sub.add_parser("plan", help="从标准输入载入 JSON 计划")
    sub.add_parser("status")
    for name in ("context", "save", "review"):
        action = sub.add_parser(name)
        action.add_argument("task")
        if name == "context":
            action.add_argument("--no-search", action="store_true")
    sub.add_parser("export").add_argument("--draft", action="store_true")
    args = p.parse_args()
    try:
        print(json.dumps(execute(args), ensure_ascii=False, indent=2))
    except (
        ValueError,
        RuntimeError,
        KeyError,
        TypeError,
        OSError,
        subprocess.SubprocessError,
    ) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
