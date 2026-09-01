"""Render README.md to docs/Video_Insight_Studio_Guide.pdf.

Pure-Python: markdown-it-py for parsing, reportlab for layout. No headless
browser. Run from the repo root:

    pip install markdown-it-py reportlab      # reportlab is already a project dep
    python docs/build_pdf.py
"""
from __future__ import annotations

import html
import os
import sys
from datetime import date

try:
    from markdown_it import MarkdownIt
except ImportError:
    sys.exit("Missing dependency: pip install markdown-it-py")
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    HRFlowable,
    PageBreak,
    Paragraph,
    Preformatted,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(REPO_ROOT, "README.md")
OUT = os.path.join(REPO_ROOT, "docs", "Video_Insight_Studio_Guide.pdf")

WIN_FONTS = r"C:\Windows\Fonts"


def _register_fonts() -> tuple[str, str, bool]:
    """Return (body_font, mono_font, is_unicode). Falls back to core fonts."""
    body, mono, unicode_ok = "Helvetica", "Courier", False
    try:
        faces = {
            "Body": "segoeui.ttf",
            "Body-Bold": "segoeuib.ttf",
            "Body-Italic": "segoeuii.ttf",
            "Body-BoldItalic": "segoeuiz.ttf",
        }
        for name, fn in faces.items():
            pdfmetrics.registerFont(TTFont(name, os.path.join(WIN_FONTS, fn)))
        pdfmetrics.registerFontFamily(
            "Body", normal="Body", bold="Body-Bold",
            italic="Body-Italic", boldItalic="Body-BoldItalic",
        )
        body, unicode_ok = "Body", True
    except Exception:
        pass
    try:
        pdfmetrics.registerFont(TTFont("Mono", os.path.join(WIN_FONTS, "consola.ttf")))
        pdfmetrics.registerFont(TTFont("Mono-Bold", os.path.join(WIN_FONTS, "consolab.ttf")))
        pdfmetrics.registerFontFamily("Mono", normal="Mono", bold="Mono-Bold")
        mono = "Mono"
    except Exception:
        pass
    return body, mono, unicode_ok


BODY_FONT, MONO_FONT, UNICODE_OK = _register_fonts()

_ASCII_MAP = {
    "\u2192": "->", "\u2190": "<-", "\u2194": "<->", "\u21b3": ">",
    "\u2248": "~=", "\u2264": "<=", "\u2265": ">=", "\u00d7": "x",
    "\u2022": "-", "\u2026": "...", "\u2014": "-", "\u2013": "-",
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u2500": "-", "\u2502": "|", "\u250c": "+", "\u2510": "+",
    "\u2514": "+", "\u2518": "+", "\u251c": "+", "\u2524": "+",
    "\u252c": "+", "\u2534": "+", "\u253c": "+", "\u2588": "#",
    "\u25b6": ">", "\u25bc": "v", "\u2713": "v", "\u2011": "-",
    "\u00a0": " ",
}


def _fold(text: str) -> str:
    if UNICODE_OK:
        return text.replace("\u00a0", " ").replace("\u2011", "-")
    for src, dst in _ASCII_MAP.items():
        text = text.replace(src, dst)
    return text


# --------------------------------------------------------------------------- #
# Inline rendering: markdown-it inline token children -> reportlab mini-markup
# --------------------------------------------------------------------------- #
def render_inline(tokens) -> str:
    out = []
    for tok in tokens or []:
        t = tok.type
        if t == "text":
            out.append(html.escape(tok.content))
        elif t == "code_inline":
            out.append(
                f'<font face="{MONO_FONT}" size="8.5">{html.escape(tok.content)}</font>'
            )
        elif t == "strong_open":
            out.append("<b>")
        elif t == "strong_close":
            out.append("</b>")
        elif t == "em_open":
            out.append("<i>")
        elif t == "em_close":
            out.append("</i>")
        elif t in ("s_open",):
            out.append("<strike>")
        elif t in ("s_close",):
            out.append("</strike>")
        elif t == "link_open":
            out.append('<font color="#1a56c4"><u>')
        elif t == "link_close":
            out.append("</u></font>")
        elif t in ("softbreak",):
            out.append(" ")
        elif t == "hardbreak":
            out.append("<br/>")
        elif t == "html_inline":
            out.append(html.escape(tok.content))
        else:
            if tok.children:
                out.append(render_inline(tok.children))
            elif tok.content:
                out.append(html.escape(tok.content))
    return _fold("".join(out))


# --------------------------------------------------------------------------- #
# Styles
# --------------------------------------------------------------------------- #
_ss = getSampleStyleSheet()
BODY = ParagraphStyle("Body", parent=_ss["BodyText"], fontName=BODY_FONT,
                      fontSize=9.5, leading=14, spaceAfter=7, alignment=TA_LEFT)
H1 = ParagraphStyle("H1", parent=BODY, fontName=BODY_FONT, fontSize=19,
                    leading=23, spaceBefore=8, spaceAfter=12,
                    textColor=colors.HexColor("#14343f"))
H2 = ParagraphStyle("H2", parent=BODY, fontSize=15, leading=19, spaceBefore=18,
                    spaceAfter=8, textColor=colors.HexColor("#1c6f66"))
H3 = ParagraphStyle("H3", parent=BODY, fontSize=12, leading=16, spaceBefore=12,
                    spaceAfter=5, textColor=colors.HexColor("#233043"))
H4 = ParagraphStyle("H4", parent=BODY, fontSize=10.5, leading=14, spaceBefore=9,
                    spaceAfter=4, textColor=colors.HexColor("#3a475b"))
HEADINGS = {1: H1, 2: H2, 3: H3, 4: H4, 5: H4, 6: H4}
CODE = ParagraphStyle("Code", parent=BODY, fontName=MONO_FONT, fontSize=7.6,
                      leading=9.6, textColor=colors.HexColor("#1c2733"))
QUOTE = ParagraphStyle("Quote", parent=BODY, leftIndent=12, textColor=colors.HexColor("#4a5568"),
                       fontName=(BODY_FONT + "-Italic") if UNICODE_OK else "Helvetica-Oblique",
                       borderColor=colors.HexColor("#c7d0da"))
CELL = ParagraphStyle("Cell", parent=BODY, fontSize=8, leading=10.5, spaceAfter=0)
CELL_H = ParagraphStyle("CellH", parent=CELL, fontName=(BODY_FONT + "-Bold") if UNICODE_OK else "Helvetica-Bold",
                        textColor=colors.white)

FRAME_W = A4[0] - 3.6 * cm


# --------------------------------------------------------------------------- #
# Block rendering
# --------------------------------------------------------------------------- #
def _wrap_code(text: str, width: int = 118) -> str:
    lines = []
    for raw in text.split("\n"):
        while len(raw) > width:
            cut = raw.rfind(" ", 0, width)
            cut = cut if cut > 40 else width
            lines.append(raw[:cut])
            raw = raw[cut:]
        lines.append(raw)
    return "\n".join(lines)


def build_story(md_text: str):
    md = MarkdownIt("commonmark").enable(["table", "strikethrough"])
    tokens = md.parse(md_text)
    story = []
    i, n = 0, len(tokens)

    def inline_after(idx):
        return tokens[idx + 1].children if idx + 1 < n else []

    while i < n:
        tok = tokens[i]
        t = tok.type

        if t == "heading_open":
            level = int(tok.tag[1])
            text = render_inline(inline_after(i))
            if level == 1 and story:
                story.append(PageBreak())
            story.append(Paragraph(text, HEADINGS.get(level, H4)))
            if level <= 2:
                story.append(HRFlowable(width="100%", thickness=0.6,
                                        color=colors.HexColor("#d5dde4"),
                                        spaceBefore=2, spaceAfter=8))
            i += 3
            continue

        if t == "paragraph_open":
            story.append(Paragraph(render_inline(inline_after(i)), BODY))
            i += 3
            continue

        if t in ("fence", "code_block"):
            code = _fold(_wrap_code(tok.content.rstrip("\n")))
            story.append(Table(
                [[Preformatted(code, CODE)]],
                colWidths=[FRAME_W],
                style=TableStyle([
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f4f6f8")),
                    ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#d5dde4")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ]),
            ))
            story.append(Spacer(1, 7))
            i += 1
            continue

        if t == "bullet_list_open" or t == "ordered_list_open":
            flows, i = _consume_list(tokens, i, 0)
            story.extend(flows)
            story.append(Spacer(1, 5))
            continue

        if t == "blockquote_open":
            i += 1
            while i < n and tokens[i].type != "blockquote_close":
                if tokens[i].type == "inline":
                    story.append(Paragraph(render_inline(tokens[i].children), QUOTE))
                i += 1
            i += 1
            continue

        if t == "table_open":
            block, i = _consume_table(tokens, i)
            story.append(block)
            story.append(Spacer(1, 8))
            continue

        if t == "hr":
            story.append(HRFlowable(width="100%", thickness=0.6,
                                    color=colors.HexColor("#d5dde4"),
                                    spaceBefore=6, spaceAfter=6))
            i += 1
            continue

        i += 1

    return story


_LI_STYLES = {}


def _li_style(indent: int) -> ParagraphStyle:
    if indent not in _LI_STYLES:
        _LI_STYLES[indent] = ParagraphStyle(
            f"LI{indent}", parent=BODY, leftIndent=16 + indent * 16,
            firstLineIndent=-13, spaceAfter=3, spaceBefore=0,
        )
    return _LI_STYLES[indent]


def _li_paragraph(marker: str, text: str, indent: int) -> Paragraph:
    if marker:
        prefix = f'<font color="#1c6f66">{html.escape(marker)}</font>&nbsp;&nbsp;'
    else:
        prefix = "&nbsp;&nbsp;&nbsp;&nbsp;"
    return Paragraph(prefix + text, _li_style(indent))


def _consume_list(tokens, i, indent=0):
    open_tok = tokens[i]
    ordered = open_tok.type == "ordered_list_open"
    depth = open_tok.level
    i += 1
    out = []
    num = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok.type in ("bullet_list_close", "ordered_list_close") and tok.level == depth:
            i += 1
            break
        if tok.type == "list_item_open" and tok.level == depth + 1:
            num += 1
            marker = f"{num}." if ordered else "•"
            i += 1
            first = True
            while not (tokens[i].type == "list_item_close" and tokens[i].level == depth + 1):
                inner = tokens[i]
                if inner.type == "paragraph_open":
                    out.append(_li_paragraph(marker if first else "",
                                             render_inline(tokens[i + 1].children), indent))
                    first = False
                    i += 3
                elif inner.type == "inline":
                    out.append(_li_paragraph(marker if first else "",
                                             render_inline(inner.children), indent))
                    first = False
                    i += 1
                elif inner.type in ("bullet_list_open", "ordered_list_open"):
                    sub, i = _consume_list(tokens, i, indent + 1)
                    out.extend(sub)
                elif inner.type in ("fence", "code_block"):
                    out.append(Preformatted(_fold(_wrap_code(inner.content.rstrip("\n"), 100)), CODE))
                    i += 1
                else:
                    i += 1
            i += 1
        else:
            i += 1
    return out, i


def _consume_table(tokens, i):
    rows, header_rows = [], 0
    i += 1  # skip table_open
    while i < len(tokens) and tokens[i].type != "table_close":
        tok = tokens[i]
        if tok.type == "tr_open":
            i += 1
            cells = []
            is_header = False
            while tokens[i].type != "tr_close":
                if tokens[i].type in ("th_open", "td_open"):
                    is_header = tokens[i].type == "th_open"
                    content = render_inline(tokens[i + 1].children) if tokens[i + 1].type == "inline" else ""
                    cells.append(Paragraph(content, CELL_H if is_header else CELL))
                    i += 3
                else:
                    i += 1
            rows.append(cells)
            if is_header:
                header_rows += 1
            i += 1
        else:
            i += 1
    i += 1  # skip table_close

    ncols = max(len(r) for r in rows)
    for r in rows:
        r += [Paragraph("", CELL)] * (ncols - len(r))
    col_w = FRAME_W / ncols
    tbl = Table(rows, colWidths=[col_w] * ncols, repeatRows=header_rows)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, header_rows - 1), colors.HexColor("#1c6f66")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c7d0da")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("ROWBACKGROUNDS", (0, header_rows), (-1, -1),
         [colors.white, colors.HexColor("#f4f6f8")]),
    ]))
    return tbl, i


# --------------------------------------------------------------------------- #
# Page furniture
# --------------------------------------------------------------------------- #
def _footer(canvas, doc):
    canvas.saveState()
    canvas.setFont(BODY_FONT, 8)
    canvas.setFillColor(colors.HexColor("#8a97a6"))
    canvas.drawCentredString(A4[0] / 2, 1.1 * cm, f"Video Insight Studio  ·  page {doc.page}")
    canvas.restoreState()


def main():
    if not os.path.exists(SRC):
        sys.exit(f"README not found at {SRC}")
    with open(SRC, "rb") as fh:
        md_text = fh.read().decode("utf-8", errors="replace")

    story = [
        Spacer(1, 5.5 * cm),
        Paragraph("Video Insight Studio", ParagraphStyle(
            "Cover", parent=H1, fontSize=30, leading=36, alignment=1)),
        Spacer(1, 0.4 * cm),
        Paragraph("Video / Audio Summarizer with RAG", ParagraphStyle(
            "CoverSub", parent=BODY, fontSize=13, alignment=1,
            textColor=colors.HexColor("#4a5568"))),
        Spacer(1, 0.3 * cm),
        Paragraph("Product overview · architecture · every file · API · deployment · interview prep",
                  ParagraphStyle("CoverSub2", parent=BODY, fontSize=9.5, alignment=1,
                                 textColor=colors.HexColor("#8a97a6"))),
        Spacer(1, 1.2 * cm),
        HRFlowable(width="46%", thickness=1, color=colors.HexColor("#1c6f66")),
        Spacer(1, 0.5 * cm),
        Paragraph(date.today().strftime("Generated %B %d, %Y"),
                  ParagraphStyle("CoverDate", parent=BODY, fontSize=9, alignment=1,
                                 textColor=colors.HexColor("#8a97a6"))),
    ]
    story.extend(build_story(md_text))

    doc = SimpleDocTemplate(
        OUT, pagesize=A4,
        leftMargin=1.8 * cm, rightMargin=1.8 * cm,
        topMargin=1.8 * cm, bottomMargin=1.8 * cm,
        title="Video Insight Studio - Project Guide & Interview Prep",
        author="Video Insight Studio",
    )
    doc.build(story, onLaterPages=_footer, onFirstPage=lambda c, d: None)
    print(f"Wrote {OUT}  ({os.path.getsize(OUT) / 1024:.0f} KB, {doc.page} pages)")


if __name__ == "__main__":
    main()
