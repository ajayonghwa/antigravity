"""Stage 2 HWPX template inspector: extract StyleProfile from any reference .hwpx file."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

from lxml import etree as LET

from .style_profile import (
    PageStyle,
    ParagraphStyleSpec,
    StyleProfile,
)

HH_NS = "http://www.hancom.co.kr/hwpml/2011/head"
HP_NS = "http://www.hancom.co.kr/hwpml/2011/paragraph"
HC_NS = "http://www.hancom.co.kr/hwpml/2011/core"
HWPUNIT_PER_MM = 7200.0 / 25.4


def _hh(tag: str) -> str:
    return f"{{{HH_NS}}}{tag}"


def _hp(tag: str) -> str:
    return f"{{{HP_NS}}}{tag}"


def _hc(tag: str) -> str:
    return f"{{{HC_NS}}}{tag}"


def _hu_to_mm(val: str | None, default: float) -> float:
    try:
        return round(int(val or "") / HWPUNIT_PER_MM, 2)
    except (ValueError, TypeError):
        return default


def _parse_font_map(hdr: LET._Element) -> dict[str, str]:
    """Return {font_id: font_face_name} from HANGUL (or first) fontface group."""
    ffs = hdr.find(f".//{_hh('fontfaces')}")
    if ffs is None:
        return {}
    groups = ffs.findall(_hh("fontface"))
    if not groups:
        return {}
    grp = next((g for g in groups if g.get("lang") == "HANGUL"), groups[0])
    out: dict[str, str] = {}
    for f_el in grp.findall(_hh("font")):
        fid = f_el.get("id")
        face = (f_el.get("face") or "").strip()
        if fid is not None and face:
            out[fid] = face
    return out


def _extract_char_props(
    cp_el: LET._Element | None,
    font_map: dict[str, str],
) -> dict[str, Any]:
    if cp_el is None:
        return {}
    out: dict[str, Any] = {}
    try:
        h = int(cp_el.get("height", "1000"))
        out["size_pt"] = round(h / 100.0, 2)
    except ValueError:
        pass
    tc = cp_el.get("textColor")
    if tc and tc.lower() != "none":
        out["color"] = tc
    sc = cp_el.get("shadeColor")
    if sc:
        out["shade_color"] = sc

    fr = cp_el.find(_hh("fontRef"))
    if fr is not None:
        fid = fr.get("hangul") or fr.get("latin")
        if fid in font_map:
            out["font"] = font_map[fid]

    out["bold"] = cp_el.find(_hh("bold")) is not None
    out["italic"] = cp_el.find(_hh("italic")) is not None
    ul = cp_el.find(_hh("underline"))
    out["underline"] = ul is not None and (ul.get("type") or "NONE").upper() != "NONE"
    st = cp_el.find(_hh("strikeout"))
    out["strike"] = st is not None and (st.get("shape") or "NONE").upper() != "NONE"
    return out


def _extract_para_props(pp_el: LET._Element | None) -> dict[str, Any]:
    if pp_el is None:
        return {}
    out: dict[str, Any] = {}
    al = pp_el.find(_hh("align"))
    if al is not None:
        h_al = (al.get("horizontal") or "").upper()
        if h_al in ("LEFT", "CENTER", "RIGHT", "JUSTIFY"):
            out["align"] = h_al

    brk = pp_el.find(_hh("breakSetting"))
    if brk is not None:
        out["keep_with_next"] = brk.get("keepWithNext") in ("1", "true", "True")

    # Read from hp:default (HWPUNIT = 100/pt) if present, else direct margin/lineSpacing
    branch = None
    sw = pp_el.find(_hp("switch"))
    if sw is not None:
        branch = sw.find(_hp("default"))
        if branch is None:
            branch = sw.find(_hp("case"))
    target = branch if branch is not None else pp_el
    div = 50.0 if (branch is not None and branch.tag == _hp("case")) else 100.0

    margin_el = target.find(_hh("margin"))
    if margin_el is not None:
        for xml_tag, field_name in (
            ("prev", "space_before_pt"),
            ("next", "space_after_pt"),
            ("left", "left_indent_pt"),
            ("right", "right_indent_pt"),
            ("intent", "first_line_indent_pt"),
        ):
            mel = margin_el.find(_hc(xml_tag))
            if mel is not None:
                try:
                    out[field_name] = round(int(mel.get("value", "0")) / div, 2)
                except ValueError:
                    pass

    ls_el = target.find(_hh("lineSpacing"))
    if ls_el is not None and (ls_el.get("type") or "PERCENT").upper() == "PERCENT":
        try:
            out["line_spacing"] = int(ls_el.get("value", "160"))
        except ValueError:
            pass

    return out


def _extract_border_fill_colors(bf_el: LET._Element | None) -> tuple[str | None, str | None]:
    """Return (border_color, fill_color) from a <hh:borderFill> element."""
    if bf_el is None:
        return None, None
    border_color: str | None = None
    for side in ("topBorder", "leftBorder", "bottomBorder", "rightBorder"):
        sel = bf_el.find(_hh(side))
        if sel is not None and (sel.get("type") or "NONE").upper() != "NONE":
            border_color = sel.get("color")
            break
    fill_color: str | None = None
    wb = bf_el.find(f".//{_hc('winBrush')}")
    if wb is not None:
        fc = wb.get("faceColor")
        if fc:
            fill_color = fc
    return border_color, fill_color


# Flexible Korean/English Hangul style name aliases for reference templates
_STYLE_ALIASES: dict[str, tuple[str, ...]] = {
    "heading1": ("제목1", "제목 1", "Heading 1", "Heading1", "개요 1", "Outline 1"),
    "heading2": ("제목2", "제목 2", "Heading 2", "Heading2", "개요 2", "Outline 2"),
    "heading3": ("제목3", "제목 3", "Heading 3", "Heading3", "개요 3", "Outline 3"),
    "body": ("본문", "Body", "바탕글", "Normal"),
    "table_caption": ("표 캡션", "표캡션", "Table Caption", "캡션", "Caption"),
    "figure_caption": ("그림 캡션", "그림캡션", "Figure Caption", "캡션", "Caption"),
}


def extract_style_profile_from_hwpx(hwpx_path: str | Path) -> StyleProfile:
    """Extract a ``StyleProfile`` (margins, fonts, 6 core styles, table colors) from a reference ``.hwpx``."""
    p = Path(hwpx_path).resolve()
    profile = StyleProfile.preset("tech_report")
    profile.profile_name = f"extracted:{p.stem}"

    with zipfile.ZipFile(p, "r") as zf:
        hdr = LET.fromstring(zf.read("Contents/header.xml"))
        sec_names = sorted(
            n for n in zf.namelist()
            if n.startswith("Contents/section") and n.endswith(".xml")
        )
        sec = LET.fromstring(zf.read(sec_names[0])) if sec_names else None

    font_map = _parse_font_map(hdr)
    char_prs = {el.get("id"): el for el in hdr.findall(f".//{_hh('charPr')}")}
    para_prs = {el.get("id"): el for el in hdr.findall(f".//{_hh('paraPr')}")}
    border_fills = {el.get("id"): el for el in hdr.findall(f".//{_hh('borderFill')}")}

    # 1) Page dimensions & margins from section0.xml <hp:pagePr>
    if sec is not None:
        page_pr = sec.find(f".//{_hp('pagePr')}")
        if page_pr is not None:
            pg = PageStyle(
                width_mm=_hu_to_mm(page_pr.get("width"), 210.0),
                height_mm=_hu_to_mm(page_pr.get("height"), 297.0),
            )
            m_el = page_pr.find(_hp("margin"))
            if m_el is not None:
                pg.margin_top_mm = _hu_to_mm(m_el.get("top"), 20.0)
                pg.margin_bottom_mm = _hu_to_mm(m_el.get("bottom"), 15.0)
                pg.margin_left_mm = _hu_to_mm(m_el.get("left"), 20.0)
                pg.margin_right_mm = _hu_to_mm(m_el.get("right"), 20.0)
                pg.margin_header_mm = _hu_to_mm(m_el.get("header"), 15.0)
                pg.margin_footer_mm = _hu_to_mm(m_el.get("footer"), 15.0)
            profile.page = pg

    # 2) Named styles from header.xml <hh:styles>
    styles_by_name: dict[str, LET._Element] = {}
    for st in hdr.findall(f".//{_hh('style')}"):
        for attr in ("name", "engName"):
            val = (st.get(attr) or "").strip()
            if val:
                styles_by_name[val.lower()] = st

    def apply_style_if_found(target_spec: ParagraphStyleSpec, aliases: tuple[str, ...]) -> bool:
        for alias in aliases:
            st = styles_by_name.get(alias.lower())
            if st is None:
                continue
            cp = char_prs.get(st.get("charPrIDRef"))
            pp = para_prs.get(st.get("paraPrIDRef"))
            props = {**_extract_para_props(pp), **_extract_char_props(cp, font_map)}
            for k, v in props.items():
                if hasattr(target_spec, k):
                    setattr(target_spec, k, v)
            return True
        return False

    apply_style_if_found(profile.body, _STYLE_ALIASES["body"])
    apply_style_if_found(profile.heading1, _STYLE_ALIASES["heading1"])
    apply_style_if_found(profile.heading2, _STYLE_ALIASES["heading2"])
    apply_style_if_found(profile.heading3, _STYLE_ALIASES["heading3"])
    apply_style_if_found(profile.table.caption_style, _STYLE_ALIASES["table_caption"])
    apply_style_if_found(profile.figure.caption_style, _STYLE_ALIASES["figure_caption"])

    # 3) Infer table colors/font/border from the first <hp:tbl> in the reference file (if any)
    if sec is not None:
        first_tbl = sec.find(f".//{_hp('tbl')}")
        if first_tbl is not None:
            trs = first_tbl.findall(_hp("tr"))
            if trs:
                hdr_tc = trs[0].find(_hp("tc"))
                if hdr_tc is not None:
                    b_clr, f_clr = _extract_border_fill_colors(border_fills.get(hdr_tc.get("borderFillIDRef")))
                    if b_clr:
                        profile.table.border_color = b_clr
                    if f_clr:
                        profile.table.header_bg = f_clr
                    hdr_run = hdr_tc.find(f".//{_hp('run')}")
                    if hdr_run is not None:
                        cprops = _extract_char_props(char_prs.get(hdr_run.get("charPrIDRef")), font_map)
                        if "font" in cprops:
                            profile.table.header_font = cprops["font"]
                        if "size_pt" in cprops:
                            profile.table.header_size_pt = cprops["size_pt"]
                        if "color" in cprops:
                            profile.table.header_color = cprops["color"]
                        if "bold" in cprops:
                            profile.table.header_bold = cprops["bold"]
                    hdr_p = hdr_tc.find(f".//{_hp('p')}")
                    if hdr_p is not None:
                        pprops = _extract_para_props(para_prs.get(hdr_p.get("paraPrIDRef")))
                        if "align" in pprops:
                            profile.table.header_align = pprops["align"]

            if len(trs) >= 2:
                body_tc = trs[1].find(_hp("tc"))
                if body_tc is not None:
                    b_clr, _ = _extract_border_fill_colors(border_fills.get(body_tc.get("borderFillIDRef")))
                    if b_clr:
                        profile.table.border_color = b_clr
                    body_run = body_tc.find(f".//{_hp('run')}")
                    if body_run is not None:
                        cprops = _extract_char_props(char_prs.get(body_run.get("charPrIDRef")), font_map)
                        if "font" in cprops:
                            profile.table.font = cprops["font"]
                        if "size_pt" in cprops:
                            profile.table.size_pt = cprops["size_pt"]
                        if "color" in cprops:
                            profile.table.body_color = cprops["color"]
                    body_p = body_tc.find(f".//{_hp('p')}")
                    if body_p is not None:
                        pprops = _extract_para_props(para_prs.get(body_p.get("paraPrIDRef")))
                        if "align" in pprops:
                            profile.table.body_align = pprops["align"]

            if len(trs) >= 3:
                stripe_tc = trs[2].find(_hp("tc"))
                if stripe_tc is not None:
                    _, s_clr = _extract_border_fill_colors(border_fills.get(stripe_tc.get("borderFillIDRef")))
                    if s_clr:
                        profile.table.stripe_bg = s_clr

    return profile
