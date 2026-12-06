"""DocumentIR -> Executive 16:9 PowerPoint (.pptx) exporter with native OMML math.

Equation modes:
- ``omml`` (default): Native editable PowerPoint OMML (``<a14:m>`` + ``<m:oMathPara>/<m:oMath>``)
  wrapped at shape level in ``<mc:AlternateContent>`` with ``<mc:Choice xmlns:a14="..." Requires="a14">``
  and a unique-ID ``<mc:Fallback>`` containing clean Unicode text. Uses ONLY ``<a:rPr>`` inside
  ``<m:r>`` (never ``<w:rPr>``) and clean Unicode inside PPTX table cells for zero repair warnings.
- ``image``: High-DPI transparent PNG display equations via ``render_latex_to_png`` (with Unicode fallback).
- ``unicode``: Clean Unicode math everywhere.
"""

from __future__ import annotations

import io
import math
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from lxml import etree
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from ..equation_image import render_latex_to_png
from ..equation_omml import A14_NS, A_NS, M_NS, MC_NS, latex_to_omml_element
from ..equation_unicode import latex_to_unicode
from ..ir import (
    BlockNode,
    BlockQuoteBlock,
    CodeBlock,
    DisplayMathBlock,
    DocumentIR,
    HeadingBlock,
    HorizontalRuleBlock,
    ImageBlock,
    InlineImage,
    InlineMath,
    InlineNode,
    LineBreak,
    ListBlock,
    ParagraphBlock,
    TableBlock,
    TextRun,
)

EqMode = Literal["omml", "image", "unicode"]

P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"

# 16:9 widescreen layout (inches)
SLIDE_W = 13.333
SLIDE_H = 7.500
MARGIN_X = 0.60
CONTENT_W = SLIDE_W - 2.0 * MARGIN_X
CONTENT_TOP = 1.12
CONTENT_BOTTOM = 6.90
MAX_CONTENT_H = CONTENT_BOTTOM - CONTENT_TOP

COL_GAP = 0.35
LEFT_COL_W = 6.35
RIGHT_COL_X = MARGIN_X + LEFT_COL_W + COL_GAP
RIGHT_COL_W = SLIDE_W - MARGIN_X - RIGHT_COL_X

FONT_PRIMARY = "Malgun Gothic"
FONT_MONO = "Consolas"
FONT_MATH = "Cambria Math"

NAVY_DARK = RGBColor(0x0F, 0x17, 0x2A)
NAVY_MID = RGBColor(0x1E, 0x3A, 0x5F)
ACCENT_BLUE = RGBColor(0x25, 0x63, 0xEB)
TEXT_PRIMARY = RGBColor(0x1E, 0x29, 0x3B)
TEXT_MUTED = RGBColor(0x64, 0x74, 0x8B)
BG_WHITE = RGBColor(0xFF, 0xFF, 0xFF)
BG_SOFT = RGBColor(0xF8, 0xFA, 0xFC)
BG_CODE = RGBColor(0xF1, 0xF5, 0xF9)
BORDER_LIGHT = RGBColor(0xCB, 0xD5, 0xE1)

CALLOUT_COLORS: dict[str, tuple[RGBColor, RGBColor, str]] = {
    "NOTE": (RGBColor(0x25, 0x63, 0xEB), RGBColor(0xEF, 0xF6, 0xFF), "NOTE"),
    "TIP": (RGBColor(0x05, 0x96, 0x69), RGBColor(0xEC, 0xFD, 0xF5), "TIP"),
    "IMPORTANT": (RGBColor(0x7C, 0x3A, 0xED), RGBColor(0xF5, 0xF3, 0xFF), "IMPORTANT"),
    "WARNING": (RGBColor(0xD9, 0x77, 0x06), RGBColor(0xFF, 0xFB, 0xEB), "WARNING"),
    "CAUTION": (RGBColor(0xDC, 0x26, 0x26), RGBColor(0xFE, 0xF2, 0xF2), "CAUTION"),
}


# ---------------------------------------------------------------------------
# Low-level XML helpers
# ---------------------------------------------------------------------------

def _clean_text(s: str) -> str:
    return "".join(ch for ch in s if ch in ("\t", "\n", "\r") or ord(ch) >= 0x20)


def _inlines_to_plain(inlines: list[InlineNode]) -> str:
    parts: list[str] = []
    for n in inlines:
        if isinstance(n, TextRun):
            parts.append(n.text)
        elif isinstance(n, InlineMath):
            parts.append(latex_to_unicode(n.latex))
        elif isinstance(n, LineBreak):
            parts.append("\n" if n.hard else " ")
        elif isinstance(n, InlineImage):
            parts.append(f"[{n.alt or '그림'}]")
    return _clean_text("".join(parts))


def _set_run_font(
    run,
    *,
    font_name: str = FONT_PRIMARY,
    size_pt: float = 14.0,
    bold: bool = False,
    italic: bool = False,
    color: RGBColor = TEXT_PRIMARY,
) -> None:
    run.font.name = font_name
    run.font.size = Pt(size_pt)
    run.font.bold = bold
    run.font.italic = italic
    run.font.color.rgb = color
    rpr = run._r.get_or_add_rPr()
    ea = rpr.find(f"{{{A_NS}}}ea")
    if ea is None:
        ea = etree.SubElement(rpr, f"{{{A_NS}}}ea")
    ea.set("typeface", FONT_PRIMARY)


def _ensure_no_bullets(paragraph) -> None:
    ppr = paragraph._p.get_or_add_pPr()
    if ppr.find(f"{{{A_NS}}}buNone") is None:
        etree.SubElement(ppr, f"{{{A_NS}}}buNone")


def _append_to_p(p_el: etree._Element, child: etree._Element) -> None:
    end_pr = p_el.find(f"{{{A_NS}}}endParaRPr")
    if end_pr is not None:
        p_el.insert(p_el.index(end_pr), child)
    else:
        p_el.append(child)


def _build_a14_math(latex: str, *, display: bool, font_size_pt: float) -> etree._Element:
    a14_m = etree.Element(f"{{{A14_NS}}}m", nsmap={"a14": A14_NS})
    omml = latex_to_omml_element(latex, target="pptx", display=display, font_size_pt=font_size_pt)
    a14_m.append(omml)
    return a14_m


def _load_image_stream(path: Path | None) -> tuple[io.BytesIO, int, int] | None:
    if path is None or not path.exists():
        return None
    try:
        with Image.open(path) as im:
            w, h = im.size
            fmt = (im.format or "").upper()
            buf = io.BytesIO()
            if fmt in ("PNG", "JPEG", "JPG", "GIF", "BMP"):
                buf.write(path.read_bytes())
            else:
                im.convert("RGBA").save(buf, format="PNG")
            buf.seek(0)
            return buf, w, h
    except Exception:
        return None


def _next_slide_shape_id(slide) -> int:
    max_id = 1
    for el in slide._element.findall(f".//{{{P_NS}}}cNvPr"):
        try:
            max_id = max(max_id, int(el.get("id", "1")))
        except ValueError:
            pass
    return max_id + 1


def _wrap_omml_shapes_in_slide(slide) -> None:
    """Wrap every <p:sp> containing <a14:m> inside <mc:AlternateContent> with a unique-ID Fallback."""
    sp_tree = slide.shapes._spTree
    targets = [
        sp for sp in list(sp_tree)
        if sp.tag == f"{{{P_NS}}}sp" and sp.find(f".//{{{A14_NS}}}m") is not None
    ]
    if not targets:
        return

    next_id = _next_slide_shape_id(slide)
    for sp in targets:
        idx = sp_tree.index(sp)
        fallback_sp = deepcopy(sp)

        # Assign unique cNvPr id to fallback shape
        fb_cnv = fallback_sp.find(f".//{{{P_NS}}}cNvPr")
        if fb_cnv is not None:
            fb_cnv.set("id", str(next_id))
            fb_cnv.set("name", f"{fb_cnv.get('name', 'Equation')} Fallback")
            next_id += 1

        # Replace every <a14:m> in fallback_sp with a clean DrawingML <a:r> run
        for a14_m in list(fallback_sp.findall(f".//{{{A14_NS}}}m")):
            parent_p = a14_m.getparent()
            if parent_p is None:
                continue
            pos = parent_p.index(a14_m)
            # Extract visible math text from <m:t> nodes
            txt = "".join(t.text or "" for t in a14_m.findall(f".//{{{M_NS}}}t")).strip() or " "
            ar = etree.Element(f"{{{A_NS}}}r")
            arpr = etree.SubElement(ar, f"{{{A_NS}}}rPr", {"lang": "ko-KR", "sz": "1400"})
            etree.SubElement(arpr, f"{{{A_NS}}}latin", {"typeface": FONT_MATH})
            etree.SubElement(arpr, f"{{{A_NS}}}ea", {"typeface": FONT_PRIMARY})
            at = etree.SubElement(ar, f"{{{A_NS}}}t")
            at.text = txt
            parent_p.remove(a14_m)
            parent_p.insert(pos, ar)

        alt = etree.Element(f"{{{MC_NS}}}AlternateContent", nsmap={"mc": MC_NS})
        choice = etree.SubElement(
            alt,
            f"{{{MC_NS}}}Choice",
            {"Requires": "a14"},
            nsmap={"a14": A14_NS},
        )
        fb = etree.SubElement(alt, f"{{{MC_NS}}}Fallback")

        sp_tree.remove(sp)
        choice.append(sp)
        fb.append(fallback_sp)
        sp_tree.insert(idx, alt)


# ---------------------------------------------------------------------------
# Slide planning & pagination
# ---------------------------------------------------------------------------

@dataclass
class _Unit:
    kind: str  # 'para', 'subhead', 'math', 'code', 'image', 'table', 'callout'
    data: object
    bullet: str = ""
    indent: int = 0


@dataclass
class _SlideSpec:
    title: str
    is_divider: bool = False
    units: list[_Unit] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _flatten_blocks(blocks: list[BlockNode], indent: int = 0) -> list[_Unit]:
    units: list[_Unit] = []
    for b in blocks:
        if isinstance(b, HeadingBlock):
            units.append(_Unit("subhead", b.inlines))
        elif isinstance(b, ParagraphBlock):
            units.append(_Unit("para", b.inlines, indent=indent))
        elif isinstance(b, DisplayMathBlock):
            units.append(_Unit("math", b.latex))
        elif isinstance(b, CodeBlock):
            units.append(_Unit("code", b))
        elif isinstance(b, ImageBlock):
            units.append(_Unit("image", b))
        elif isinstance(b, TableBlock):
            units.append(_Unit("table", b))
        elif isinstance(b, BlockQuoteBlock):
            units.append(_Unit("callout", b))
        elif isinstance(b, ListBlock):
            for idx, item in enumerate(b.items):
                prefix = f"{b.start + idx}. " if b.ordered else ("• " if indent == 0 else "◦ ")
                if item.inlines:
                    units.append(_Unit("para", item.inlines, bullet=prefix, indent=indent))
                if item.children:
                    units.extend(_flatten_blocks(item.children, indent=indent + 1))
    return units


def _estimate_unit_h(u: _Unit, width_in: float) -> float:
    cpl = max(24.0, width_in * 5.8)
    if u.kind == "subhead":
        return 0.42
    if u.kind == "para":
        txt = _inlines_to_plain(u.data)  # type: ignore[arg-type]
        lines = max(1, math.ceil((len(txt) + len(u.bullet)) / cpl))
        return 0.28 * lines + 0.12
    if u.kind == "math":
        return 0.85
    if u.kind == "code":
        cb: CodeBlock = u.data  # type: ignore[assignment]
        vis = min(10, len(cb.code.splitlines()) or 1)
        return 0.22 * vis + 0.42
    if u.kind == "image":
        return 3.4
    if u.kind == "table":
        tb: TableBlock = u.data  # type: ignore[assignment]
        rows = (1 if tb.headers else 0) + len(tb.rows)
        return min(MAX_CONTENT_H, 0.42 * max(1, rows) + 0.25)
    if u.kind == "callout":
        bq: BlockQuoteBlock = u.data  # type: ignore[assignment]
        inner = _flatten_blocks(bq.blocks)
        return min(2.6, 0.40 + sum(_estimate_unit_h(iu, width_in - 0.4) for iu in inner))
    return 0.4


def _plan_slides(doc_ir: DocumentIR, *, slide_split_level: int = 2) -> list[_SlideSpec]:
    slides: list[_SlideSpec] = []
    cur_title = doc_ir.title or "문서 요약"
    cur_blocks: list[BlockNode] = []
    seen_cover_h1 = False

    def flush_section() -> None:
        nonlocal cur_blocks
        if not cur_blocks:
            return
        units = _flatten_blocks(cur_blocks)
        cur_blocks = []
        if not units:
            return

        # Split large tables into chunks of at most 9 data rows per slide
        expanded: list[_Unit] = []
        for u in units:
            if u.kind == "table":
                tb: TableBlock = u.data  # type: ignore[assignment]
                if len(tb.rows) > 9:
                    for start in range(0, len(tb.rows), 9):
                        chunk = TableBlock(
                            headers=tb.headers,
                            rows=tb.rows[start : start + 9],
                            alignments=tb.alignments,
                        )
                        expanded.append(_Unit("table", chunk))
                else:
                    expanded.append(u)
            else:
                expanded.append(u)

        # Height-aware pagination (with 2-column awareness when 1 image + text fit together)
        page_units: list[_Unit] = []
        used_h = 0.0
        page_idx = 0

        def emit_page() -> None:
            nonlocal page_units, used_h, page_idx
            if not page_units:
                return
            title = cur_title if page_idx == 0 else f"{cur_title} (계속)"
            slides.append(_SlideSpec(title=title, units=page_units))
            page_units = []
            used_h = 0.0
            page_idx += 1

        for u in expanded:
            uh = _estimate_unit_h(u, CONTENT_W)
            # Standalone table gets its own slide if current slide already has substantial content
            if u.kind == "table" and page_units and (used_h + uh > MAX_CONTENT_H):
                emit_page()
            # If current slide has an image and text, allow 2-column sharing if total text fits left col
            elif u.kind == "image" and page_units and not any(x.kind in ("image", "table") for x in page_units):
                left_h = sum(_estimate_unit_h(x, LEFT_COL_W) for x in page_units)
                if left_h <= MAX_CONTENT_H:
                    page_units.append(u)
                    used_h = max(left_h, 3.6)
                    continue
                emit_page()
            elif page_units and (used_h + uh > MAX_CONTENT_H):
                emit_page()

            page_units.append(u)
            used_h += uh

        emit_page()

    for b in doc_ir.blocks:
        if isinstance(b, HorizontalRuleBlock):
            flush_section()
            continue
        if isinstance(b, HeadingBlock) and b.level <= slide_split_level:
            h_txt = _inlines_to_plain(b.inlines).strip()
            if b.level == 1 and not seen_cover_h1 and not slides and not cur_blocks:
                seen_cover_h1 = True
                cur_title = h_txt or cur_title
                continue
            flush_section()
            cur_title = h_txt or cur_title
            if b.level == 1:
                slides.append(_SlideSpec(title=cur_title, is_divider=True))
            continue
        cur_blocks.append(b)

    flush_section()
    return slides


# ---------------------------------------------------------------------------
# Rendering helpers
# ---------------------------------------------------------------------------

def _populate_inlines(
    paragraph,
    inlines: list[InlineNode],
    *,
    eq_mode: EqMode,
    font_pt: float = 14.0,
    base_color: RGBColor = TEXT_PRIMARY,
    base_bold: bool = False,
    prefix: str = "",
) -> None:
    _ensure_no_bullets(paragraph)
    if prefix:
        r0 = paragraph.add_run()
        r0.text = prefix
        _set_run_font(r0, size_pt=font_pt, bold=True, color=ACCENT_BLUE)

    for n in inlines:
        if isinstance(n, TextRun):
            if not n.text:
                continue
            r = paragraph.add_run()
            r.text = _clean_text(n.text)
            if n.code:
                _set_run_font(r, font_name=FONT_MONO, size_pt=max(10.5, font_pt - 1.5), bold=base_bold or n.bold, color=NAVY_MID)
            else:
                _set_run_font(
                    r,
                    size_pt=font_pt,
                    bold=base_bold or n.bold,
                    italic=n.italic,
                    color=ACCENT_BLUE if n.link_url else base_color,
                )
        elif isinstance(n, InlineMath):
            if eq_mode == "omml":
                _append_to_p(paragraph._p, _build_a14_math(n.latex, display=False, font_size_pt=font_pt))
            else:
                r = paragraph.add_run()
                r.text = _clean_text(latex_to_unicode(n.latex))
                _set_run_font(r, font_name=FONT_MATH, size_pt=font_pt, bold=base_bold, color=NAVY_DARK)
        elif isinstance(n, LineBreak):
            r = paragraph.add_run()
            r.text = "\n" if n.hard else " "
            _set_run_font(r, size_pt=font_pt, color=base_color)
        elif isinstance(n, InlineImage):
            r = paragraph.add_run()
            r.text = f"[{n.alt or '그림'}]"
            _set_run_font(r, size_pt=font_pt - 1.0, italic=True, color=TEXT_MUTED)


def _add_cover_slide(prs: Presentation, doc_ir: DocumentIR) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(SLIDE_W), Inches(SLIDE_H))
    bg.fill.solid()
    bg.fill.fore_color.rgb = NAVY_DARK
    bg.line.fill.background()

    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.8), Inches(2.2), Inches(1.4), Inches(0.09))
    bar.fill.solid()
    bar.fill.fore_color.rgb = ACCENT_BLUE
    bar.line.fill.background()

    tb = slide.shapes.add_textbox(Inches(0.8), Inches(2.5), Inches(11.7), Inches(2.4))
    tf = tb.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    _ensure_no_bullets(p)
    r = p.add_run()
    r.text = _clean_text(doc_ir.title or "기술 문서 발표 자료")
    _set_run_font(r, size_pt=34.0, bold=True, color=BG_WHITE)

    sub_parts = []
    if doc_ir.source_path:
        sub_parts.append(doc_ir.source_path.name)
    for k, v in doc_ir.metadata.items():
        if k.lower() != "title" and v:
            sub_parts.append(f"{k}: {v}")
    if sub_parts:
        p2 = tf.add_paragraph()
        p2.space_before = Pt(16)
        _ensure_no_bullets(p2)
        r2 = p2.add_run()
        r2.text = _clean_text("  |  ".join(sub_parts))
        _set_run_font(r2, size_pt=14.0, color=BORDER_LIGHT)


def _add_divider_slide(prs: Presentation, title: str, slide_num: int) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(SLIDE_W), Inches(SLIDE_H))
    bg.fill.solid()
    bg.fill.fore_color.rgb = BG_SOFT
    bg.line.fill.background()

    stripe = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(0.28), Inches(SLIDE_H))
    stripe.fill.solid()
    stripe.fill.fore_color.rgb = NAVY_MID
    stripe.line.fill.background()

    tb = slide.shapes.add_textbox(Inches(1.1), Inches(2.8), Inches(11.2), Inches(1.8))
    tf = tb.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    _ensure_no_bullets(p)
    r = p.add_run()
    r.text = _clean_text(title)
    _set_run_font(r, size_pt=30.0, bold=True, color=NAVY_DARK)

    _add_footer(slide, slide_num)


def _add_header_and_footer(slide, title: str, slide_num: int) -> None:
    top_bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(SLIDE_W), Inches(0.08))
    top_bar.fill.solid()
    top_bar.fill.fore_color.rgb = NAVY_MID
    top_bar.line.fill.background()

    tb = slide.shapes.add_textbox(Inches(MARGIN_X), Inches(0.22), Inches(CONTENT_W), Inches(0.65))
    tf = tb.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    _ensure_no_bullets(p)
    r = p.add_run()
    r.text = _clean_text(title)
    _set_run_font(r, size_pt=22.0, bold=True, color=NAVY_DARK)

    line = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(MARGIN_X), Inches(0.95), Inches(CONTENT_W), Inches(0.02))
    line.fill.solid()
    line.fill.fore_color.rgb = BORDER_LIGHT
    line.line.fill.background()

    _add_footer(slide, slide_num)


def _add_footer(slide, slide_num: int) -> None:
    ft = slide.shapes.add_textbox(Inches(SLIDE_W - 1.4), Inches(7.05), Inches(0.8), Inches(0.30))
    tf = ft.text_frame
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.RIGHT
    _ensure_no_bullets(p)
    r = p.add_run()
    r.text = str(slide_num)
    _set_run_font(r, size_pt=10.0, color=TEXT_MUTED)


def _render_image_in_box(slide, img_block: ImageBlock, left: float, top: float, width: float, max_h: float) -> float:
    loaded = _load_image_stream(img_block.resolved_path)
    caption = img_block.caption or img_block.alt
    cap_h = 0.35 if caption else 0.0
    avail_h = max(1.0, max_h - cap_h)

    if loaded is None:
        box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(0.6))
        p = box.text_frame.paragraphs[0]
        _ensure_no_bullets(p)
        r = p.add_run()
        r.text = f"[이미지를 찾을 수 없음: {img_block.src}]"
        _set_run_font(r, size_pt=12.0, italic=True, color=TEXT_MUTED)
        return 0.7

    buf, px_w, px_h = loaded
    aspect = px_w / float(max(1, px_h))
    draw_w = width
    draw_h = draw_w / aspect
    if draw_h > avail_h:
        draw_h = avail_h
        draw_w = draw_h * aspect
    x = left + (width - draw_w) / 2.0
    slide.shapes.add_picture(buf, Inches(x), Inches(top), width=Inches(draw_w), height=Inches(draw_h))

    if caption:
        ctb = slide.shapes.add_textbox(Inches(left), Inches(top + draw_h + 0.05), Inches(width), Inches(cap_h))
        ctb.text_frame.word_wrap = True
        p = ctb.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        _ensure_no_bullets(p)
        r = p.add_run()
        r.text = _clean_text(caption)
        _set_run_font(r, size_pt=10.5, italic=True, color=TEXT_MUTED)

    return draw_h + cap_h + 0.12


def _render_table(slide, tb: TableBlock, left: float, top: float, width: float, max_h: float) -> float:
    ncols = max(len(tb.headers), max((len(r) for r in tb.rows), default=0))
    if ncols == 0:
        return 0.0
    all_rows = ([tb.headers] if tb.headers else []) + tb.rows
    nrows = len(all_rows)
    row_h = min(0.46, max(0.30, (max_h - 0.1) / max(1, nrows)))
    total_h = min(max_h, row_h * nrows)

    shape = slide.shapes.add_table(nrows, ncols, Inches(left), Inches(top), Inches(width), Inches(total_h))
    table = shape.table
    col_w = width / ncols
    for ci in range(ncols):
        table.columns[ci].width = Inches(col_w)

    for ri, row in enumerate(all_rows):
        is_hdr = bool(tb.headers) and ri == 0
        for ci in range(ncols):
            cell = table.cell(ri, ci)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.fill.solid()
            if is_hdr:
                cell.fill.fore_color.rgb = NAVY_MID
            elif ri % 2 == 0:
                cell.fill.fore_color.rgb = BG_SOFT
            else:
                cell.fill.fore_color.rgb = BG_WHITE

            tf = cell.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            _ensure_no_bullets(p)
            if ci < len(row):
                align = row[ci].align
                if align == "center":
                    p.alignment = PP_ALIGN.CENTER
                elif align == "right":
                    p.alignment = PP_ALIGN.RIGHT
                # PPTX table cells use clean Unicode math for zero PowerPoint repair warnings
                r = p.add_run()
                r.text = _inlines_to_plain(row[ci].inlines)
                _set_run_font(
                    r,
                    size_pt=11.5 if is_hdr else 11.0,
                    bold=is_hdr,
                    color=BG_WHITE if is_hdr else TEXT_PRIMARY,
                )
    return total_h + 0.14


def _render_units_in_column(
    slide,
    units: list[_Unit],
    *,
    left: float,
    top: float,
    width: float,
    bottom_limit: float,
    eq_mode: EqMode,
    notes_out: list[str],
) -> None:
    y = top
    for u in units:
        avail = bottom_limit - y
        if avail < 0.35:
            break

        if u.kind in ("para", "subhead"):
            h = min(avail, _estimate_unit_h(u, width) + 0.08)
            x_off = left + (0.28 * u.indent if u.kind == "para" else 0.0)
            w_eff = max(1.5, width - (x_off - left))
            tb = slide.shapes.add_textbox(Inches(x_off), Inches(y), Inches(w_eff), Inches(h))
            tf = tb.text_frame
            tf.word_wrap = True
            tf.margin_top = Inches(0.02)
            tf.margin_bottom = Inches(0.02)
            p = tf.paragraphs[0]
            if u.kind == "subhead":
                _populate_inlines(p, u.data, eq_mode=eq_mode, font_pt=16.0, base_color=NAVY_MID, base_bold=True)  # type: ignore[arg-type]
            else:
                _populate_inlines(p, u.data, eq_mode=eq_mode, font_pt=13.5, base_color=TEXT_PRIMARY, prefix=u.bullet)  # type: ignore[arg-type]
            y += h + 0.04

        elif u.kind == "math":
            latex: str = u.data  # type: ignore[assignment]
            if eq_mode == "image":
                rendered = render_latex_to_png(latex, fontsize=16, dpi=300, color="#0F172A")
                if rendered is not None:
                    png_bytes, px_w, px_h = rendered
                    aspect = px_w / float(max(1, px_h))
                    draw_h = min(avail - 0.1, 0.95)
                    draw_w = min(width - 0.4, draw_h * aspect)
                    draw_h = draw_w / aspect
                    slide.shapes.add_picture(
                        io.BytesIO(png_bytes),
                        Inches(left + (width - draw_w) / 2.0),
                        Inches(y + 0.04),
                        width=Inches(draw_w),
                        height=Inches(draw_h),
                    )
                    y += draw_h + 0.16
                    continue

            h = min(avail, 0.85)
            card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(y), Inches(width), Inches(h))
            card.adjustments[0] = 0.08
            card.fill.solid()
            card.fill.fore_color.rgb = BG_SOFT
            card.line.color.rgb = BORDER_LIGHT
            tf = card.text_frame
            tf.word_wrap = True
            tf.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = tf.paragraphs[0]
            p.alignment = PP_ALIGN.CENTER
            _ensure_no_bullets(p)
            if eq_mode == "omml":
                _append_to_p(p._p, _build_a14_math(latex, display=True, font_size_pt=16.0))
            else:
                r = p.add_run()
                r.text = _clean_text(latex_to_unicode(latex))
                _set_run_font(r, font_name=FONT_MATH, size_pt=15.0, color=NAVY_DARK)
            y += h + 0.12

        elif u.kind == "code":
            cb: CodeBlock = u.data  # type: ignore[assignment]
            lines = cb.code.splitlines() or [""]
            max_lines = max(3, int((avail - 0.35) / 0.21))
            clipped = lines[:max_lines]
            if len(lines) > max_lines:
                clipped.append("... (전체 코드는 발표자 노트 참고)")
                notes_out.append(f"[Code: {cb.language or 'text'}]\n{cb.code}")
            h = min(avail, 0.21 * len(clipped) + 0.36)
            box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(y), Inches(width), Inches(h))
            box.adjustments[0] = 0.04
            box.fill.solid()
            box.fill.fore_color.rgb = BG_CODE
            box.line.color.rgb = BORDER_LIGHT
            tf = box.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            _ensure_no_bullets(p)
            r = p.add_run()
            r.text = _clean_text("\n".join(clipped))
            _set_run_font(r, font_name=FONT_MONO, size_pt=10.0, color=NAVY_DARK)
            y += h + 0.12

        elif u.kind == "callout":
            bq: BlockQuoteBlock = u.data  # type: ignore[assignment]
            ctype = (bq.callout_type or "").upper()
            accent, bg_clr, label = CALLOUT_COLORS.get(ctype, (NAVY_MID, BG_SOFT, ""))
            inner = _flatten_blocks(bq.blocks)
            h = min(avail, max(0.70, _estimate_unit_h(u, width)))
            card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(y), Inches(width), Inches(h))
            card.adjustments[0] = 0.06
            card.fill.solid()
            card.fill.fore_color.rgb = bg_clr
            card.line.color.rgb = BORDER_LIGHT

            bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(left), Inches(y + 0.03), Inches(0.08), Inches(max(0.2, h - 0.06)))
            bar.fill.solid()
            bar.fill.fore_color.rgb = accent
            bar.line.fill.background()

            tf = card.text_frame
            tf.word_wrap = True
            tf.margin_left = Inches(0.22)
            first = True
            if label:
                p0 = tf.paragraphs[0]
                _ensure_no_bullets(p0)
                r0 = p0.add_run()
                r0.text = label
                _set_run_font(r0, size_pt=11.0, bold=True, color=accent)
                first = False
            for iu in inner:
                p = tf.paragraphs[0] if first else tf.add_paragraph()
                first = False
                _ensure_no_bullets(p)
                if iu.kind == "para":
                    _populate_inlines(p, iu.data, eq_mode=eq_mode, font_pt=12.0, base_color=TEXT_PRIMARY, prefix=iu.bullet)  # type: ignore[arg-type]
                elif iu.kind == "subhead":
                    _populate_inlines(p, iu.data, eq_mode=eq_mode, font_pt=12.5, base_color=NAVY_MID, base_bold=True)  # type: ignore[arg-type]
                elif iu.kind == "math":
                    if eq_mode == "omml":
                        _append_to_p(p._p, _build_a14_math(iu.data, display=True, font_size_pt=13.5))  # type: ignore[arg-type]
                    else:
                        r = p.add_run()
                        r.text = _clean_text(latex_to_unicode(iu.data))  # type: ignore[arg-type]
                        _set_run_font(r, font_name=FONT_MATH, size_pt=13.0, color=NAVY_DARK)
                elif iu.kind == "code":
                    r = p.add_run()
                    r.text = _clean_text(iu.data.code)  # type: ignore[attr-defined]
                    _set_run_font(r, font_name=FONT_MONO, size_pt=10.0, color=NAVY_DARK)
                elif iu.kind == "image":
                    ib: ImageBlock = iu.data  # type: ignore[assignment]
                    r = p.add_run()
                    r.text = _clean_text(f"[그림: {ib.caption or ib.alt or ib.src}]")
                    _set_run_font(r, size_pt=11.0, italic=True, color=TEXT_MUTED)
                elif iu.kind == "table":
                    tb_i: TableBlock = iu.data  # type: ignore[assignment]
                    r = p.add_run()
                    r.text = _clean_text("[표: " + " | ".join(_inlines_to_plain(c.inlines) for c in tb_i.headers) + "]")
                    _set_run_font(r, size_pt=11.0, italic=True, color=TEXT_MUTED)
            y += h + 0.12

        elif u.kind == "table":
            y += _render_table(slide, u.data, left, y, width, avail)  # type: ignore[arg-type]

        elif u.kind == "image":
            y += _render_image_in_box(slide, u.data, left, y, width, avail)  # type: ignore[arg-type]


def export_pptx(
    doc_ir: DocumentIR,
    output_path: str | Path,
    *,
    eq_mode: EqMode = "omml",
    slide_split_level: int = 2,
) -> Path:
    """Export DocumentIR to a widescreen 16:9 PowerPoint (.pptx) presentation."""
    out = Path(output_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)

    prs = Presentation()
    prs.slide_width = Inches(SLIDE_W)
    prs.slide_height = Inches(SLIDE_H)

    _add_cover_slide(prs, doc_ir)
    specs = _plan_slides(doc_ir, slide_split_level=slide_split_level)

    slide_num = 2
    for spec in specs:
        if spec.is_divider:
            _add_divider_slide(prs, spec.title, slide_num)
            slide_num += 1
            continue

        slide = prs.slides.add_slide(prs.slide_layouts[6])
        _add_header_and_footer(slide, spec.title, slide_num)
        notes_buf: list[str] = []

        imgs = [u for u in spec.units if u.kind == "image"]
        others = [u for u in spec.units if u.kind != "image"]

        # Automatic 2-column layout when a slide combines 1 image + text/bullets
        if len(imgs) == 1 and others and not any(u.kind == "table" for u in others):
            _render_units_in_column(
                slide,
                others,
                left=MARGIN_X,
                top=CONTENT_TOP,
                width=LEFT_COL_W,
                bottom_limit=CONTENT_BOTTOM,
                eq_mode=eq_mode,
                notes_out=notes_buf,
            )
            _render_image_in_box(
                slide,
                imgs[0].data,  # type: ignore[arg-type]
                RIGHT_COL_X,
                CONTENT_TOP,
                RIGHT_COL_W,
                MAX_CONTENT_H,
            )
        else:
            _render_units_in_column(
                slide,
                spec.units,
                left=MARGIN_X,
                top=CONTENT_TOP,
                width=CONTENT_W,
                bottom_limit=CONTENT_BOTTOM,
                eq_mode=eq_mode,
                notes_out=notes_buf,
            )

        if notes_buf:
            slide.notes_slide.notes_text_frame.text = "\n\n".join(notes_buf)

        if eq_mode == "omml":
            _wrap_omml_shapes_in_slide(slide)

        slide_num += 1

    prs.save(str(out))
    return out
