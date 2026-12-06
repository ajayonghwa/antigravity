"""DocumentIR -> Native Microsoft Word (.docx) exporter with native OMML equations.

Produces clean, modern Korean/English engineering documents using python-docx + lxml:
- Malgun Gothic default typography (including w:eastAsia for crisp Korean on Windows/Mac)
- Styled Headings 1..6 (deep navy hierarchy with subtle bottom rules on H1/H2)
- A4 page setup with 2.2 cm margins
- Native Word OMML equations (<m:oMath> inline, <m:oMathPara> display) in paragraphs,
  headings, lists, blockquotes, and table cells — strictly using <w:rPr> (never <a:rPr>)
- Styled tables (navy header shading, alternating rows, thin borders, padding, alignment)
- Auto-scaled images (WebP -> PNG via Pillow, graceful placeholder if missing, italic captions)
- Nested bullet & numbered lists with nested child blocks (display math, sub-lists, code)
- Shaded monospace code blocks with optional language label
- Accent-bordered blockquotes and GitHub-style callouts (NOTE/TIP/IMPORTANT/WARNING/CAUTION)
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import docx
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Inches, Pt, RGBColor
from lxml import etree

from ..equation_omml import M_NS, W_NS, latex_to_omml_element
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

# ---------------------------------------------------------------------------
# Visual Design Constants
# ---------------------------------------------------------------------------

FONT_BODY = "Malgun Gothic"
FONT_CODE_LATIN = "Consolas"
FONT_CODE_EA = "D2Coding"

COLOR_TEXT = "1F2937"
COLOR_MUTED = "64748B"
COLOR_NAVY_DARK = "1B365D"
COLOR_NAVY_MID = "2B547E"
COLOR_SLATE_DARK = "334155"
COLOR_SLATE_MID = "475569"
COLOR_LINK = "2563EB"
COLOR_LINK_ON_DARK = "BFDBFE"
COLOR_BORDER = "CBD5E1"
COLOR_TABLE_ALT = "F8FAFC"
COLOR_CODE_BG = "F1F5F9"
COLOR_CODE_TEXT = "0F172A"
COLOR_WHITE = "FFFFFF"

A4_WIDTH_CM = 21.0
A4_HEIGHT_CM = 29.7
MARGIN_CM = 2.2
CONTENT_WIDTH_CM = A4_WIDTH_CM - 2.0 * MARGIN_CM  # 16.6 cm
MAX_IMAGE_WIDTH_IN = 6.2
MAX_IMAGE_HEIGHT_IN = 8.2

HEADING_SPECS: dict[int, tuple[float, str, float, float, tuple[str, str] | None]] = {
    # level: (size_pt, color_hex, space_before_pt, space_after_pt, bottom_border(color, sz) | None)
    1: (18.0, COLOR_NAVY_DARK, 16.0, 6.0, (COLOR_NAVY_DARK, "12")),
    2: (14.5, COLOR_NAVY_DARK, 14.0, 5.0, (COLOR_BORDER, "6")),
    3: (12.0, COLOR_NAVY_MID, 11.0, 4.0, None),
    4: (11.0, COLOR_NAVY_MID, 9.0, 3.0, None),
    5: (10.5, COLOR_SLATE_DARK, 7.0, 2.0, None),
    6: (10.0, COLOR_SLATE_MID, 6.0, 2.0, None),
}


@dataclass(frozen=True)
class _QuoteStyle:
    accent_hex: str
    fill_hex: str
    title: str | None = None
    title_hex: str = COLOR_NAVY_DARK


CALLOUT_STYLES: dict[str | None, _QuoteStyle] = {
    None: _QuoteStyle(accent_hex="2563EB", fill_hex="F8FAFC", title=None, title_hex="1E40AF"),
    "NOTE": _QuoteStyle(accent_hex="2563EB", fill_hex="EFF6FF", title="NOTE", title_hex="1D4ED8"),
    "TIP": _QuoteStyle(accent_hex="16A34A", fill_hex="F0FDF4", title="TIP", title_hex="15803D"),
    "IMPORTANT": _QuoteStyle(accent_hex="7C3AED", fill_hex="F5F3FF", title="IMPORTANT", title_hex="6D28D9"),
    "WARNING": _QuoteStyle(accent_hex="D97706", fill_hex="FFFBEB", title="WARNING", title_hex="B45309"),
    "CAUTION": _QuoteStyle(accent_hex="DC2626", fill_hex="FEF2F2", title="CAUTION", title_hex="B91C1C"),
}

BULLET_MARKERS = ("•", "◦", "▪", "–")

_XML_ILLEGAL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _xml_safe(text: str) -> str:
    """Strip XML 1.0 illegal control characters so lxml/python-docx never fails."""
    return _XML_ILLEGAL_RE.sub("", text)


# ---------------------------------------------------------------------------
# Low-level OOXML helpers
# ---------------------------------------------------------------------------

def _rgb(hex_str: str) -> RGBColor:
    return RGBColor.from_string(hex_str)


def _set_rfonts(
    rpr: etree._Element,
    *,
    ascii_font: str,
    east_asia_font: str | None = None,
    h_ansi_font: str | None = None,
    cs_font: str | None = None,
) -> None:
    """Set <w:rFonts> cleanly on a <w:rPr> element, clearing theme font overrides."""
    ea = east_asia_font or ascii_font
    ha = h_ansi_font or ascii_font
    cs = cs_font or ascii_font

    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        # Insert after w:rStyle if present, otherwise first child of w:rPr
        rstyle = rpr.find(qn("w:rStyle"))
        if rstyle is not None:
            rpr.insert(rpr.index(rstyle) + 1, rfonts)
        else:
            rpr.insert(0, rfonts)

    for theme_attr in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
        attr_q = qn(theme_attr)
        if attr_q in rfonts.attrib:
            del rfonts.attrib[attr_q]

    rfonts.set(qn("w:ascii"), ascii_font)
    rfonts.set(qn("w:hAnsi"), ha)
    rfonts.set(qn("w:eastAsia"), ea)
    rfonts.set(qn("w:cs"), cs)


def _set_run_font(
    run,
    *,
    ascii_font: str = FONT_BODY,
    east_asia_font: str | None = None,
    size_pt: float | None = None,
    color_hex: str | None = None,
    bold: bool | None = None,
    italic: bool | None = None,
    strike: bool | None = None,
    underline: bool | None = None,
    shading_hex: str | None = None,
) -> None:
    if bold is not None:
        run.bold = bold
    if italic is not None:
        run.italic = italic
    if strike is not None:
        run.font.strike = strike
    if underline is not None:
        run.underline = underline
    if size_pt is not None:
        run.font.size = Pt(size_pt)
    if color_hex is not None:
        run.font.color.rgb = _rgb(color_hex)

    rpr = run._r.get_or_add_rPr()
    _set_rfonts(
        rpr,
        ascii_font=ascii_font,
        east_asia_font=east_asia_font or ascii_font,
    )
    if shading_hex is not None:
        shd = rpr.find(qn("w:shd"))
        if shd is None:
            shd = OxmlElement("w:shd")
            rpr.append(shd)
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), shading_hex)


def _set_paragraph_shading(p, fill_hex: str) -> None:
    ppr = p._p.get_or_add_pPr()
    existing = ppr.find(qn("w:shd"))
    if existing is not None:
        ppr.remove(existing)
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill_hex)
    ppr.append(shd)


def _set_paragraph_borders(
    p,
    *,
    top: tuple[str, str, str, str] | None = None,
    bottom: tuple[str, str, str, str] | None = None,
    left: tuple[str, str, str, str] | None = None,
    right: tuple[str, str, str, str] | None = None,
    between: tuple[str, str, str, str] | None = None,
) -> None:
    """Set <w:pBdr> on a paragraph. Each side tuple is (val, sz, space, color)."""
    ppr = p._p.get_or_add_pPr()
    existing = ppr.find(qn("w:pBdr"))
    if existing is not None:
        ppr.remove(existing)
    pbdr = OxmlElement("w:pBdr")
    for side_name, spec in (
        ("top", top),
        ("left", left),
        ("bottom", bottom),
        ("right", right),
        ("between", between),
    ):
        if spec is None:
            continue
        val, sz, space, color = spec
        el = OxmlElement(f"w:{side_name}")
        el.set(qn("w:val"), val)
        el.set(qn("w:sz"), sz)
        el.set(qn("w:space"), space)
        el.set(qn("w:color"), color)
        pbdr.append(el)
    # Place pBdr in schema-friendly position (before w:shd if present)
    shd = ppr.find(qn("w:shd"))
    if shd is not None:
        ppr.insert(ppr.index(shd), pbdr)
    else:
        ppr.append(pbdr)


def _set_cell_shading(cell, fill_hex: str) -> None:
    tcpr = cell._tc.get_or_add_tcPr()
    existing = tcpr.find(qn("w:shd"))
    if existing is not None:
        tcpr.remove(existing)
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill_hex)
    tcpr.append(shd)


def _set_table_borders(table, color_hex: str = COLOR_BORDER, sz: str = "4") -> None:
    tblpr = table._tbl.tblPr
    existing = tblpr.find(qn("w:tblBorders"))
    if existing is not None:
        tblpr.remove(existing)
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), sz)
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), color_hex)
        borders.append(el)
    tblpr.append(borders)


def _set_table_cell_margins(
    table,
    *,
    top: int = 90,
    bottom: int = 90,
    left: int = 120,
    right: int = 120,
) -> None:
    tblpr = table._tbl.tblPr
    existing = tblpr.find(qn("w:tblCellMar"))
    if existing is not None:
        tblpr.remove(existing)
    mar = OxmlElement("w:tblCellMar")
    for side, val in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:w"), str(val))
        el.set(qn("w:type"), "dxa")
        mar.append(el)
    tblpr.append(mar)


def _set_table_width(table, width_cm: float, indent_cm: float = 0.0) -> None:
    tblpr = table._tbl.tblPr
    dxa = max(1440, int(round(width_cm * 567.0)))
    tblw = tblpr.find(qn("w:tblW"))
    if tblw is None:
        tblw = OxmlElement("w:tblW")
        tblpr.append(tblw)
    tblw.set(qn("w:w"), str(dxa))
    tblw.set(qn("w:type"), "dxa")

    if indent_cm > 0:
        ind = tblpr.find(qn("w:tblInd"))
        if ind is None:
            ind = OxmlElement("w:tblInd")
            tblpr.append(ind)
        ind.set(qn("w:w"), str(int(round(indent_cm * 567.0))))
        ind.set(qn("w:type"), "dxa")

    layout = tblpr.find(qn("w:tblLayout"))
    if layout is None:
        layout = OxmlElement("w:tblLayout")
        tblpr.append(layout)
    layout.set(qn("w:type"), "autofit")


def _set_row_properties(row, *, is_header: bool = False, cant_split: bool = True) -> None:
    trpr = row._tr.get_or_add_trPr()
    if cant_split and trpr.find(qn("w:cantSplit")) is None:
        trpr.append(OxmlElement("w:cantSplit"))
    if is_header and trpr.find(qn("w:tblHeader")) is None:
        trpr.append(OxmlElement("w:tblHeader"))


def _tint_omml_color(omml_el: etree._Element, color_hex: str) -> None:
    """Apply <w:color> in schema-valid order inside every <w:rPr> of an OMML tree."""
    w_rpr_tag = f"{{{W_NS}}}rPr"
    w_rfonts_tag = f"{{{W_NS}}}rFonts"
    w_color_tag = f"{{{W_NS}}}color"
    w_val_attr = f"{{{W_NS}}}val"
    for wrpr in omml_el.iter(w_rpr_tag):
        existing = wrpr.find(w_color_tag)
        if existing is None:
            col = etree.Element(w_color_tag)
            col.set(w_val_attr, color_hex)
            rfonts = wrpr.find(w_rfonts_tag)
            if rfonts is not None:
                wrpr.insert(wrpr.index(rfonts) + 1, col)
            else:
                wrpr.insert(0, col)
        else:
            existing.set(w_val_attr, color_hex)


def _add_hyperlink(
    paragraph,
    text: str,
    url: str,
    *,
    size_pt: float | None = None,
    color_hex: str = COLOR_LINK,
    bold: bool = False,
    italic: bool = False,
    strike: bool = False,
    code: bool = False,
    shading_hex: str | None = None,
) -> None:
    """Append a native clickable <w:hyperlink> to paragraph."""
    r_id = paragraph.part.relate_to(url, RT.HYPERLINK, is_external=True)
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)

    r = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    r.append(rpr)

    _set_rfonts(
        rpr,
        ascii_font=FONT_CODE_LATIN if code else FONT_BODY,
        east_asia_font=FONT_CODE_EA if code else FONT_BODY,
    )
    if bold:
        rpr.append(OxmlElement("w:b"))
        rpr.append(OxmlElement("w:bCs"))
    if italic:
        rpr.append(OxmlElement("w:i"))
        rpr.append(OxmlElement("w:iCs"))
    if strike:
        rpr.append(OxmlElement("w:strike"))

    col = OxmlElement("w:color")
    col.set(qn("w:val"), color_hex)
    rpr.append(col)

    if size_pt is not None:
        sz_val = str(int(round(size_pt * 2)))
        sz = OxmlElement("w:sz")
        sz.set(qn("w:val"), sz_val)
        rpr.append(sz)
        szcs = OxmlElement("w:szCs")
        szcs.set(qn("w:val"), sz_val)
        rpr.append(szcs)

    u = OxmlElement("w:u")
    u.set(qn("w:val"), "single")
    rpr.append(u)

    if shading_hex is not None:
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), shading_hex)
        rpr.append(shd)

    t = OxmlElement("w:t")
    safe_text = _xml_safe(text)
    if safe_text.startswith(" ") or safe_text.endswith(" "):
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    t.text = safe_text
    r.append(t)

    hyperlink.append(r)
    paragraph._p.append(hyperlink)


def _add_page_number_field(paragraph) -> None:
    """Insert a subtle centered 'PAGE / NUMPAGES' footer field."""
    def _append_field(instr: str) -> None:
        r1 = paragraph.add_run()
        _set_run_font(r1, size_pt=8.5, color_hex=COLOR_MUTED)
        fld_begin = OxmlElement("w:fldChar")
        fld_begin.set(qn("w:fldCharType"), "begin")
        r1._r.append(fld_begin)

        r2 = paragraph.add_run()
        _set_run_font(r2, size_pt=8.5, color_hex=COLOR_MUTED)
        instr_el = OxmlElement("w:instrText")
        instr_el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        instr_el.text = f" {instr} "
        r2._r.append(instr_el)

        r3 = paragraph.add_run()
        _set_run_font(r3, size_pt=8.5, color_hex=COLOR_MUTED)
        fld_sep = OxmlElement("w:fldChar")
        fld_sep.set(qn("w:fldCharType"), "separate")
        r3._r.append(fld_sep)

        r4 = paragraph.add_run()
        _set_run_font(r4, size_pt=8.5, color_hex=COLOR_MUTED)
        fld_end = OxmlElement("w:fldChar")
        fld_end.set(qn("w:fldCharType"), "end")
        r4._r.append(fld_end)

    _append_field("PAGE")
    sep = paragraph.add_run(" / ")
    _set_run_font(sep, size_pt=8.5, color_hex=COLOR_MUTED)
    _append_field("NUMPAGES")


# ---------------------------------------------------------------------------
# Document Setup & Styling
# ---------------------------------------------------------------------------

def _configure_document(doc: docx.Document, doc_ir: DocumentIR) -> None:
    """Configure A4 margins, Malgun Gothic defaults, Heading 1..6 styles, and footer."""
    # Metadata
    if doc_ir.title:
        doc.core_properties.title = doc_ir.title
    if "author" in doc_ir.metadata:
        doc.core_properties.author = doc_ir.metadata["author"]

    # Page setup: A4, 2.2 cm margins
    for section in doc.sections:
        section.page_width = Cm(A4_WIDTH_CM)
        section.page_height = Cm(A4_HEIGHT_CM)
        section.top_margin = Cm(MARGIN_CM)
        section.bottom_margin = Cm(MARGIN_CM)
        section.left_margin = Cm(MARGIN_CM)
        section.right_margin = Cm(MARGIN_CM)
        section.different_first_page_header_footer = True

        footer_p = section.footer.paragraphs[0]
        footer_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _add_page_number_field(footer_p)

    # Set <w:docDefaults><w:rPrDefault><w:rPr><w:rFonts> so fallback text & East Asian math use Malgun Gothic
    styles_el = doc.styles.element
    doc_defaults = styles_el.find(qn("w:docDefaults"))
    if doc_defaults is not None:
        rpr_default = doc_defaults.find(qn("w:rPrDefault"))
        if rpr_default is not None:
            rpr = rpr_default.find(qn("w:rPr"))
            if rpr is None:
                rpr = OxmlElement("w:rPr")
                rpr_default.append(rpr)
            _set_rfonts(rpr, ascii_font=FONT_BODY, east_asia_font=FONT_BODY)

    # Normal style
    normal = doc.styles["Normal"]
    normal.font.name = FONT_BODY
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = _rgb(COLOR_TEXT)
    _set_rfonts(normal.element.get_or_add_rPr(), ascii_font=FONT_BODY, east_asia_font=FONT_BODY)
    normal.paragraph_format.line_spacing = 1.25
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(5)

    # Headings 1..6
    for level, (size_pt, color_hex, sp_before, sp_after, border_spec) in HEADING_SPECS.items():
        style_name = f"Heading {level}"
        if style_name not in doc.styles:
            continue
        st = doc.styles[style_name]
        st.font.name = FONT_BODY
        st.font.size = Pt(size_pt)
        st.font.bold = True
        st.font.color.rgb = _rgb(color_hex)
        _set_rfonts(st.element.get_or_add_rPr(), ascii_font=FONT_BODY, east_asia_font=FONT_BODY)
        st.paragraph_format.space_before = Pt(sp_before)
        st.paragraph_format.space_after = Pt(sp_after)
        st.paragraph_format.keep_with_next = True
        st.paragraph_format.line_spacing = 1.2

        if border_spec is not None:
            b_color, b_sz = border_spec
            ppr = st.element.get_or_add_pPr()
            existing = ppr.find(qn("w:pBdr"))
            if existing is not None:
                ppr.remove(existing)
            pbdr = OxmlElement("w:pBdr")
            bot = OxmlElement("w:bottom")
            bot.set(qn("w:val"), "single")
            bot.set(qn("w:sz"), b_sz)
            bot.set(qn("w:space"), "4")
            bot.set(qn("w:color"), b_color)
            pbdr.append(bot)
            ppr.append(pbdr)


# ---------------------------------------------------------------------------
# Image Helpers
# ---------------------------------------------------------------------------

def _resolve_image_path(src: str, resolved_path: Path | None, doc_ir: DocumentIR) -> Path | None:
    if resolved_path is not None and resolved_path.exists():
        return resolved_path
    if not src or src.startswith(("http://", "https://", "data:")):
        return None
    p = Path(src)
    if p.is_absolute():
        return p if p.exists() else None
    if doc_ir.base_dir is not None:
        candidate = (doc_ir.base_dir / p).resolve()
        if candidate.exists():
            return candidate
    return p.resolve() if p.exists() else None


def _prepare_image_for_docx(
    img_path: Path,
    *,
    max_width_in: float = MAX_IMAGE_WIDTH_IN,
    max_height_in: float = MAX_IMAGE_HEIGHT_IN,
) -> tuple[str | io.BytesIO, float] | None:
    """Prepare image source and scaled width (inches) preserving aspect ratio.

    Converts WebP and other formats unsupported by python-docx to PNG via Pillow.
    Returns (path_or_bytesio, target_width_inches) or None if unreadable.
    """
    try:
        from PIL import Image
    except ImportError:
        return (str(img_path), max_width_in)

    native_formats = {"PNG", "JPEG", "GIF", "BMP", "TIFF"}
    try:
        with Image.open(img_path) as im:
            w_px, h_px = im.size
            if w_px <= 0 or h_px <= 0:
                return None

            dpi_info = im.info.get("dpi")
            dpi_x = 96.0
            dpi_y = 96.0
            if isinstance(dpi_info, tuple) and len(dpi_info) >= 2:
                try:
                    dx, dy = float(dpi_info[0]), float(dpi_info[1])
                    if 36.0 <= dx <= 1200.0:
                        dpi_x = dx
                    if 36.0 <= dy <= 1200.0:
                        dpi_y = dy
                except (TypeError, ValueError):
                    pass

            nat_w_in = w_px / dpi_x
            nat_h_in = h_px / dpi_y
            aspect = h_px / w_px

            target_w = min(nat_w_in, max_width_in)
            target_h = target_w * aspect
            if target_h > max_height_in:
                target_h = max_height_in
                target_w = target_h / aspect

            fmt = (im.format or "").upper()
            needs_convert = (
                fmt not in native_formats
                or img_path.suffix.lower() == ".webp"
                or im.mode in ("CMYK", "YCbCr", "LAB", "HSV", "I", "F")
            )
            if needs_convert:
                buf = io.BytesIO()
                converted = im.convert("RGBA" if "A" in im.getbands() else "RGB")
                converted.save(buf, format="PNG")
                buf.seek(0)
                return (buf, target_w)
            return (str(img_path), target_w)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Numbering Format Helpers
# ---------------------------------------------------------------------------

def _int_to_alpha(n: int) -> str:
    """Convert 1 -> 'a', 2 -> 'b', ..., 27 -> 'aa'."""
    if n <= 0:
        return str(n)
    chars: list[str] = []
    cur = n
    while cur > 0:
        cur, rem = divmod(cur - 1, 26)
        chars.append(chr(ord("a") + rem))
    return "".join(reversed(chars))


def _int_to_roman(n: int) -> str:
    if n <= 0 or n >= 4000:
        return str(n)
    vals = [
        (1000, "m"), (900, "cm"), (500, "d"), (400, "cd"),
        (100, "c"), (90, "xc"), (50, "l"), (40, "xl"),
        (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i"),
    ]
    out: list[str] = []
    cur = n
    for v, sym in vals:
        while cur >= v:
            out.append(sym)
            cur -= v
    return "".join(out)


def _format_list_marker(ordered: bool, index: int, level: int) -> str:
    if not ordered:
        return BULLET_MARKERS[level % len(BULLET_MARKERS)]
    mod = level % 3
    if mod == 0:
        return f"{index}."
    if mod == 1:
        return f"{_int_to_alpha(index)}."
    return f"{_int_to_roman(index)}."


# ---------------------------------------------------------------------------
# Core Exporter Implementation
# ---------------------------------------------------------------------------

class _DocxExporter:
    def __init__(self, doc_ir: DocumentIR) -> None:
        self.doc_ir = doc_ir
        self.doc = docx.Document()
        _configure_document(self.doc, doc_ir)

    def build(self) -> docx.Document:
        for idx, block in enumerate(self.doc_ir.blocks):
            self._render_block(block, indent_cm=0.0, quote_style=None)
            # Tiny visual separation if two tables appear back-to-back
            if (
                isinstance(block, TableBlock)
                and idx + 1 < len(self.doc_ir.blocks)
                and isinstance(self.doc_ir.blocks[idx + 1], TableBlock)
            ):
                sp = self.doc.add_paragraph()
                sp.paragraph_format.space_before = Pt(0)
                sp.paragraph_format.space_after = Pt(4)
                r = sp.add_run()
                r.font.size = Pt(2)
        return self.doc

    # ------------------------------------------------------------------
    # Safe OMML construction
    # ------------------------------------------------------------------

    def _build_omml(
        self,
        latex: str,
        *,
        display: bool,
        font_size_pt: float | None = None,
        color_hex: str | None = None,
    ) -> etree._Element:
        safe_latex = _xml_safe(latex)
        try:
            el = latex_to_omml_element(
                safe_latex,
                target="docx",
                display=display,
                font_size_pt=font_size_pt,
            )
        except Exception:
            # Safe non-empty fallback OMML element so XML never breaks
            nsmap = {"m": M_NS, "w": W_NS}
            omath = etree.Element(f"{{{M_NS}}}oMath", nsmap=nsmap)
            mr = etree.SubElement(omath, f"{{{M_NS}}}r")
            wrpr = etree.SubElement(mr, f"{{{W_NS}}}rPr")
            rf = etree.SubElement(wrpr, f"{{{W_NS}}}rFonts")
            rf.set(f"{{{W_NS}}}ascii", "Cambria Math")
            rf.set(f"{{{W_NS}}}hAnsi", "Cambria Math")
            mt = etree.SubElement(mr, f"{{{M_NS}}}t")
            mt.text = safe_latex.strip() or "\u200b"
            if display:
                para = etree.Element(f"{{{M_NS}}}oMathPara", nsmap=nsmap)
                para.append(omath)
                el = para
            else:
                el = omath

        if color_hex is not None:
            _tint_omml_color(el, color_hex)
        return el

    # ------------------------------------------------------------------
    # Paragraph styling helper for nested blocks / blockquotes
    # ------------------------------------------------------------------

    def _apply_context_to_paragraph(
        self,
        p,
        *,
        indent_cm: float,
        quote_style: _QuoteStyle | None,
        extra_left_cm: float = 0.0,
    ) -> None:
        total_left = indent_cm + extra_left_cm
        if total_left > 0:
            p.paragraph_format.left_indent = Cm(total_left)
        if quote_style is not None:
            _set_paragraph_shading(p, quote_style.fill_hex)
            _set_paragraph_borders(
                p,
                left=("single", "24", "10", quote_style.accent_hex),
                between=("none", "0", "0", quote_style.fill_hex),
            )
            if p.paragraph_format.right_indent is None:
                p.paragraph_format.right_indent = Cm(0.25)

    # ------------------------------------------------------------------
    # Inline node rendering
    # ------------------------------------------------------------------

    def _render_inlines(
        self,
        p,
        inlines: Sequence[InlineNode],
        *,
        font_size_pt: float | None = None,
        base_color_hex: str | None = None,
        base_bold: bool = False,
        base_italic: bool = False,
        is_header_cell: bool = False,
    ) -> None:
        for node in inlines:
            if isinstance(node, TextRun):
                safe_text = _xml_safe(node.text)
                if not safe_text:
                    continue
                is_external_link = bool(
                    node.link_url
                    and node.link_url.startswith(("http://", "https://", "mailto:"))
                )
                is_any_link = bool(node.link_url)

                if node.code:
                    code_size = max(8.5, (font_size_pt or 10.5) - 1.0)
                    code_color = COLOR_WHITE if is_header_cell else COLOR_CODE_TEXT
                    code_bg = "2B547E" if is_header_cell else COLOR_CODE_BG
                    if is_external_link and node.link_url:
                        _add_hyperlink(
                            p,
                            safe_text,
                            node.link_url,
                            size_pt=code_size,
                            color_hex=COLOR_LINK_ON_DARK if is_header_cell else COLOR_LINK,
                            bold=node.bold or base_bold,
                            italic=node.italic or base_italic,
                            strike=node.strike,
                            code=True,
                            shading_hex=code_bg,
                        )
                    else:
                        run = p.add_run(safe_text)
                        _set_run_font(
                            run,
                            ascii_font=FONT_CODE_LATIN,
                            east_asia_font=FONT_CODE_EA,
                            size_pt=code_size,
                            color_hex=(
                                (COLOR_LINK_ON_DARK if is_header_cell else COLOR_LINK)
                                if is_any_link
                                else code_color
                            ),
                            bold=node.bold or base_bold,
                            italic=node.italic or base_italic,
                            strike=node.strike,
                            underline=is_any_link or None,
                            shading_hex=code_bg,
                        )
                elif is_external_link and node.link_url:
                    _add_hyperlink(
                        p,
                        safe_text,
                        node.link_url,
                        size_pt=font_size_pt,
                        color_hex=COLOR_LINK_ON_DARK if is_header_cell else COLOR_LINK,
                        bold=node.bold or base_bold,
                        italic=node.italic or base_italic,
                        strike=node.strike,
                    )
                else:
                    run = p.add_run(safe_text)
                    run_color = (
                        (COLOR_LINK_ON_DARK if is_header_cell else COLOR_LINK)
                        if is_any_link
                        else base_color_hex
                    )
                    _set_run_font(
                        run,
                        ascii_font=FONT_BODY,
                        east_asia_font=FONT_BODY,
                        size_pt=font_size_pt,
                        color_hex=run_color,
                        bold=(node.bold or base_bold) if (node.bold or base_bold) else None,
                        italic=(node.italic or base_italic) if (node.italic or base_italic) else None,
                        strike=node.strike if node.strike else None,
                        underline=True if is_any_link else None,
                    )

            elif isinstance(node, InlineMath):
                omath = self._build_omml(
                    node.latex,
                    display=False,
                    font_size_pt=font_size_pt,
                    color_hex=base_color_hex,
                )
                p._p.append(omath)

            elif isinstance(node, LineBreak):
                if node.hard:
                    p.add_run().add_break()
                else:
                    r = p.add_run(" ")
                    _set_run_font(r, size_pt=font_size_pt, color_hex=base_color_hex)

            elif isinstance(node, InlineImage):
                resolved = _resolve_image_path(node.src, node.resolved_path, self.doc_ir)
                prepared = (
                    _prepare_image_for_docx(resolved, max_width_in=4.5, max_height_in=2.5)
                    if resolved is not None
                    else None
                )
                if prepared is not None:
                    img_src, target_w = prepared
                    p.add_run().add_picture(img_src, width=Inches(target_w))
                else:
                    r = p.add_run(f"[{node.alt or node.src or 'image'}]")
                    _set_run_font(
                        r,
                        size_pt=font_size_pt,
                        color_hex=COLOR_MUTED if not is_header_cell else COLOR_WHITE,
                        italic=True,
                    )

    # ------------------------------------------------------------------
    # Block node rendering
    # ------------------------------------------------------------------

    def _render_block(
        self,
        block: BlockNode,
        *,
        indent_cm: float = 0.0,
        quote_style: _QuoteStyle | None = None,
        list_level: int = 0,
    ) -> None:
        if isinstance(block, HeadingBlock):
            self._render_heading(block, indent_cm=indent_cm, quote_style=quote_style)
        elif isinstance(block, ParagraphBlock):
            self._render_paragraph(block, indent_cm=indent_cm, quote_style=quote_style)
        elif isinstance(block, DisplayMathBlock):
            self._render_display_math(block, indent_cm=indent_cm, quote_style=quote_style)
        elif isinstance(block, TableBlock):
            self._render_table(block, indent_cm=indent_cm)
        elif isinstance(block, ImageBlock):
            self._render_image(block, indent_cm=indent_cm, quote_style=quote_style)
        elif isinstance(block, ListBlock):
            self._render_list(
                block,
                indent_cm=indent_cm,
                quote_style=quote_style,
                list_level=list_level,
            )
        elif isinstance(block, CodeBlock):
            self._render_code_block(block, indent_cm=indent_cm)
        elif isinstance(block, BlockQuoteBlock):
            self._render_blockquote(block, indent_cm=indent_cm)
        elif isinstance(block, HorizontalRuleBlock):
            self._render_hr(indent_cm=indent_cm)

    def _render_heading(
        self,
        block: HeadingBlock,
        *,
        indent_cm: float,
        quote_style: _QuoteStyle | None,
    ) -> None:
        level = max(1, min(6, block.level))
        size_pt, color_hex, _, _, _ = HEADING_SPECS[level]
        p = self.doc.add_paragraph(style=f"Heading {level}")
        self._apply_context_to_paragraph(p, indent_cm=indent_cm, quote_style=quote_style)
        self._render_inlines(
            p,
            block.inlines,
            font_size_pt=size_pt,
            base_color_hex=color_hex,
            base_bold=True,
        )

    def _render_paragraph(
        self,
        block: ParagraphBlock,
        *,
        indent_cm: float,
        quote_style: _QuoteStyle | None,
    ) -> None:
        p = self.doc.add_paragraph()
        self._apply_context_to_paragraph(p, indent_cm=indent_cm, quote_style=quote_style)
        if quote_style is not None:
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(3)
        self._render_inlines(p, block.inlines, font_size_pt=10.5)

    def _render_display_math(
        self,
        block: DisplayMathBlock,
        *,
        indent_cm: float,
        quote_style: _QuoteStyle | None,
    ) -> None:
        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(6)
        p.paragraph_format.space_after = Pt(6)
        self._apply_context_to_paragraph(p, indent_cm=indent_cm, quote_style=quote_style)

        omath_para = self._build_omml(
            block.latex,
            display=True,
            font_size_pt=11.0,
            color_hex=COLOR_TEXT,
        )
        p._p.append(omath_para)

    def _render_table(self, block: TableBlock, *, indent_cm: float) -> None:
        num_cols = max(
            len(block.headers),
            max((len(r) for r in block.rows), default=0),
        )
        if num_cols == 0:
            return

        has_header = bool(block.headers)
        total_rows = (1 if has_header else 0) + len(block.rows)
        table = self.doc.add_table(rows=total_rows, cols=num_cols)
        table.alignment = WD_TABLE_ALIGNMENT.LEFT if indent_cm > 0 else WD_TABLE_ALIGNMENT.CENTER
        table.autofit = True

        avail_cm = max(6.0, CONTENT_WIDTH_CM - indent_cm)
        _set_table_width(table, avail_cm, indent_cm=indent_cm)
        _set_table_borders(table, color_hex=COLOR_BORDER, sz="4")
        _set_table_cell_margins(table, top=90, bottom=90, left=120, right=120)

        align_map = {
            "left": WD_ALIGN_PARAGRAPH.LEFT,
            "center": WD_ALIGN_PARAGRAPH.CENTER,
            "right": WD_ALIGN_PARAGRAPH.RIGHT,
        }

        row_cursor = 0
        if has_header:
            hdr_row = table.rows[row_cursor]
            _set_row_properties(hdr_row, is_header=True, cant_split=True)
            for ci in range(num_cols):
                cell = hdr_row.cells[ci]
                cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
                _set_cell_shading(cell, COLOR_NAVY_DARK)
                p = cell.paragraphs[0]
                p.paragraph_format.space_before = Pt(1.5)
                p.paragraph_format.space_after = Pt(1.5)
                p.paragraph_format.line_spacing = 1.15
                if ci < len(block.headers):
                    tc = block.headers[ci]
                    col_align = tc.align or (
                        block.alignments[ci] if ci < len(block.alignments) else "left"
                    )
                    p.alignment = align_map.get(col_align, WD_ALIGN_PARAGRAPH.LEFT)
                    self._render_inlines(
                        p,
                        tc.inlines,
                        font_size_pt=9.5,
                        base_color_hex=COLOR_WHITE,
                        base_bold=True,
                        is_header_cell=True,
                    )
            row_cursor += 1

        for ri, data_row in enumerate(block.rows):
            tbl_row = table.rows[row_cursor]
            _set_row_properties(tbl_row, is_header=False, cant_split=True)
            fill_hex = COLOR_TABLE_ALT if (ri % 2 == 1) else COLOR_WHITE
            for ci in range(num_cols):
                cell = tbl_row.cells[ci]
                cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
                _set_cell_shading(cell, fill_hex)
                p = cell.paragraphs[0]
                p.paragraph_format.space_before = Pt(1.5)
                p.paragraph_format.space_after = Pt(1.5)
                p.paragraph_format.line_spacing = 1.15
                if ci < len(data_row):
                    tc = data_row[ci]
                    col_align = tc.align or (
                        block.alignments[ci] if ci < len(block.alignments) else "left"
                    )
                    p.alignment = align_map.get(col_align, WD_ALIGN_PARAGRAPH.LEFT)
                    self._render_inlines(
                        p,
                        tc.inlines,
                        font_size_pt=9.5,
                        base_color_hex=COLOR_TEXT,
                    )
                elif ci < len(block.alignments):
                    p.alignment = align_map.get(block.alignments[ci], WD_ALIGN_PARAGRAPH.LEFT)
            row_cursor += 1

    def _render_image(
        self,
        block: ImageBlock,
        *,
        indent_cm: float,
        quote_style: _QuoteStyle | None,
    ) -> None:
        max_w_in = max(2.0, min(MAX_IMAGE_WIDTH_IN, (CONTENT_WIDTH_CM - indent_cm) / 2.54))
        resolved = _resolve_image_path(block.src, block.resolved_path, self.doc_ir)
        prepared = (
            _prepare_image_for_docx(resolved, max_width_in=max_w_in)
            if resolved is not None
            else None
        )
        caption_text = (block.caption or block.alt or "").strip()

        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(6)
        p.paragraph_format.space_after = Pt(2 if caption_text else 6)
        if caption_text:
            p.paragraph_format.keep_with_next = True
        self._apply_context_to_paragraph(p, indent_cm=indent_cm, quote_style=quote_style)

        if prepared is not None:
            img_src, target_w = prepared
            p.add_run().add_picture(img_src, width=Inches(target_w))
        else:
            label = block.alt or block.src or "missing image"
            r = p.add_run(f"[Image not found: {label}]")
            _set_run_font(r, size_pt=9.5, color_hex=COLOR_MUTED, italic=True)
            if quote_style is None:
                _set_paragraph_shading(p, COLOR_TABLE_ALT)
                _set_paragraph_borders(
                    p,
                    top=("dashed", "4", "6", COLOR_BORDER),
                    bottom=("dashed", "4", "6", COLOR_BORDER),
                    left=("dashed", "4", "8", COLOR_BORDER),
                    right=("dashed", "4", "8", COLOR_BORDER),
                )

        if caption_text:
            cap_p = self.doc.add_paragraph()
            cap_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            cap_p.paragraph_format.space_before = Pt(2)
            cap_p.paragraph_format.space_after = Pt(8)
            self._apply_context_to_paragraph(cap_p, indent_cm=indent_cm, quote_style=quote_style)
            cap_run = cap_p.add_run(caption_text)
            _set_run_font(cap_run, size_pt=9.0, color_hex=COLOR_SLATE_MID, italic=True)

    def _render_list(
        self,
        block: ListBlock,
        *,
        indent_cm: float,
        quote_style: _QuoteStyle | None,
        list_level: int = 0,
    ) -> None:
        step_cm = 0.65
        hanging_cm = 0.50
        item_left_cm = indent_cm + step_cm * (list_level + 1)

        for idx, item in enumerate(block.items):
            num = block.start + idx
            marker = _format_list_marker(block.ordered, num, list_level)

            if item.inlines or not item.children:
                p = self.doc.add_paragraph()
                p.paragraph_format.left_indent = Cm(item_left_cm)
                p.paragraph_format.first_line_indent = Cm(-hanging_cm)
                p.paragraph_format.tab_stops.add_tab_stop(Cm(item_left_cm), WD_TAB_ALIGNMENT.LEFT)
                p.paragraph_format.space_before = Pt(1.5)
                p.paragraph_format.space_after = Pt(2.5)
                p.paragraph_format.line_spacing = 1.2
                if quote_style is not None:
                    _set_paragraph_shading(p, quote_style.fill_hex)
                    _set_paragraph_borders(
                        p,
                        left=("single", "24", "10", quote_style.accent_hex),
                        between=("none", "0", "0", quote_style.fill_hex),
                    )
                    p.paragraph_format.right_indent = Cm(0.25)

                marker_run = p.add_run(f"{marker}\t")
                _set_run_font(
                    marker_run,
                    size_pt=10.5,
                    color_hex=COLOR_NAVY_DARK if block.ordered else COLOR_NAVY_MID,
                    bold=block.ordered,
                )
                if item.inlines:
                    self._render_inlines(p, item.inlines, font_size_pt=10.5)

            for child in item.children:
                if isinstance(child, ListBlock):
                    self._render_list(
                        child,
                        indent_cm=indent_cm,
                        quote_style=quote_style,
                        list_level=list_level + 1,
                    )
                else:
                    self._render_block(
                        child,
                        indent_cm=item_left_cm,
                        quote_style=quote_style,
                        list_level=list_level + 1,
                    )

    def _render_code_block(self, block: CodeBlock, *, indent_cm: float) -> None:
        lines = block.code.splitlines() if block.code else [""]
        left_in = Cm(indent_cm + 0.15)
        right_in = Cm(0.15)
        border_edge = ("single", "4", "6", COLOR_BORDER)
        between_none = ("none", "0", "0", COLOR_CODE_BG)

        has_lang = bool(block.language.strip())
        if has_lang:
            lp = self.doc.add_paragraph()
            lp.paragraph_format.left_indent = left_in
            lp.paragraph_format.right_indent = right_in
            lp.paragraph_format.space_before = Pt(4)
            lp.paragraph_format.space_after = Pt(2)
            lp.paragraph_format.line_spacing = 1.05
            lp.paragraph_format.keep_with_next = True
            _set_paragraph_shading(lp, COLOR_CODE_BG)
            _set_paragraph_borders(
                lp,
                top=border_edge,
                bottom=border_edge,
                left=border_edge,
                right=border_edge,
                between=between_none,
            )
            lrun = lp.add_run(block.language.strip().upper())
            _set_run_font(
                lrun,
                ascii_font=FONT_CODE_LATIN,
                east_asia_font=FONT_BODY,
                size_pt=8.0,
                color_hex=COLOR_MUTED,
                bold=True,
            )

        last_idx = len(lines) - 1
        for i, raw_line in enumerate(lines):
            # Preserve leading indentation faithfully in Word/LibreOffice
            expanded = _xml_safe(raw_line).replace("\t", "    ")
            stripped_lead = expanded.lstrip(" ")
            lead_spaces = len(expanded) - len(stripped_lead)
            display_line = ("\u00A0" * lead_spaces) + stripped_lead

            cp = self.doc.add_paragraph()
            cp.paragraph_format.left_indent = left_in
            cp.paragraph_format.right_indent = right_in
            cp.paragraph_format.space_before = Pt(4 if (i == 0 and not has_lang) else 0)
            cp.paragraph_format.space_after = Pt(6 if i == last_idx else 0)
            cp.paragraph_format.line_spacing = 1.12
            _set_paragraph_shading(cp, COLOR_CODE_BG)
            _set_paragraph_borders(
                cp,
                top=border_edge,
                bottom=border_edge,
                left=border_edge,
                right=border_edge,
                between=between_none,
            )
            crun = cp.add_run(display_line if display_line else "\u00A0")
            _set_run_font(
                crun,
                ascii_font=FONT_CODE_LATIN,
                east_asia_font=FONT_BODY,
                size_pt=9.0,
                color_hex=COLOR_CODE_TEXT,
            )

    def _render_blockquote(self, block: BlockQuoteBlock, *, indent_cm: float) -> None:
        key = block.callout_type.upper() if block.callout_type else None
        qstyle = CALLOUT_STYLES.get(key, CALLOUT_STYLES[None])
        q_indent = indent_cm + 0.45

        if qstyle.title:
            tp = self.doc.add_paragraph()
            tp.paragraph_format.left_indent = Cm(q_indent)
            tp.paragraph_format.right_indent = Cm(0.25)
            tp.paragraph_format.space_before = Pt(4)
            tp.paragraph_format.space_after = Pt(2)
            tp.paragraph_format.keep_with_next = True
            _set_paragraph_shading(tp, qstyle.fill_hex)
            _set_paragraph_borders(
                tp,
                left=("single", "24", "10", qstyle.accent_hex),
                between=("none", "0", "0", qstyle.fill_hex),
            )
            trun = tp.add_run(qstyle.title)
            _set_run_font(
                trun,
                size_pt=9.5,
                color_hex=qstyle.title_hex,
                bold=True,
            )

        for inner in block.blocks:
            self._render_block(inner, indent_cm=q_indent, quote_style=qstyle)

    def _render_hr(self, *, indent_cm: float) -> None:
        p = self.doc.add_paragraph()
        if indent_cm > 0:
            p.paragraph_format.left_indent = Cm(indent_cm)
        p.paragraph_format.space_before = Pt(6)
        p.paragraph_format.space_after = Pt(6)
        p.paragraph_format.line_spacing = 1.0
        _set_paragraph_borders(p, bottom=("single", "6", "1", COLOR_BORDER))
        r = p.add_run()
        r.font.size = Pt(2)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def export_docx(
    doc_ir: DocumentIR,
    output_path: str | Path,
) -> Path:
    """Export a DocumentIR into a styled Microsoft Word (.docx) with native OMML equations."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    exporter = _DocxExporter(doc_ir)
    document = exporter.build()
    document.save(str(out))
    return out
