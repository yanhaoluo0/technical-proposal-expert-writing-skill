"""技术标纯文本排版。"""

import argparse
import re
from pathlib import Path


def blocks(text):
    """空行分段，# 为文档题名，## 至 ##### 为四级标题。"""
    paragraph = []
    for n, raw in enumerate(text.splitlines() + [""], 1):
        line = raw.strip()
        heading = re.fullmatch(r"(#{1,5})\s+(.+)", line)
        if re.match(r"^(?:#(?!.*\s)|#{6}|[-+*]\s|>|\||```)", line) or any(
            marker in line for marker in ("**", "`", "](", "<!--")
        ):
            raise ValueError(f"第 {n} 行含不支持的 Markdown 标记，请改为标题或纯文本")
        if line and not heading:
            paragraph.append(line)
            continue
        if paragraph:
            yield "Normal", "".join(paragraph)
            paragraph.clear()
        if heading:
            level = len(heading[1]) - 1
            yield f"Heading {level}" if level else "Title", heading[2]


def build(
    content,
    body_font="宋体",
    heading_font="黑体",
    body_pt=12,
    line_pt=22,
    margins=(3, 2.5, 2.5, 2.5),
    sizes=(20, 16, 14, 12, 12),
    chapter_break=True,
):
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH as Align
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    doc = Document()
    doc.core_properties.author = ""
    doc.core_properties.comments = ""
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.left_margin, sec.right_margin = map(Cm, margins[:2])
    sec.top_margin, sec.bottom_margin = map(Cm, margins[2:])
    specs = [
        ("Normal", body_pt, line_pt, 0, 0),
        ("Title", 20, 32, 0, 14),
        ("Heading 1", 16, 26, 12, 6),
        ("Heading 2", 14, 24, 10, 4),
        ("Heading 3", 12, 22, 8, 3),
        ("Heading 4", 12, 22, 6, 2),
    ]
    for idx, (name, size, spacing, before, after) in enumerate(specs):
        if idx:
            size = sizes[idx - 1]
            spacing = max(spacing, size + 5)
        body = name == "Normal"
        style = doc.styles[name]
        style.font.name = "Times New Roman"
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor(0, 0, 0)
        style.font.bold, style.font.italic = not body, False
        rpr = style.element.get_or_add_rPr()
        fonts = rpr.rFonts
        for attr in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
            fonts.attrib.pop(qn("w:" + attr), None)
        fonts.set(qn("w:eastAsia"), body_font if body else heading_font)
        fmt = style.paragraph_format
        fmt.alignment = (
            Align.JUSTIFY if body else (Align.CENTER if name == "Title" else Align.LEFT)
        )
        fmt.first_line_indent = Pt(2 * body_pt if body else 0)
        fmt.line_spacing = Pt(spacing)
        fmt.space_before, fmt.space_after = Pt(before), Pt(after)
        fmt.keep_together = fmt.keep_with_next = not body
        fmt.widow_control = True
        # 避免 Word 默认 Title 样式的横线与字符间距。
        for element, tag in ((style.element.pPr, "pBdr"), (rpr, "spacing")):
            child = element.find(qn("w:" + tag))
            if child is not None:
                element.remove(child)
    count = 0
    seen_chapter = False
    for i, (name, value) in enumerate(blocks(content)):
        if name == "Title" and i:
            raise ValueError("仅首行可作为题名")
        p = doc.add_paragraph(value, style=name)
        if name == "Heading 1":
            p.paragraph_format.page_break_before = seen_chapter and chapter_break
            seen_chapter = True
        if name == "Normal":
            count += len(re.sub(r"\s+", "", value))
    if not count:
        raise ValueError("缺少正文")
    return doc, count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--body-font", default="宋体")
    parser.add_argument("--heading-font", default="黑体")
    args = parser.parse_args()
    if args.output.suffix.lower() != ".docx":
        parser.error("输出文件扩展名需为 .docx")
    doc, count = build(
        args.source.read_text(encoding="utf-8-sig"), args.body_font, args.heading_font
    )
    with args.output.open("xb") as out:
        doc.save(out)
    print(f"正文 {count} 个非空白字符，已生成 {args.output}")


if __name__ == "__main__":
    main()
