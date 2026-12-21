"""本地资料只读导入、抽取与项目内全文检索。"""

import hashlib
import os
from pathlib import Path
import shutil
import bid_rag
import tempfile
import uuid

EXT = {".txt", ".md", ".docx", ".xlsx", ".pdf"}
ROLES = ("tender", "proof", "reference", "draft", "style")


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def scan(project, paths):
    files, skipped = [], []
    for num, raw in enumerate(paths, 1):
        root = Path(raw).expanduser().absolute()
        if root.is_symlink():
            raise ValueError(f"拒绝符号链接 {root}")
        root = root.resolve(strict=True)
        if root == project or project in root.parents or root in project.parents:
            raise ValueError(f"来源与项目目录重叠 {root}")
        if not root.is_file() and not root.is_dir():
            raise ValueError(f"非常规来源 {root}")

        def walk(folder):
            for child in sorted(folder.iterdir()):
                if child.is_symlink() or child.name.startswith((".", "~$")):
                    skipped.append(str(child))
                elif child.is_dir():
                    yield from walk(child)
                else:
                    yield child

        for f in walk(root) if root.is_dir() else [root]:
            if (
                not f.is_file()
                or f.suffix.lower() not in EXT
                or f.name.startswith((".", "~$"))
                or not os.access(f, os.R_OK)
            ):
                skipped.append(str(f))
                continue
            files.append((f, Path(str(num)) / f.relative_to(root.parent)))
    return files, {
        "count": len(files),
        "bytes": sum(f.stat().st_size for f, _ in files),
        "skipped": skipped,
    }


def snapshot(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    before = src.stat()
    with src.open("rb") as inp, dst.open("xb") as out:
        shutil.copyfileobj(inp, out)
    checksum = digest(dst)
    after = src.stat()
    if (
        before.st_mtime_ns != after.st_mtime_ns
        or before.st_size != dst.stat().st_size
        or checksum != digest(src)
        or after.st_mtime_ns != src.stat().st_mtime_ns
    ):
        raise ValueError(f"复制中发生变化，请重新导入 {src}")
    return checksum


def extract(path):
    suffix = path.suffix.lower()
    missing = []
    lines = []
    if suffix == ".docx":
        from docx import Document
        from docx.table import Table

        doc = Document(path)
        for i, item in enumerate(doc.iter_inner_content(), 1):
            if isinstance(item, Table):
                for j, row in enumerate(item.rows, 1):
                    lines.append(f"表{i}行{j} " + " | ".join(c.text for c in row.cells))
            else:
                lines.append(f"段{i} {item.text}" if item.text.strip() else "")
        if doc.inline_shapes:
            missing.append("含未解析图形")
    elif suffix == ".xlsx":
        import openpyxl

        book = openpyxl.load_workbook(path, read_only=True, keep_links=False)
        try:
            for sheet in book:
                for row in sheet:
                    cells = [
                        f"{c.coordinate}={c.value}" for c in row if c.value is not None
                    ]
                    if cells:
                        lines.append(f"[{sheet.title}] " + " | ".join(cells))
        finally:
            book.close()
    elif suffix == ".pdf":
        from pypdf import PdfReader

        for i, page in enumerate(PdfReader(path).pages, 1):
            body = page.extract_text() or ""
            if not body.strip():
                missing.append(f"第{i}页无文本，请提供可读版或对副本做 OCR")
            lines.extend(f"p{i} {s}" for s in body.splitlines() if s.strip())
    else:
        try:
            return path.read_text(encoding="utf-8-sig"), []
        except UnicodeDecodeError:
            return path.read_text(encoding="gb18030"), []
    return "\n".join(lines), missing


def ingest(project, role, paths):
    files, report = scan(project, paths)
    if not files:
        raise ValueError(f"无可用文件 {report}")
    if report["bytes"] * 2 > shutil.disk_usage(project).free:
        raise ValueError("副本与工作文件空间不足")
    batch = uuid.uuid4().hex[:12]
    records = {}
    with tempfile.TemporaryDirectory(dir=project / "work") as tmp:
        tmp = Path(tmp)
        for n, (src, rel) in enumerate(files, 1):
            key = f"{batch}-{n}"
            target = tmp / "snapshots" / rel
            checksum = snapshot(src, target)
            rec = records[key] = dict(
                role=role,
                original=str(src),
                sha256=checksum,
                copy=str(Path("sources/snapshots") / batch / rel),
                active=True,
                issues=[],
            )
            try:
                body, issues = extract(target)
                if not body.strip():
                    raise ValueError("没有可检索正文")
                (tmp / f"{key}.txt").write_text(body, encoding="utf8")
                rec["issues"] = issues
                rec["text"] = f"work/text/{key}.txt"
            except Exception as exc:
                rec["issues"] = [f"抽取失败 {type(exc).__name__}: {str(exc)[:160]}"]
        (tmp / "snapshots").rename(project / "sources/snapshots" / batch)
        for p in tmp.glob("*.txt"):
            p.rename(project / "work/text" / p.name)
    return records, report


def index(project, records, builtin):
    return bid_rag.rebuild(project, records, builtin)


def search(project, terms, role=None, limit=6, **options):
    return bid_rag.Retrieval(project).search(terms, role, limit, **options)


def fetch(project, chunk_id, **options):
    return bid_rag.Retrieval(project).fetch(chunk_id, **options)
