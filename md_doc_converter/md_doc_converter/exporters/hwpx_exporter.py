"""Export DocumentIR to Hancom Office HWPX (OWPML) with native <hp:equation> and images."""

from __future__ import annotations

import io
import re
from copy import deepcopy
from pathlib import Path
from typing import Callable, Literal

from lxml import etree as LET
from hwpx.document import HwpxDocument

from ..equation_hwp import estimate_hwp_equation_box, latex_to_hwp_script
from ..equation_image import render_latex_to_png
from ..style_profile import ParagraphStyleSpec, StyleProfile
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
    TableCell,
    TextRun,
)

# OWPML namespaces
HP_NS = "http://www.hancom.co.kr/hwpml/2011/paragraph"
HS_NS = "http://www.hancom.co.kr/hwpml/2011/section"
HH_NS = "http://www.hancom.co.kr/hwpml/2011/head"
HC_NS = "http://www.hancom.co.kr/hwpml/2011/core"

# Page layout constants (A4 portrait default in Skeleton.hwpx)
A4_PRINTABLE_WIDTH = 42500
A4_PRINTABLE_HEIGHT = 62000
DEFAULT_DPI = 96.0
HWPUNIT_PER_INCH = 7200.0
HWPUNIT_PER_MM = HWPUNIT_PER_INCH / 25.4  # 283.464567

BULLET_MARKERS = ("• ", "◦ ", "▪ ")


def _mm_to_hwpunit(mm: float) -> int:
    return max(0, int(round(mm * HWPUNIT_PER_MM)))


def _pt_to_char_height(pt: float) -> int:
    return max(400, int(round(pt * 100.0)))


def _pt_to_para_case_unit(pt: float) -> int:
    """Convert pt to hp:case unit (hp:case=1x=50/pt, hp:default=2x=100/pt=HWPUNIT)."""
    return int(round(pt * 50.0))


def _inlines_plain_text(inlines: list[InlineNode]) -> str:
    parts: list[str] = []
    for n in inlines:
        if isinstance(n, TextRun):
            parts.append(n.text)
        elif isinstance(n, InlineMath):
            parts.append(f"${n.latex}$")
        elif isinstance(n, LineBreak):
            parts.append(" ")
    return "".join(parts).strip()

_CALLOUT_COLORS: dict[str, str] = {
    "NOTE": "#2563EB",
    "TIP": "#16A34A",
    "IMPORTANT": "#7C3AED",
    "WARNING": "#D97706",
    "CAUTION": "#DC2626",
}

_XML_INVALID_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _hp(tag: str) -> str:
    return f"{{{HP_NS}}}{tag}"


def _hh(tag: str) -> str:
    return f"{{{HH_NS}}}{tag}"


def _hc(tag: str) -> str:
    return f"{{{HC_NS}}}{tag}"


def _clean_xml_text(text: str) -> str:
    """Strip control characters disallowed in XML 1.0."""
    return _XML_INVALID_RE.sub("", text)


def _load_image_for_hwpx(
    resolved_path: Path | None,
    src: str,
) -> tuple[bytes, str, int, int, float, float] | None:
    """Load and normalize an image file for HWPX embedding.

    Returns ``(img_bytes, fmt, px_w, px_h, dpi_x, dpi_y)`` or ``None`` if missing/unreadable.
    Converts WebP, SVG (via cairosvg if available), BMP, TIFF, GIF, etc. into PNG.
    """
    if resolved_path is None or not resolved_path.is_file():
        return None

    suffix = resolved_path.suffix.lower()

    # Handle SVG via optional cairosvg rasterizer
    if suffix == ".svg":
        try:
            import cairosvg  # type: ignore[import-not-found]
            from PIL import Image

            png_bytes = cairosvg.svg2png(url=str(resolved_path), scale=2.0)
            with Image.open(io.BytesIO(png_bytes)) as im:
                px_w, px_h = im.size
            return png_bytes, "png", px_w, px_h, 192.0, 192.0
        except Exception:
            return None

    try:
        from PIL import Image

        raw_bytes = resolved_path.read_bytes()
        with Image.open(io.BytesIO(raw_bytes)) as im:
            px_w, px_h = im.size
            dpi_info = im.info.get("dpi")
            dpi_x = DEFAULT_DPI
            dpi_y = DEFAULT_DPI
            if isinstance(dpi_info, (tuple, list)) and len(dpi_info) >= 2:
                try:
                    dx, dy = float(dpi_info[0]), float(dpi_info[1])
                    if 36.0 <= dx <= 1200.0 and 36.0 <= dy <= 1200.0:
                        dpi_x, dpi_y = dx, dy
                except (TypeError, ValueError):
                    pass

            pil_fmt = (im.format or "").upper()
            if pil_fmt == "PNG" and suffix == ".png":
                return raw_bytes, "png", px_w, px_h, dpi_x, dpi_y
            if pil_fmt == "JPEG" and suffix in (".jpg", ".jpeg") and im.mode in ("RGB", "L"):
                return raw_bytes, "jpg", px_w, px_h, dpi_x, dpi_y

            # Convert WebP / GIF / BMP / TIFF / RGBA-JPEG / other formats to PNG
            converted = im.convert("RGBA") if im.mode in ("P", "LA", "RGBA", "PA") else im.convert("RGB")
            buf = io.BytesIO()
            converted.save(buf, format="PNG")
            return buf.getvalue(), "png", px_w, px_h, dpi_x, dpi_y
    except Exception:
        return None


def _estimate_inlines_char_weight(inlines: list[InlineNode]) -> float:
    """Rough visual character width weight for table column sizing."""
    total = 0.0
    for node in inlines:
        if isinstance(node, TextRun):
            for ch in node.text:
                total += 1.6 if ord(ch) > 127 else 1.0
        elif isinstance(node, InlineMath):
            total += max(4.0, len(node.latex) * 0.75)
        elif isinstance(node, InlineImage):
            total += 8.0
        elif isinstance(node, LineBreak):
            total += 1.0
    return max(2.0, total)


def _compute_column_widths(table: TableBlock, num_cols: int, total_width: int) -> list[int]:
    """Compute balanced column widths summing exactly to ``total_width``."""
    if num_cols <= 0:
        return []
    if num_cols == 1:
        return [total_width]

    weights = [4.0] * num_cols
    all_rows: list[list[TableCell]] = []
    if table.headers:
        all_rows.append(table.headers)
    all_rows.extend(table.rows)

    for row in all_rows:
        for ci in range(min(num_cols, len(row))):
            w = _estimate_inlines_char_weight(row[ci].inlines)
            # Softly cap extreme outliers so one long cell doesn't crush sibling columns
            weights[ci] = max(weights[ci], min(w, 48.0))

    # Apply mild sub-linear compression for balanced readability
    adj = [w ** 0.75 for w in weights]
    s = sum(adj) or float(num_cols)
    min_col = max(2400, int(total_width * 0.10))
    if min_col * num_cols > total_width:
        min_col = total_width // num_cols

    raw_widths = [max(min_col, int(round(total_width * (a / s)))) for a in adj]
    # Normalize to exact sum == total_width
    scale = total_width / float(sum(raw_widths))
    widths = [max(min_col, int(round(w * scale))) for w in raw_widths]
    diff = total_width - sum(widths)
    if diff != 0:
        # Adjust widest column (or last column) so sum is exact
        idx = max(range(num_cols), key=lambda i: widths[i])
        widths[idx] = max(1200, widths[idx] + diff)
    return widths


class _HwpxBuilder:
    """Builds a validated HWPX document from DocumentIR using a shared StyleProfile."""

    def __init__(
        self,
        eq_mode: Literal["native", "image"] = "native",
        style_profile: StyleProfile | None = None,
        template_path: Path | None = None,
    ) -> None:
        self.eq_mode = eq_mode
        self.template_path = template_path
        if style_profile is not None:
            self.profile = style_profile
        elif template_path is not None and template_path.is_file():
            self.profile = StyleProfile.from_hwpx(template_path)
        else:
            self.profile = StyleProfile.preset("tech_report")
        self.doc = self._open_base_document(template_path)
        self.header = self.doc.headers[0]
        self.section = self.doc.sections[0]
        self._obj_id_seq = self._compute_initial_obj_id_seq()
        self._table_counter = 0
        self._figure_counter = 0

        # When starting from a reference .hwpx template, clear sample body paragraphs while
        # preserving <hp:secPr> + <hp:ctrl> (header/footer/page numbers/columns).
        if template_path is not None and template_path.is_file():
            self._prepare_template_section()

        # Preserve initial paragraph so its <hp:secPr> and template <hp:ctrl> are NEVER stripped
        self._initial_p: LET._Element | None = self.section.element.find(_hp("p"))
        self._used_initial_p = False

        # Caches for header.xml definitions
        self._font_cache: dict[str, str] = {}
        self._char_pr_cache: dict[tuple, str] = {}
        self._para_pr_cache: dict[tuple, str] = {}
        self._border_fill_cache: dict[tuple, str] = {}
        # Named HWP F6 styles: style_key -> (style_id, para_pr_id, char_pr_id, font_ref, spec)
        self._registered_styles: dict[str, tuple[str, str, str, str, ParagraphStyleSpec]] = {}

        # Apply page margins (Stage 1: from profile; Stage 2 template keeps template margins unless overridden)
        self._printable_width = A4_PRINTABLE_WIDTH
        self._printable_height = A4_PRINTABLE_HEIGHT
        self._apply_page_style()

        # Pre-resolve fonts & register all 6 core + custom_styles into <hh:styles> (HWP F6 styles)
        self._register_profile_styles()

        # Pre-resolve table & code border fills driven by StyleProfile
        ts = self.profile.table
        b_width = f"{ts.border_width_mm:.2f} mm"
        self._table_body_bf = self._ensure_border_fill(
            border_color=ts.border_color,
            border_width=b_width,
            fill_color="none",
            all_sides=True,
        )
        self._table_stripe_bf = (
            self._ensure_border_fill(
                border_color=ts.border_color,
                border_width=b_width,
                fill_color=ts.stripe_bg,
                all_sides=True,
            )
            if ts.stripe_bg and ts.stripe_bg.lower() not in ("none", "#ffffff")
            else self._table_body_bf
        )
        self._table_header_bf = (
            self._ensure_border_fill(
                border_color=ts.border_color,
                border_width=b_width,
                fill_color=ts.header_bg,
                all_sides=True,
            )
            if ts.header_bg and ts.header_bg.lower() != "none"
            else self._table_body_bf
        )
        self._code_box_bf = self._ensure_border_fill(
            border_color="#CBD5E1",
            border_width="0.12 mm",
            fill_color="#F8FAFC",
            all_sides=True,
        )

    @staticmethod
    def _open_base_document(template_path: Path | None) -> HwpxDocument:
        """Open a blank Skeleton or a Stage-2 reference .hwpx template."""
        if template_path is not None and template_path.is_file():
            return HwpxDocument.open(str(template_path))
        return HwpxDocument.new()

    def _compute_initial_obj_id_seq(self) -> int:
        """Ensure monotonic object IDs never collide with existing template shape/pic/table IDs."""
        max_id = 100000
        for el in self.section.element.iter():
            for attr in ("id", "instid"):
                val = el.get(attr)
                if val and val.isdigit():
                    num = int(val)
                    if num < 2_000_000_000:
                        max_id = max(max_id, num)
        return max_id + 100

    @staticmethod
    def _is_chrome_run(run_el: LET._Element) -> bool:
        """Return True if a <hp:run> holds section/header/footer/pageNum chrome."""
        if run_el.tag != _hp("run"):
            return False
        if run_el.find(_hp("secPr")) is not None:
            return True
        for ctrl in run_el.findall(_hp("ctrl")):
            for child in ctrl:
                local = child.tag.split("}", 1)[-1]
                if local in ("colPr", "header", "footer", "pageNumPos", "pageHiding", "newNum", "autoNum"):
                    return True
        return False

    def _prepare_template_section(self) -> None:
        """Strip sample body paragraphs from a reference .hwpx template while keeping page chrome."""
        sec_el = self.section.element
        all_ps = sec_el.findall(_hp("p"))
        if not all_ps:
            return

        first_p = all_ps[0]
        preserved_runs: list[LET._Element] = []

        for p in all_ps:
            for child in list(p):
                if self._is_chrome_run(child):
                    # Keep ONLY secPr and chrome ctrl elements inside the preserved run
                    clean_run = LET.Element(_hp("run"), dict(child.attrib))
                    for sub in child:
                        if sub.tag == _hp("secPr") or sub.tag == _hp("ctrl"):
                            clean_run.append(deepcopy(sub))
                    if len(clean_run) > 0:
                        preserved_runs.append(clean_run)

        # Remove all extra paragraphs beyond first_p
        for extra_p in all_ps[1:]:
            sec_el.remove(extra_p)

        # Replace children of first_p with preserved chrome runs only
        for child in list(first_p):
            first_p.remove(child)
        for prun in preserved_runs:
            first_p.append(prun)

        self.section.mark_dirty()

    def _apply_page_style(self) -> None:
        """Apply StyleProfile.page margins to <hp:pagePr> and compute printable box."""
        sec_pr = self.section.element.find(f".//{_hp('secPr')}")
        if sec_pr is None:
            return
        page_pr = sec_pr.find(_hp("pagePr"))
        if page_pr is None:
            return

        if self.template_path is None:
            pg = self.profile.page
            w_hu = _mm_to_hwpunit(pg.width_mm)
            h_hu = _mm_to_hwpunit(pg.height_mm)
            page_pr.set("width", str(w_hu))
            page_pr.set("height", str(h_hu))
            m_el = page_pr.find(_hp("margin"))
            if m_el is not None:
                m_el.set("left", str(_mm_to_hwpunit(pg.margin_left_mm)))
                m_el.set("right", str(_mm_to_hwpunit(pg.margin_right_mm)))
                m_el.set("top", str(_mm_to_hwpunit(pg.margin_top_mm)))
                m_el.set("bottom", str(_mm_to_hwpunit(pg.margin_bottom_mm)))
                m_el.set("header", str(_mm_to_hwpunit(pg.margin_header_mm)))
                m_el.set("footer", str(_mm_to_hwpunit(pg.margin_footer_mm)))
            self.section.mark_dirty()

        # Always compute exact printable area from active <hp:pagePr>
        try:
            pw = int(page_pr.get("width", "59528"))
            ph = int(page_pr.get("height", "84186"))
            m_el = page_pr.find(_hp("margin"))
            if m_el is not None:
                ml = int(m_el.get("left", "8504"))
                mr = int(m_el.get("right", "8504"))
                mt = int(m_el.get("top", "5668"))
                mb = int(m_el.get("bottom", "4252"))
                mh = int(m_el.get("header", "4252"))
                mf = int(m_el.get("footer", "4252"))
                self._printable_width = max(15000, pw - ml - mr)
                self._printable_height = max(20000, ph - mt - mb - mh - mf)
        except ValueError:
            pass

    def _ensure_font(self, font_name: str) -> str:
        """Ensure *font_name* exists in all 7 <hh:fontface> language groups and return its font ID."""
        clean_name = (font_name or "").strip() or "맑은 고딕"
        if clean_name in self._font_cache:
            return self._font_cache[clean_name]

        ffs = self.header.element.find(f".//{_hh('fontfaces')}")
        if ffs is None:
            self._font_cache[clean_name] = "0"
            return "0"

        face_groups = ffs.findall(_hh("fontface"))
        if not face_groups:
            self._font_cache[clean_name] = "0"
            return "0"

        # Check if font already exists in HANGUL (or first) group
        hangul_grp = next((g for g in face_groups if g.get("lang") == "HANGUL"), face_groups[0])
        for f_el in hangul_grp.findall(_hh("font")):
            if (f_el.get("face") or "").strip() == clean_name:
                fid = f_el.get("id") or "0"
                self._font_cache[clean_name] = fid
                return fid

        # Compute next common ID across all 7 language groups
        max_id = -1
        for g in face_groups:
            for f_el in g.findall(_hh("font")):
                try:
                    max_id = max(max_id, int(f_el.get("id", "0")))
                except ValueError:
                    pass
        new_id = str(max_id + 1)
        is_serif = any(k in clean_name for k in ("명조", "바탕", "Batang", "Serif", "Times"))
        family_type = "FCAT_MYUNGJO" if is_serif else "FCAT_GOTHIC"

        for g in face_groups:
            f_el = LET.SubElement(
                g,
                _hh("font"),
                {
                    "id": new_id,
                    "face": clean_name,
                    "type": "TTF",
                    "isEmbedded": "0",
                },
            )
            LET.SubElement(
                f_el,
                _hh("typeInfo"),
                {
                    "familyType": family_type,
                    "weight": "6",
                    "proportion": "4",
                    "contrast": "0",
                    "strokeVariation": "1",
                    "armStyle": "1",
                    "letterform": "1",
                    "midline": "1",
                    "xHeight": "1",
                },
            )
            g.set("fontCnt", str(len(g.findall(_hh("font")))))

        self.header.mark_dirty()
        self._font_cache[clean_name] = new_id
        return new_id

    def _ensure_named_style(
        self,
        *,
        name: str,
        eng_name: str,
        para_pr_id: str,
        char_pr_id: str,
        next_style_id: str | None = None,
    ) -> str:
        """Register or update a named <hh:style> in header.xml so Hangul F6 shows it cleanly."""
        styles_el = self.header.element.find(f".//{_hh('styles')}")
        if styles_el is None:
            return "0"

        existing_styles = styles_el.findall(_hh("style"))
        for st in existing_styles:
            if (st.get("name") or "").strip() == name:
                st.set("paraPrIDRef", para_pr_id)
                st.set("charPrIDRef", char_pr_id)
                if next_style_id is not None:
                    st.set("nextStyleIDRef", next_style_id)
                self.header.mark_dirty()
                return st.get("id") or "0"

        max_id = -1
        for st in existing_styles:
            try:
                max_id = max(max_id, int(st.get("id", "0")))
            except ValueError:
                pass
        new_id = str(max_id + 1)
        LET.SubElement(
            styles_el,
            _hh("style"),
            {
                "id": new_id,
                "type": "PARA",
                "name": name,
                "engName": eng_name or name,
                "paraPrIDRef": para_pr_id,
                "charPrIDRef": char_pr_id,
                "nextStyleIDRef": next_style_id or new_id,
                "langID": "1042",
                "lockForm": "0",
            },
        )
        styles_el.set("itemCnt", str(len(styles_el.findall(_hh("style")))))
        self.header.mark_dirty()
        return new_id

    def _register_profile_styles(self) -> None:
        """Create charPr/paraPr and register every StyleProfile style as a real Hangul F6 style."""
        body_style_id: str | None = None
        for key, spec in self.profile.all_named_paragraph_styles():
            font_ref = self._ensure_font(spec.font)
            char_pr_id = self._ensure_char_pr(
                height=_pt_to_char_height(spec.size_pt),
                bold=spec.bold,
                italic=spec.italic,
                underline=spec.underline,
                strike=spec.strike,
                color=spec.color,
                font_ref=font_ref,
                shade=spec.shade_color,
            )
            para_pr_id = self._ensure_para_pr(
                align=spec.align,
                left_margin=_pt_to_para_case_unit(spec.left_indent_pt),
                right_margin=_pt_to_para_case_unit(spec.right_indent_pt),
                first_line_indent=_pt_to_para_case_unit(spec.first_line_indent_pt),
                prev_space=_pt_to_para_case_unit(spec.space_before_pt),
                next_space=_pt_to_para_case_unit(spec.space_after_pt),
                line_spacing=spec.line_spacing,
                keep_with_next=spec.keep_with_next,
            )
            style_id = self._ensure_named_style(
                name=spec.name,
                eng_name=spec.eng_name,
                para_pr_id=para_pr_id,
                char_pr_id=char_pr_id,
                next_style_id=body_style_id if key != "body" else None,
            )
            if key == "body":
                body_style_id = style_id
            self._registered_styles[key] = (style_id, para_pr_id, char_pr_id, font_ref, spec)

    # ------------------------------------------------------------------
    # ID & Header Style Management
    # ------------------------------------------------------------------

    def _next_obj_id(self) -> str:
        self._obj_id_seq += 1
        return str(self._obj_id_seq)

    def _ensure_char_pr(
        self,
        *,
        height: int = 1000,
        bold: bool = False,
        italic: bool = False,
        underline: bool = False,
        strike: bool = False,
        color: str = "#000000",
        font_ref: str = "1",
        shade: str = "none",
    ) -> str:
        key = (height, bold, italic, underline, strike, color.upper(), font_ref, shade.upper())
        if key in self._char_pr_cache:
            return self._char_pr_cache[key]

        # Fast path for exact default body charPr id="0"
        if (
            height == 1000
            and not bold
            and not italic
            and not underline
            and not strike
            and color.upper() == "#000000"
            and font_ref == "1"
            and shade.lower() == "none"
        ):
            self._char_pr_cache[key] = "0"
            return "0"

        def predicate(el: LET._Element) -> bool:
            if el.get("height") != str(height):
                return False
            if (el.get("textColor") or "#000000").upper() != color.upper():
                return False
            if (el.get("shadeColor") or "none").upper() != shade.upper():
                return False
            fr = el.find(_hh("fontRef"))
            if fr is None or fr.get("hangul") != font_ref or fr.get("latin") != font_ref:
                return False
            has_bold = el.find(_hh("bold")) is not None
            has_italic = el.find(_hh("italic")) is not None
            ul = el.find(_hh("underline"))
            has_ul = ul is not None and (ul.get("type") or "NONE").upper() != "NONE"
            st = el.find(_hh("strikeout"))
            has_st = st is not None and (st.get("shape") or "NONE").upper() != "NONE"
            return (
                has_bold == bold
                and has_italic == italic
                and has_ul == underline
                and has_st == strike
            )

        def modifier(el: LET._Element) -> None:
            el.set("height", str(height))
            el.set("textColor", color)
            el.set("shadeColor", shade)

            fr = el.find(_hh("fontRef"))
            if fr is not None:
                for attr in ("hangul", "latin", "hanja", "japanese", "other", "symbol", "user"):
                    fr.set(attr, font_ref)

            # Remove existing style flag children so we re-insert in canonical OWPML order
            for tag in ("italic", "bold", "underline", "strikeout", "outline", "shadow"):
                for existing in list(el.findall(_hh(tag))):
                    el.remove(existing)

            if italic:
                LET.SubElement(el, _hh("italic"))
            if bold:
                LET.SubElement(el, _hh("bold"))

            ul_el = LET.SubElement(el, _hh("underline"))
            ul_el.set("type", "BOTTOM" if underline else "NONE")
            ul_el.set("shape", "SOLID")
            ul_el.set("color", color if underline else "#000000")

            st_el = LET.SubElement(el, _hh("strikeout"))
            st_el.set("shape", "SOLID" if strike else "NONE")
            st_el.set("color", color if strike else "#000000")

            out_el = LET.SubElement(el, _hh("outline"))
            out_el.set("type", "NONE")

            sh_el = LET.SubElement(el, _hh("shadow"))
            sh_el.set("type", "NONE")
            sh_el.set("color", "#C0C0C0")
            sh_el.set("offsetX", "10")
            sh_el.set("offsetY", "10")

        el = self.header.ensure_char_property(
            predicate=predicate,
            modifier=modifier,
            base_char_pr_id="0",
        )
        cid = el.get("id") or "0"
        self._char_pr_cache[key] = cid
        return cid

    def _ensure_border_fill(
        self,
        *,
        border_color: str = "#CBD5E1",
        border_width: str = "0.12 mm",
        fill_color: str = "none",
        all_sides: bool = False,
        left_only: bool = False,
        left_color: str | None = None,
        left_width: str = "0.5 mm",
    ) -> str:
        key = (
            border_color.upper(),
            border_width,
            fill_color.upper(),
            all_sides,
            left_only,
            (left_color or "").upper(),
            left_width,
        )
        if key in self._border_fill_cache:
            return self._border_fill_cache[key]

        bfs = self.header.element.find(f".//{_hh('borderFills')}")
        if bfs is None:
            return "2"

        existing_ids: list[int] = []
        base_bf: LET._Element | None = None
        for bf in bfs.findall(_hh("borderFill")):
            try:
                existing_ids.append(int(bf.get("id", "0")))
            except ValueError:
                pass
            if bf.get("id") == "2":
                base_bf = bf
        if base_bf is None:
            base_bf = bfs.find(_hh("borderFill"))
        if base_bf is None:
            return "2"

        new_id = str(max(existing_ids, default=0) + 1)
        new_bf = deepcopy(base_bf)
        new_bf.set("id", new_id)

        def set_side(tag: str, btype: str, width: str, color: str) -> None:
            el = new_bf.find(_hh(tag))
            if el is None:
                el = LET.SubElement(new_bf, _hh(tag))
            el.set("type", btype)
            el.set("width", width)
            el.set("color", color)

        if all_sides:
            for side in ("leftBorder", "rightBorder", "topBorder", "bottomBorder"):
                set_side(side, "SOLID", border_width, border_color)
        elif left_only:
            set_side("leftBorder", "SOLID", left_width, left_color or border_color)
            for side in ("rightBorder", "topBorder", "bottomBorder"):
                set_side(side, "NONE", "0.1 mm", "#000000")
        else:
            for side in ("leftBorder", "rightBorder", "topBorder", "bottomBorder"):
                set_side(side, "NONE", "0.1 mm", "#000000")

        diag = new_bf.find(_hh("diagonal"))
        if diag is not None:
            diag.set("type", "NONE")

        # Update or add fillBrush
        fb = new_bf.find(_hc("fillBrush"))
        if fb is None:
            fb = LET.SubElement(new_bf, _hc("fillBrush"))
        wb = fb.find(_hc("winBrush"))
        if wb is None:
            wb = LET.SubElement(fb, _hc("winBrush"))
        wb.set("faceColor", fill_color)
        wb.set("hatchColor", "#999999")
        wb.set("alpha", "0")

        bfs.append(new_bf)
        bfs.set("itemCnt", str(len(bfs.findall(_hh("borderFill")))))
        self.header.mark_dirty()
        self._border_fill_cache[key] = new_id
        return new_id

    def _ensure_para_pr(
        self,
        *,
        align: str = "JUSTIFY",
        left_margin: int = 0,
        right_margin: int = 0,
        first_line_indent: int = 0,
        prev_space: int = 0,
        next_space: int = 200,
        line_spacing: int = 160,
        border_fill_id: str = "2",
        keep_with_next: bool = False,
        connect_border: bool = False,
        border_offset_lr: int = 0,
        border_offset_tb: int = 0,
    ) -> str:
        key = (
            align,
            left_margin,
            right_margin,
            first_line_indent,
            prev_space,
            next_space,
            line_spacing,
            border_fill_id,
            keep_with_next,
            connect_border,
            border_offset_lr,
            border_offset_tb,
        )
        if key in self._para_pr_cache:
            return self._para_pr_cache[key]

        pps = self.header.element.find(f".//{_hh('paraProperties')}")
        if pps is None:
            return "0"

        existing_ids: list[int] = []
        base_pp: LET._Element | None = None
        for pp in pps.findall(_hh("paraPr")):
            try:
                existing_ids.append(int(pp.get("id", "0")))
            except ValueError:
                pass
            if pp.get("id") == "0":
                base_pp = pp
        if base_pp is None:
            base_pp = pps.find(_hh("paraPr"))
        if base_pp is None:
            return "0"

        new_id = str(max(existing_ids, default=0) + 1)
        new_pp = deepcopy(base_pp)
        new_pp.set("id", new_id)

        align_el = new_pp.find(_hh("align"))
        if align_el is not None:
            align_el.set("horizontal", align)
            align_el.set("vertical", "BASELINE")

        brk_el = new_pp.find(_hh("breakSetting"))
        if brk_el is not None:
            brk_el.set("keepWithNext", "1" if keep_with_next else "0")

        # Update margins & lineSpacing in both hp:case (HwpUnitChar: 1x) and hp:default (HWPUNIT: 2x)
        sw = new_pp.find(_hp("switch"))
        if sw is not None:
            for branch in list(sw):
                mult = 1 if branch.tag == _hp("case") else 2
                margin_el = branch.find(_hh("margin"))
                if margin_el is not None:
                    vals = {
                        "intent": first_line_indent * mult,
                        "left": left_margin * mult,
                        "right": right_margin * mult,
                        "prev": prev_space * mult,
                        "next": next_space * mult,
                    }
                    for mtag, mval in vals.items():
                        mel = margin_el.find(_hc(mtag))
                        if mel is not None:
                            mel.set("value", str(mval))
                            mel.set("unit", "HWPUNIT")
                ls_el = branch.find(_hh("lineSpacing"))
                if ls_el is not None:
                    ls_el.set("type", "PERCENT")
                    ls_el.set("value", str(line_spacing))
                    ls_el.set("unit", "HWPUNIT")

        brd_el = new_pp.find(_hh("border"))
        if brd_el is not None:
            brd_el.set("borderFillIDRef", border_fill_id)
            brd_el.set("offsetLeft", str(border_offset_lr))
            brd_el.set("offsetRight", str(border_offset_lr))
            brd_el.set("offsetTop", str(border_offset_tb))
            brd_el.set("offsetBottom", str(border_offset_tb))
            brd_el.set("connect", "1" if connect_border else "0")
            brd_el.set("ignoreMargin", "0")

        pps.append(new_pp)
        pps.set("itemCnt", str(len(pps.findall(_hh("paraPr")))))
        self.header.mark_dirty()
        self._para_pr_cache[key] = new_id
        return new_id

    # ------------------------------------------------------------------
    # Paragraph Allocation (preserving <hp:secPr> in initial paragraph)
    # ------------------------------------------------------------------

    def _alloc_paragraph(self, para_pr_id: str = "0", style_id: str = "0") -> LET._Element:
        """Return a fresh <hp:p>, reusing first <hp:p> while preserving <hp:secPr> & template <hp:ctrl>."""
        if not self._used_initial_p and self._initial_p is not None:
            self._used_initial_p = True
            p = self._initial_p
            p.set("paraPrIDRef", para_pr_id)
            p.set("styleIDRef", style_id)
            # Keep ONLY chrome runs (<hp:secPr>, header/footer/pageNum <hp:ctrl>)
            for child in list(p):
                if self._is_chrome_run(child):
                    continue
                p.remove(child)
            self.section.mark_dirty()
            return p

        p = LET.SubElement(
            self.section.element,
            _hp("p"),
            {
                "id": "0",
                "paraPrIDRef": para_pr_id,
                "styleIDRef": style_id,
                "pageBreak": "0",
                "columnBreak": "0",
                "merged": "0",
            },
        )
        self.section.mark_dirty()
        return p

    @classmethod
    def _ensure_paragraph_has_content_run(cls, p_el: LET._Element, default_char_pr_id: str = "0") -> None:
        has_content = any(
            child.tag == _hp("run") and not cls._is_chrome_run(child)
            for child in p_el
        )
        if not has_content:
            run = LET.SubElement(p_el, _hp("run"), {"charPrIDRef": default_char_pr_id})
            LET.SubElement(run, _hp("t"))

    # ------------------------------------------------------------------
    # Native OWPML <hp:equation> and <hp:pic> Builders
    # ------------------------------------------------------------------

    def _build_equation_element(
        self,
        latex: str,
        *,
        base_unit: int = 1000,
        max_width: int = 42000,
    ) -> LET._Element:
        """Build a canonical OWPML <hp:equation> element with strict child order."""
        script = _clean_xml_text(latex_to_hwp_script(latex))
        width, height, baseline = estimate_hwp_equation_box(
            latex,
            base_unit=base_unit,
            max_width=max_width,
        )
        obj_id = self._next_obj_id()

        eq = LET.Element(
            _hp("equation"),
            {
                "id": obj_id,
                "zOrder": "0",
                "numberingType": "EQUATION",
                "textWrap": "TOP_AND_BOTTOM",
                "textFlow": "BOTH_SIDES",
                "lock": "0",
                "dropcapstyle": "None",
                "version": "Equation Version 60",
                "baseLine": str(baseline),
                "textColor": "#000000",
                "baseUnit": str(base_unit),
                "lineMode": "CHAR",
                "font": "HYhwpEQ",
            },
        )
        # Strict OWPML child order: sz -> pos -> outMargin -> shapeComment -> script
        LET.SubElement(
            eq,
            _hp("sz"),
            {
                "width": str(width),
                "widthRelTo": "ABSOLUTE",
                "height": str(height),
                "heightRelTo": "ABSOLUTE",
                "protect": "0",
            },
        )
        LET.SubElement(
            eq,
            _hp("pos"),
            {
                "treatAsChar": "1",
                "affectLSpacing": "0",
                "flowWithText": "1",
                "allowOverlap": "0",
                "holdAnchorAndSO": "0",
                "vertRelTo": "PARA",
                "horzRelTo": "PARA",
                "vertAlign": "TOP",
                "horzAlign": "LEFT",
                "vertOffset": "0",
                "horzOffset": "0",
            },
        )
        LET.SubElement(
            eq,
            _hp("outMargin"),
            {"left": "56", "right": "56", "top": "0", "bottom": "0"},
        )
        comment = LET.SubElement(eq, _hp("shapeComment"))
        comment.text = "수식입니다."
        script_el = LET.SubElement(eq, _hp("script"))
        script_el.text = script
        return eq

    def _embed_image(self, image_data: bytes, image_format: str) -> str:
        """Embed image bytes into BinData/ and register <opf:item ... isEmbeded="1"/> in content.hpf."""
        fmt = image_format.lower().lstrip(".")
        if fmt == "jpeg":
            fmt = "jpg"
        media_map = {
            "png": "image/png",
            "jpg": "image/jpeg",
            "gif": "image/gif",
            "bmp": "image/bmp",
        }
        media_type = media_map.get(fmt, f"image/{fmt}")

        manifest_el = self.doc.package._manifest_element()
        opf_ns = "http://www.idpf.org/2007/opf/"
        existing_ids = {
            el.get("id", "")
            for el in manifest_el.findall(f"{{{opf_ns}}}item")
        }
        idx = 1
        while f"image{idx}" in existing_ids:
            idx += 1
        item_id = f"image{idx}"
        href = f"BinData/{item_id}.{fmt}"

        # 1) Write binary image payload into ZIP package
        self.doc.package.write(href, image_data)

        # 2) Register manifest item WITH Hancom-required isEmbeded="1" attribute
        new_item = manifest_el.makeelement(
            f"{{{opf_ns}}}item",
            {
                "id": item_id,
                "href": href,
                "media-type": media_type,
                "isEmbeded": "1",
            },
        )
        manifest_el.append(new_item)
        self.doc.package._persist_manifest()
        return item_id

    def _build_pic_element(
        self,
        bin_item_id: str,
        px_w: int,
        px_h: int,
        *,
        dpi_x: float = DEFAULT_DPI,
        dpi_y: float = DEFAULT_DPI,
        max_width: int = A4_PRINTABLE_WIDTH,
        max_height: int = A4_PRINTABLE_HEIGHT,
    ) -> LET._Element:
        """Build a Hancom-compatible OWPML <hp:pic> element verified against HWP Viewer."""
        org_w = max(100, int(round((px_w / max(1.0, dpi_x)) * HWPUNIT_PER_INCH)))
        org_h = max(100, int(round((px_h / max(1.0, dpi_y)) * HWPUNIT_PER_INCH)))

        scale = min(1.0, max_width / float(org_w), max_height / float(org_h))
        cur_w = max(100, int(round(org_w * scale)))
        cur_h = max(100, int(round(org_h * scale)))

        obj_id = self._next_obj_id()
        pic = LET.Element(
            _hp("pic"),
            {
                "id": obj_id,
                "zOrder": "0",
                "numberingType": "NONE",
                "textWrap": "TOP_AND_BOTTOM",
                "textFlow": "BOTH_SIDES",
                "lock": "0",
                "dropcapstyle": "None",
                "href": "",
                "groupLevel": "0",
                "instid": obj_id,
                "reverse": "0",
            },
        )
        LET.SubElement(pic, _hp("offset"), {"x": "0", "y": "0"})
        LET.SubElement(pic, _hp("orgSz"), {"width": str(cur_w), "height": str(cur_h)})
        LET.SubElement(pic, _hp("curSz"), {"width": str(cur_w), "height": str(cur_h)})
        LET.SubElement(pic, _hp("flip"), {"horizontal": "0", "vertical": "0"})
        LET.SubElement(
            pic,
            _hp("rotationInfo"),
            {
                "angle": "0",
                "centerX": "0",
                "centerY": "0",
                "rotateimage": "1",
            },
        )

        rendering = LET.SubElement(pic, _hp("renderingInfo"))
        LET.SubElement(
            rendering,
            _hc("transMatrix"),
            {"e1": "1", "e2": "0", "e3": "0", "e4": "0", "e5": "1", "e6": "0"},
        )
        LET.SubElement(
            rendering,
            _hc("scaMatrix"),
            {"e1": "1", "e2": "0", "e3": "0", "e4": "0", "e5": "1", "e6": "0"},
        )
        LET.SubElement(
            rendering,
            _hc("rotMatrix"),
            {"e1": "1", "e2": "0", "e3": "0", "e4": "0", "e5": "1", "e6": "0"},
        )

        LET.SubElement(
            pic,
            _hc("img"),
            {
                "binaryItemIDRef": bin_item_id,
                "bright": "0",
                "contrast": "0",
                "effect": "REAL_PIC",
                "alpha": "0",
            },
        )

        img_rect = LET.SubElement(pic, _hp("imgRect"))
        LET.SubElement(img_rect, _hc("pt0"), {"x": "0", "y": "0"})
        LET.SubElement(img_rect, _hc("pt1"), {"x": str(cur_w), "y": "0"})
        LET.SubElement(img_rect, _hc("pt2"), {"x": str(cur_w), "y": str(cur_h)})
        LET.SubElement(img_rect, _hc("pt3"), {"x": "0", "y": str(cur_h)})

        LET.SubElement(
            pic,
            _hp("imgClip"),
            {"left": "0", "right": "0", "top": "0", "bottom": "0"},
        )
        LET.SubElement(
            pic,
            _hp("inMargin"),
            {"left": "0", "right": "0", "top": "0", "bottom": "0"},
        )
        LET.SubElement(
            pic,
            _hp("imgDim"),
            {"dimwidth": "0", "dimheight": "0"},
        )
        LET.SubElement(pic, _hp("effects"))
        LET.SubElement(
            pic,
            _hp("sz"),
            {
                "width": str(cur_w),
                "widthRelTo": "ABSOLUTE",
                "height": str(cur_h),
                "heightRelTo": "ABSOLUTE",
                "protect": "0",
            },
        )
        LET.SubElement(
            pic,
            _hp("pos"),
            {
                "treatAsChar": "1",
                "affectLSpacing": "0",
                "flowWithText": "1",
                "allowOverlap": "1",
                "holdAnchorAndSO": "0",
                "vertRelTo": "PARA",
                "horzRelTo": "COLUMN",
                "vertAlign": "TOP",
                "horzAlign": "LEFT",
                "vertOffset": "0",
                "horzOffset": "0",
            },
        )
        LET.SubElement(
            pic,
            _hp("outMargin"),
            {"left": "0", "right": "0", "top": "0", "bottom": "0"},
        )
        LET.SubElement(pic, _hp("shapeComment"))
        return pic

    def _append_math_to_paragraph(
        self,
        p_el: LET._Element,
        latex: str,
        *,
        display: bool = False,
        char_pr_id: str = "0",
        max_width: int = 42000,
    ) -> None:
        """Append native <hp:equation> (or high-DPI PNG <hp:pic> when eq_mode='image') to p_el."""
        if self.eq_mode == "image":
            rendered = render_latex_to_png(
                latex,
                fontsize=14 if display else 10,
                dpi=300,
                color="#000000",
            )
            if rendered is not None:
                png_bytes, px_w, px_h = rendered
                bin_id = self._embed_image(png_bytes, "png")
                pic_el = self._build_pic_element(
                    bin_id,
                    px_w,
                    px_h,
                    dpi_x=300.0,
                    dpi_y=300.0,
                    max_width=max_width,
                    max_height=18000 if display else 6000,
                )
                run = LET.SubElement(p_el, _hp("run"), {"charPrIDRef": char_pr_id})
                run.append(pic_el)
                self.section.mark_dirty()
                return

        eq_el = self._build_equation_element(
            latex,
            base_unit=1000,
            max_width=max_width,
        )
        run = LET.SubElement(p_el, _hp("run"), {"charPrIDRef": char_pr_id})
        run.append(eq_el)
        self.section.mark_dirty()

    # ------------------------------------------------------------------
    # Inline Node Rendering (shared across paragraphs, headings, lists, tables)
    # ------------------------------------------------------------------

    def _append_text_run(
        self,
        p_el: LET._Element,
        text: str,
        char_pr_id: str,
    ) -> None:
        cleaned = _clean_xml_text(text)
        run = LET.SubElement(p_el, _hp("run"), {"charPrIDRef": char_pr_id})
        t_el = LET.SubElement(run, _hp("t"))
        t_el.text = cleaned

    def _append_inlines(
        self,
        p_el: LET._Element,
        inlines: list[InlineNode],
        *,
        new_para_fn: Callable[[], LET._Element],
        base_height: int = 1000,
        base_color: str = "#000000",
        base_font_ref: str = "1",
        force_bold: bool = False,
        force_italic: bool = False,
        max_inline_width: int = 42000,
    ) -> LET._Element:
        """Render a list of InlineNode items into ``p_el`` (and new paragraphs on hard breaks)."""
        cur_p = p_el
        default_char_pr = self._ensure_char_pr(
            height=base_height,
            bold=force_bold,
            italic=force_italic,
            color=base_color,
            font_ref=base_font_ref,
        )

        for node in inlines:
            if isinstance(node, TextRun):
                if not node.text:
                    continue
                is_bold = force_bold or node.bold
                is_italic = force_italic or node.italic
                is_link = bool(node.link_url)
                if node.code:
                    cid = self._ensure_char_pr(
                        height=max(850, base_height - 50),
                        bold=is_bold,
                        italic=is_italic,
                        underline=is_link,
                        strike=node.strike,
                        color="#0563C1" if is_link else "#1E3A5F",
                        font_ref="0",
                        shade="#F1F5F9",
                    )
                else:
                    cid = self._ensure_char_pr(
                        height=base_height,
                        bold=is_bold,
                        italic=is_italic,
                        underline=is_link,
                        strike=node.strike,
                        color="#0563C1" if is_link else base_color,
                        font_ref=base_font_ref,
                    )
                self._append_text_run(cur_p, node.text, cid)

            elif isinstance(node, InlineMath):
                self._append_math_to_paragraph(
                    cur_p,
                    node.latex,
                    display=False,
                    char_pr_id=default_char_pr,
                    max_width=max_inline_width,
                )

            elif isinstance(node, LineBreak):
                if node.hard:
                    self._ensure_paragraph_has_content_run(cur_p, default_char_pr)
                    cur_p = new_para_fn()
                else:
                    self._append_text_run(cur_p, " ", default_char_pr)

            elif isinstance(node, InlineImage):
                loaded = _load_image_for_hwpx(node.resolved_path, node.src)
                if loaded is None:
                    placeholder_cid = self._ensure_char_pr(
                        height=max(850, base_height - 50),
                        italic=True,
                        color="#64748B",
                        font_ref=base_font_ref,
                    )
                    self._append_text_run(cur_p, f"[Image not found: {node.src}]", placeholder_cid)
                else:
                    img_bytes, fmt, px_w, px_h, dpi_x, dpi_y = loaded
                    bin_id = self._embed_image(img_bytes, fmt)
                    pic_el = self._build_pic_element(
                        bin_id,
                        px_w,
                        px_h,
                        dpi_x=dpi_x,
                        dpi_y=dpi_y,
                        max_width=min(max_inline_width, A4_PRINTABLE_WIDTH),
                        max_height=18000,
                    )
                    run = LET.SubElement(cur_p, _hp("run"), {"charPrIDRef": default_char_pr})
                    run.append(pic_el)
                    self.section.mark_dirty()

        self._ensure_paragraph_has_content_run(cur_p, default_char_pr)
        return cur_p

    # ------------------------------------------------------------------
    # Block Renderers
    # ------------------------------------------------------------------

    def render_blocks(
        self,
        blocks: list[BlockNode],
        *,
        indent_left: int = 0,
        quote_border_fill: str | None = None,
    ) -> None:
        for block in blocks:
            self.render_block(
                block,
                indent_left=indent_left,
                quote_border_fill=quote_border_fill,
            )

    def render_block(
        self,
        block: BlockNode,
        *,
        indent_left: int = 0,
        quote_border_fill: str | None = None,
    ) -> None:
        if isinstance(block, HeadingBlock):
            self._render_heading(block, indent_left=indent_left, quote_border_fill=quote_border_fill)
        elif isinstance(block, ParagraphBlock):
            self._render_paragraph(block, indent_left=indent_left, quote_border_fill=quote_border_fill)
        elif isinstance(block, DisplayMathBlock):
            self._render_display_math(block, indent_left=indent_left, quote_border_fill=quote_border_fill)
        elif isinstance(block, TableBlock):
            self._render_table(block)
        elif isinstance(block, ImageBlock):
            self._render_image(block, indent_left=indent_left)
        elif isinstance(block, ListBlock):
            self._render_list(block, depth=0, base_indent=indent_left, quote_border_fill=quote_border_fill)
        elif isinstance(block, CodeBlock):
            self._render_code(block, indent_left=indent_left)
        elif isinstance(block, BlockQuoteBlock):
            self._render_blockquote(block, indent_left=indent_left)
        elif isinstance(block, HorizontalRuleBlock):
            self._render_hr(indent_left=indent_left)

    def _render_styled_inlines_block(
        self,
        inlines: list[InlineNode],
        *,
        style_key: str,
        spec: ParagraphStyleSpec,
        indent_left: int = 0,
        quote_border_fill: str | None = None,
    ) -> None:
        """Render a heading/paragraph/custom-style block bound to its registered Hangul F6 style."""
        reg = self._registered_styles.get(style_key)
        if reg is not None:
            style_id, base_para_pr, _, font_ref, _ = reg
        else:
            style_id = "0"
            font_ref = self._ensure_font(spec.font)
            base_para_pr = "0"

        if indent_left == 0 and not quote_border_fill and reg is not None:
            para_pr = base_para_pr
        else:
            para_pr = self._ensure_para_pr(
                align=spec.align,
                left_margin=_pt_to_para_case_unit(spec.left_indent_pt) + indent_left,
                right_margin=_pt_to_para_case_unit(spec.right_indent_pt),
                first_line_indent=_pt_to_para_case_unit(spec.first_line_indent_pt),
                prev_space=_pt_to_para_case_unit(spec.space_before_pt),
                next_space=_pt_to_para_case_unit(spec.space_after_pt),
                line_spacing=spec.line_spacing,
                border_fill_id=quote_border_fill or "2",
                keep_with_next=spec.keep_with_next,
                connect_border=bool(quote_border_fill),
                border_offset_lr=400 if quote_border_fill else 0,
                border_offset_tb=150 if quote_border_fill else 0,
            )

        p = self._alloc_paragraph(para_pr_id=para_pr, style_id=style_id)
        self._append_inlines(
            p,
            inlines,
            new_para_fn=lambda: self._alloc_paragraph(para_pr_id=para_pr, style_id=style_id),
            base_height=_pt_to_char_height(spec.size_pt),
            base_color="#334155" if (quote_border_fill and style_key == "body") else spec.color,
            base_font_ref=font_ref,
            force_bold=spec.bold,
            force_italic=spec.italic,
            max_inline_width=max(10000, self._printable_width - indent_left * 2),
        )

    def _render_caption_paragraph(
        self,
        caption_text: str,
        *,
        style_key: str,
        indent_left: int = 0,
    ) -> None:
        reg = self._registered_styles.get(style_key)
        if reg is not None:
            style_id, base_para_pr, char_pr_id, _, spec = reg
            para_pr = (
                base_para_pr
                if indent_left == 0
                else self._ensure_para_pr(
                    align=spec.align,
                    left_margin=_pt_to_para_case_unit(spec.left_indent_pt) + indent_left,
                    prev_space=_pt_to_para_case_unit(spec.space_before_pt),
                    next_space=_pt_to_para_case_unit(spec.space_after_pt),
                    line_spacing=spec.line_spacing,
                    keep_with_next=spec.keep_with_next,
                )
            )
            p = self._alloc_paragraph(para_pr_id=para_pr, style_id=style_id)
            self._append_text_run(p, caption_text, char_pr_id)
        else:
            p = self._alloc_paragraph(para_pr_id="0", style_id="0")
            self._append_text_run(p, caption_text, "0")

    def _render_heading(
        self,
        block: HeadingBlock,
        *,
        indent_left: int = 0,
        quote_border_fill: str | None = None,
    ) -> None:
        plain = _inlines_plain_text(block.inlines)
        style_key, spec = self.profile.resolve_heading(plain, block.level, block.style_name)
        self._render_styled_inlines_block(
            block.inlines,
            style_key=style_key,
            spec=spec,
            indent_left=indent_left,
            quote_border_fill=quote_border_fill,
        )

    def _render_paragraph(
        self,
        block: ParagraphBlock,
        *,
        indent_left: int = 0,
        quote_border_fill: str | None = None,
    ) -> None:
        plain = _inlines_plain_text(block.inlines)
        style_key, spec = self.profile.resolve_paragraph(plain, block.style_name)
        self._render_styled_inlines_block(
            block.inlines,
            style_key=style_key,
            spec=spec,
            indent_left=indent_left,
            quote_border_fill=quote_border_fill,
        )

    def _render_display_math(
        self,
        block: DisplayMathBlock,
        *,
        indent_left: int = 0,
        quote_border_fill: str | None = None,
    ) -> None:
        para_pr = self._ensure_para_pr(
            align="CENTER",
            left_margin=indent_left,
            prev_space=320,
            next_space=320,
            line_spacing=140,
            border_fill_id=quote_border_fill or "2",
            connect_border=bool(quote_border_fill),
            border_offset_lr=400 if quote_border_fill else 0,
            border_offset_tb=150 if quote_border_fill else 0,
        )
        p = self._alloc_paragraph(para_pr_id=para_pr)
        max_w = max(10000, A4_PRINTABLE_WIDTH - indent_left * 2)
        self._append_math_to_paragraph(
            p,
            block.latex,
            display=True,
            char_pr_id="0",
            max_width=max_w,
        )
        if block.label:
            lbl_cid = self._ensure_char_pr(height=950, color="#475569", font_ref="1")
            self._append_text_run(p, f"   ({block.label})", lbl_cid)

    def _render_table(self, block: TableBlock) -> None:
        has_header = bool(block.headers)
        all_rows: list[tuple[bool, list[TableCell]]] = []
        if has_header:
            all_rows.append((True, block.headers))
        for r in block.rows:
            all_rows.append((False, r))

        num_rows = len(all_rows)
        num_cols = max((len(r) for _, r in all_rows), default=0)
        if num_rows == 0 or num_cols == 0:
            return

        ts = self.profile.table
        self._table_counter += 1
        cap_text = self.profile.format_caption("table", block.caption, self._table_counter)

        # Render table caption ABOVE table if configured
        if cap_text and ts.caption_position == "top":
            self._render_caption_paragraph(cap_text, style_key="table_caption")

        table_width = self._printable_width
        col_widths = _compute_column_widths(block, num_cols, table_width)
        row_height = 2000
        table_height = row_height * num_rows

        tbl_para_pr = self._ensure_para_pr(
            align="LEFT",
            prev_space=80 if (cap_text and ts.caption_position == "top") else 240,
            next_space=80 if (cap_text and ts.caption_position == "bottom") else 280,
            line_spacing=130,
        )

        if not self._used_initial_p and self._initial_p is not None:
            # First block is a table: attach directly inside initial paragraph to keep <hp:secPr>
            self._alloc_paragraph(para_pr_id=tbl_para_pr)
            first_para_wrapper = self.doc.paragraphs[0]
            tbl = first_para_wrapper.add_table(
                num_rows,
                num_cols,
                width=table_width,
                height=table_height,
                border_fill_id_ref=self._table_body_bf,
            )
        else:
            tbl = self.doc.add_table(
                num_rows,
                num_cols,
                width=table_width,
                height=table_height,
                border_fill_id_ref=self._table_body_bf,
                para_pr_id_ref=tbl_para_pr,
            )

        tbl_el = tbl.element
        tbl_el.set("id", self._next_obj_id())
        tbl_el.set("repeatHeader", "1" if has_header else "0")

        tbl_sz = tbl_el.find(_hp("sz"))
        if tbl_sz is not None:
            tbl_sz.set("width", str(table_width))
            tbl_sz.set("height", str(table_height))

        tr_elements = tbl_el.findall(_hp("tr"))
        align_map = {"left": "LEFT", "center": "CENTER", "right": "RIGHT"}
        hdr_font_ref = self._ensure_font(ts.header_font)
        body_font_ref = self._ensure_font(ts.font)
        hdr_height = _pt_to_char_height(ts.header_size_pt)
        body_height = _pt_to_char_height(ts.size_pt)

        for ri, (is_hdr_row, row_cells) in enumerate(all_rows):
            if ri >= len(tr_elements):
                break
            tc_elements = tr_elements[ri].findall(_hp("tc"))
            for ci in range(num_cols):
                if ci >= len(tc_elements):
                    break
                tc = tc_elements[ci]
                cell_w = col_widths[ci]

                cell = row_cells[ci] if ci < len(row_cells) else TableCell()
                is_header = is_hdr_row or cell.is_header
                if is_header:
                    hwp_align = ts.header_align
                else:
                    col_align = (
                        block.alignments[ci]
                        if ci < len(block.alignments)
                        else cell.align
                    )
                    # Respect explicit markdown center/right alignment; otherwise use profile body_align
                    hwp_align = align_map[col_align] if col_align in ("center", "right") else ts.body_align

                tc.set("header", "1" if is_header else "0")
                tc.set("hasMargin", "1")
                if is_header:
                    bf_id = self._table_header_bf
                else:
                    data_idx = ri - (1 if has_header else 0)
                    bf_id = self._table_stripe_bf if (data_idx % 2 == 1) else self._table_body_bf
                tc.set("borderFillIDRef", bf_id)

                cell_sz = tc.find(_hp("cellSz"))
                if cell_sz is not None:
                    cell_sz.set("width", str(cell_w))
                    cell_sz.set("height", str(row_height))

                cell_margin = tc.find(_hp("cellMargin"))
                if cell_margin is not None:
                    cell_margin.set("left", "280")
                    cell_margin.set("right", "280")
                    cell_margin.set("top", "140")
                    cell_margin.set("bottom", "140")

                sublist = tc.find(_hp("subList"))
                if sublist is None:
                    continue

                cell_para_pr = self._ensure_para_pr(
                    align=hwp_align,
                    prev_space=0,
                    next_space=0,
                    line_spacing=135,
                )

                for old_p in list(sublist.findall(_hp("p"))):
                    sublist.remove(old_p)

                def make_cell_p(sub=sublist, pp_id=cell_para_pr) -> LET._Element:
                    return LET.SubElement(
                        sub,
                        _hp("p"),
                        {
                            "id": "0",
                            "paraPrIDRef": pp_id,
                            "styleIDRef": "0",
                            "pageBreak": "0",
                            "columnBreak": "0",
                            "merged": "0",
                        },
                    )

                first_cell_p = make_cell_p()
                self._append_inlines(
                    first_cell_p,
                    cell.inlines,
                    new_para_fn=make_cell_p,
                    base_height=hdr_height if is_header else body_height,
                    base_color=ts.header_color if is_header else ts.body_color,
                    base_font_ref=hdr_font_ref if is_header else body_font_ref,
                    force_bold=ts.header_bold if is_header else False,
                    max_inline_width=max(2000, cell_w - 640),
                )

        self.section.mark_dirty()

        # Render table caption BELOW table if configured
        if cap_text and ts.caption_position == "bottom":
            self._render_caption_paragraph(cap_text, style_key="table_caption")

    def _render_image(self, block: ImageBlock, *, indent_left: int = 0) -> None:
        fs = self.profile.figure
        self._figure_counter += 1
        raw_cap = (block.caption or block.alt or "").strip()
        cap_text = self.profile.format_caption("figure", raw_cap, self._figure_counter)

        loaded = _load_image_for_hwpx(block.resolved_path, block.src)
        if loaded is None:
            para_pr = self._ensure_para_pr(
                align=fs.align,
                left_margin=indent_left,
                prev_space=200,
                next_space=200,
                line_spacing=140,
            )
            p = self._alloc_paragraph(para_pr_id=para_pr)
            body_font_ref = self._ensure_font(self.profile.body.font)
            cid = self._ensure_char_pr(height=950, italic=True, color="#64748B", font_ref=body_font_ref)
            self._append_text_run(p, f"[Image not found: {block.src}]", cid)
            return

        # Render figure caption ABOVE image if configured
        if cap_text and fs.caption_position == "top":
            self._render_caption_paragraph(cap_text, style_key="figure_caption", indent_left=indent_left)

        img_bytes, fmt, px_w, px_h, dpi_x, dpi_y = loaded
        bin_id = self._embed_image(img_bytes, fmt)

        prof_max_w = _mm_to_hwpunit(fs.max_width_mm)
        prof_max_h = _mm_to_hwpunit(fs.max_height_mm)
        max_w = min(prof_max_w, max(8000, self._printable_width - indent_left * 2))
        max_h = min(prof_max_h, self._printable_height)

        pic_el = self._build_pic_element(
            bin_id,
            px_w,
            px_h,
            dpi_x=dpi_x,
            dpi_y=dpi_y,
            max_width=max_w,
            max_height=max_h,
        )

        img_para_pr = self._ensure_para_pr(
            align=fs.align,
            left_margin=indent_left,
            prev_space=100 if (cap_text and fs.caption_position == "top") else 240,
            next_space=100 if (cap_text and fs.caption_position == "bottom") else 240,
            line_spacing=120,
            keep_with_next=bool(cap_text and fs.caption_position == "bottom"),
        )
        p = self._alloc_paragraph(para_pr_id=img_para_pr)
        run = LET.SubElement(p, _hp("run"), {"charPrIDRef": "0"})
        run.append(pic_el)
        self.section.mark_dirty()

        # Render figure caption BELOW image if configured
        if cap_text and fs.caption_position == "bottom":
            self._render_caption_paragraph(cap_text, style_key="figure_caption", indent_left=indent_left)

    def _render_list(
        self,
        block: ListBlock,
        *,
        depth: int = 0,
        base_indent: int = 0,
        quote_border_fill: str | None = None,
    ) -> None:
        body_spec = self.profile.body
        body_reg = self._registered_styles.get("body")
        body_style_id = body_reg[0] if body_reg is not None else "0"
        body_font_ref = self._ensure_font(body_spec.font)
        body_height = _pt_to_char_height(body_spec.size_pt)

        item_indent = base_indent + 800 + depth * 900
        bullet_prefix = BULLET_MARKERS[depth % len(BULLET_MARKERS)]

        para_pr = self._ensure_para_pr(
            align=body_spec.align,
            left_margin=item_indent,
            prev_space=60,
            next_space=140,
            line_spacing=body_spec.line_spacing,
            border_fill_id=quote_border_fill or "2",
            connect_border=bool(quote_border_fill),
            border_offset_lr=400 if quote_border_fill else 0,
            border_offset_tb=100 if quote_border_fill else 0,
        )
        marker_cid = self._ensure_char_pr(
            height=body_height,
            bold=block.ordered,
            color="#1F4E79" if block.ordered else body_spec.color,
            font_ref=body_font_ref,
        )

        for idx, item in enumerate(block.items):
            marker = f"{block.start + idx}. " if block.ordered else bullet_prefix
            if item.inlines:
                p = self._alloc_paragraph(para_pr_id=para_pr, style_id=body_style_id)
                self._append_text_run(p, marker, marker_cid)
                self._append_inlines(
                    p,
                    item.inlines,
                    new_para_fn=lambda: self._alloc_paragraph(para_pr_id=para_pr, style_id=body_style_id),
                    base_height=body_height,
                    base_color="#334155" if quote_border_fill else body_spec.color,
                    base_font_ref=body_font_ref,
                    max_inline_width=max(10000, self._printable_width - item_indent * 2),
                )
            elif not item.children:
                p = self._alloc_paragraph(para_pr_id=para_pr, style_id=body_style_id)
                self._append_text_run(p, marker, marker_cid)

            for child in item.children:
                if isinstance(child, ListBlock):
                    self._render_list(
                        child,
                        depth=depth + 1,
                        base_indent=base_indent,
                        quote_border_fill=quote_border_fill,
                    )
                else:
                    self.render_block(
                        child,
                        indent_left=item_indent + 400,
                        quote_border_fill=quote_border_fill,
                    )

    def _render_code(self, block: CodeBlock, *, indent_left: int = 0) -> None:
        code_indent = indent_left + 400
        code_cid = self._ensure_char_pr(
            height=880,
            color="#1E293B",
            font_ref="0",
        )
        lang_cid = self._ensure_char_pr(
            height=820,
            bold=True,
            color="#475569",
            font_ref="0",
        )

        lines = block.code.splitlines() or [""]
        entries: list[tuple[str, str]] = []
        if block.language:
            entries.append((f"[code: {block.language}]", lang_cid))
        for line in lines:
            entries.append((line if line else " ", code_cid))

        total = len(entries)
        for i, (text, cid) in enumerate(entries):
            is_first = i == 0
            is_last = i == total - 1
            para_pr = self._ensure_para_pr(
                align="LEFT",
                left_margin=code_indent,
                right_margin=400,
                prev_space=240 if is_first else 0,
                next_space=260 if is_last else 0,
                line_spacing=130,
                border_fill_id=self._code_box_bf,
                connect_border=True,
                border_offset_lr=400,
                border_offset_tb=160,
            )
            p = self._alloc_paragraph(para_pr_id=para_pr)
            self._append_text_run(p, text, cid)

    def _render_blockquote(self, block: BlockQuoteBlock, *, indent_left: int = 0) -> None:
        callout = (block.callout_type or "").upper()
        accent_color = _CALLOUT_COLORS.get(callout, "#64748B")
        quote_bf = self._ensure_border_fill(
            border_color=accent_color,
            fill_color="#F8FAFC",
            left_only=True,
            left_color=accent_color,
            left_width="0.6 mm",
        )
        quote_indent = indent_left + 700

        if callout:
            hdr_para_pr = self._ensure_para_pr(
                align="LEFT",
                left_margin=quote_indent,
                prev_space=200,
                next_space=100,
                line_spacing=140,
                border_fill_id=quote_bf,
                keep_with_next=True,
                connect_border=True,
                border_offset_lr=400,
                border_offset_tb=150,
            )
            p = self._alloc_paragraph(para_pr_id=hdr_para_pr)
            hdr_cid = self._ensure_char_pr(
                height=1000,
                bold=True,
                color=accent_color,
                font_ref="0",
            )
            self._append_text_run(p, f"[{callout}]", hdr_cid)

        self.render_blocks(
            block.blocks,
            indent_left=quote_indent,
            quote_border_fill=quote_bf,
        )

    def _render_hr(self, *, indent_left: int = 0) -> None:
        para_pr = self._ensure_para_pr(
            align="CENTER",
            left_margin=indent_left,
            prev_space=240,
            next_space=240,
            line_spacing=120,
        )
        p = self._alloc_paragraph(para_pr_id=para_pr)
        cid = self._ensure_char_pr(height=900, color="#94A3B8", font_ref="0")
        self._append_text_run(p, "─" * 40, cid)

    def build(self, doc_ir: DocumentIR) -> HwpxDocument:
        self.render_blocks(doc_ir.blocks)
        self.header.mark_dirty()
        self.section.mark_dirty()
        return self.doc


def export_hwpx(
    doc_ir: DocumentIR,
    output_path: str | Path,
    *,
    eq_mode: Literal["native", "image"] = "native",
    style_profile: StyleProfile | None = None,
    template_path: str | Path | None = None,
) -> Path:
    """Export a ``DocumentIR`` instance to a validated Hancom HWPX file.

    Args:
        doc_ir: Parsed document intermediate representation.
        output_path: Destination ``.hwpx`` file path.
        eq_mode: ``"native"`` for editable Hancom ``<hp:equation>`` objects (default)
            or ``"image"`` for high-DPI transparent PNG equations with native fallback.
        style_profile: Optional ``StyleProfile`` controlling the 6 core styles,
            extensible ``custom_styles``, heading classification, and caption placement.
        template_path: Optional base ``.hwpx`` template path (Stage 2 hook).

    Returns:
        Resolved ``Path`` of the written ``.hwpx`` file.
    """
    out = Path(output_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)

    tpl = Path(template_path).resolve() if template_path else None
    builder = _HwpxBuilder(eq_mode=eq_mode, style_profile=style_profile, template_path=tpl)
    doc = builder.build(doc_ir)
    doc.save_to_path(out)
    return out
