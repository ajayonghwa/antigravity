"""Tests for Stage 1 StyleProfile, heading number classification, captions, custom_styles, and HWPX F6 binding."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from lxml import etree

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from md_doc_converter.cli import main as cli_main
from md_doc_converter.exporters.hwpx_exporter import export_hwpx
from md_doc_converter.md_parser import parse_markdown
from md_doc_converter.style_profile import StyleProfile, classify_heading_number_depth

HP_NS = "http://www.hancom.co.kr/hwpml/2011/paragraph"
HH_NS = "http://www.hancom.co.kr/hwpml/2011/head"


class TestHeadingClassification(unittest.TestCase):
    def test_number_depth_detection(self) -> None:
        self.assertEqual(classify_heading_number_depth("1. 개요"), 1)
        self.assertEqual(classify_heading_number_depth("1) 개요"), 1)
        self.assertEqual(classify_heading_number_depth("1 개요"), 1)
        self.assertEqual(classify_heading_number_depth("제1장 서론"), 1)

        self.assertEqual(classify_heading_number_depth("1.1 배경"), 2)
        self.assertEqual(classify_heading_number_depth("1-1 배경"), 2)
        self.assertEqual(classify_heading_number_depth("2.3. 결과 요약"), 2)

        self.assertEqual(classify_heading_number_depth("1.1.1 상세 설계"), 3)
        self.assertEqual(classify_heading_number_depth("1-1-1 상세 설계"), 3)
        self.assertEqual(classify_heading_number_depth("1.2.3.4 세부 항목"), 4)

        # Should NOT misclassify dates, versions, or plain measurements
        self.assertIsNone(classify_heading_number_depth("2026-12-09 회의록"))
        self.assertIsNone(classify_heading_number_depth("10 kg 하중 조건"))
        self.assertIsNone(classify_heading_number_depth("목차"))

    def test_resolve_heading_number_first_and_fallback(self) -> None:
        prof = StyleProfile.preset("tech_report")
        # Even if written as ### 1. 개요, number_first classifies as heading1
        k1, _ = prof.resolve_heading("1. 개요", md_level=3)
        self.assertEqual(k1, "heading1")
        # Even if written as # 1-1 배경, number_first classifies as heading2
        k2, _ = prof.resolve_heading("1-1 배경", md_level=1)
        self.assertEqual(k2, "heading2")
        # 3 or more numbers -> heading3
        k3, _ = prof.resolve_heading("1.1.1 상세", md_level=2)
        self.assertEqual(k3, "heading3")
        k4, _ = prof.resolve_heading("1.2.3.4 세부", md_level=2)
        self.assertEqual(k4, "heading3")
        # Unnumbered falls back to Markdown # level
        ku, _ = prof.resolve_heading("목차", md_level=2)
        self.assertEqual(ku, "heading2")


class TestStyleProfileAndHwpxBinding(unittest.TestCase):
    def test_json_roundtrip_and_custom_styles(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "my_style.json"
            prof = StyleProfile.preset("official_kr")
            prof.to_json(p)

            # Edit JSON as a user would: add heading4 + note_box custom styles, move table caption to bottom
            raw = json.loads(p.read_text(encoding="utf-8"))
            raw["styles"]["table"]["caption_position"] = "bottom"
            raw["styles"]["figure"]["caption_position"] = "top"
            raw["custom_styles"] = {
                "heading4": {
                    "name": "제목4",
                    "match": {"number_depth": 4},
                    "font": "맑은 고딕",
                    "size_pt": 10.5,
                    "bold": True,
                    "color": "#334155",
                    "align": "LEFT",
                    "line_spacing": 145,
                },
                "remark": {
                    "name": "주석문",
                    "match": {"prefix": ["※", "주)"]},
                    "font": "함초롬돋움",
                    "size_pt": 9.0,
                    "color": "#475569",
                    "align": "LEFT",
                    "line_spacing": 140,
                    "left_indent_pt": 10.0,
                },
            }
            p.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")

            loaded = StyleProfile.from_json(p)
            self.assertEqual(loaded.table.caption_position, "bottom")
            self.assertEqual(loaded.figure.caption_position, "top")
            self.assertEqual(loaded.resolve_heading("1.2.3.4 세부", 2)[0], "custom:heading4")
            self.assertEqual(loaded.resolve_paragraph("※ 참고 사항입니다.")[0], "custom:remark")
            self.assertEqual(loaded.resolve_paragraph("일반 문단", explicit_style="주석문")[0], "custom:remark")

    def test_duplicate_caption_prefix_stripping(self) -> None:
        prof = StyleProfile.preset("tech_report")
        self.assertEqual(prof.format_caption("table", "표 1. 입력 변수", 1), "표 1. 입력 변수")
        self.assertEqual(prof.format_caption("table", "<표 3> 하중 조건", 2), "표 2. 하중 조건")
        self.assertEqual(prof.format_caption("figure", "그림 1. 주파수 응답", 1), "그림 1. 주파수 응답")
        self.assertEqual(prof.format_caption("figure", "주파수 응답", 2), "그림 2. 주파수 응답")

    def test_hwpx_registers_fonts_f6_styles_and_caption_positions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Create a dummy PNG
            from PIL import Image
            img_path = root / "fig.png"
            Image.new("RGB", (600, 300), (220, 235, 255)).save(img_path, format="PNG")

            md = """# 1. 개요

본문 문단입니다.

## 1-1 세부 목표

### 1.1.1 설계 기준

#### 1.1.1.1 극한 하중

※ 주의: 허용 응력 이하로 유지해야 합니다.

<!-- style: 주석문 -->
직접 스타일 태그로 지정한 문단입니다.

표 1. 입력 파라미터 정의

| 변수 | 값 |
|---|---|
| 질량 $m$ | 100 kg |

![주파수 응답 곡선](fig.png)
"""
            prof = StyleProfile.preset("tech_report")
            prof.table.caption_position = "top"
            prof.figure.caption_position = "bottom"
            prof.page.margin_left_mm = 25.0
            prof.custom_styles["heading4"] = StyleProfile.from_dict({
                "custom_styles": {
                    "heading4": {
                        "name": "제목4",
                        "match": {"number_depth": 4},
                        "font": "맑은 고딕",
                        "size_pt": 10.5,
                        "bold": True,
                    }
                }
            }).custom_styles["heading4"]

            ir = parse_markdown(md, base_dir=root)
            out_hwpx = root / "styled.hwpx"
            export_hwpx(ir, out_hwpx, style_profile=prof)

            # Validate package + OWPML schema
            from hwpx import HwpxDocument
            from hwpx.tools.package_validator import validate_package

            pkg_rep = validate_package(str(out_hwpx))
            pkg_errs = [i for i in pkg_rep.issues if getattr(i, "level", "") == "ERROR"]
            self.assertEqual(pkg_errs, [])
            hdoc = HwpxDocument.open(str(out_hwpx))
            self.assertEqual(len(hdoc.validate().issues), 0)

            with zipfile.ZipFile(out_hwpx) as zf:
                hdr = etree.fromstring(zf.read("Contents/header.xml"))
                sec = etree.fromstring(zf.read("Contents/section0.xml"))

                # 1) Check fontfaces registered "맑은 고딕" across all 7 language groups
                ff_groups = hdr.findall(f".//{{{HH_NS}}}fontface")
                self.assertEqual(len(ff_groups), 7)
                for grp in ff_groups:
                    faces = [f.get("face") for f in grp.findall(f"{{{HH_NS}}}font")]
                    self.assertIn("맑은 고딕", faces)
                    self.assertEqual(int(grp.get("fontCnt", "0")), len(faces))

                # 2) Check HWP F6 named styles registered
                styles = {st.get("name"): st.get("id") for st in hdr.findall(f".//{{{HH_NS}}}style")}
                for expected_name in ("제목1", "제목2", "제목3", "본문", "표 캡션", "그림 캡션", "주석문", "제목4"):
                    self.assertIn(expected_name, styles, f"Missing F6 style: {expected_name}")

                # 3) Check paragraphs bound to the right styleIDRef and caption ordering
                top_ps = sec.findall(f"{{{HP_NS}}}p")
                para_summary = []
                for p in top_ps:
                    sid = p.get("styleIDRef")
                    has_tbl = p.find(f".//{{{HP_NS}}}tbl") is not None
                    has_pic = p.find(f".//{{{HP_NS}}}pic") is not None
                    txt = "".join(t.text or "" for t in p.findall(f"{{{HP_NS}}}run/{{{HP_NS}}}t"))
                    para_summary.append((sid, has_tbl, has_pic, txt))

                # Verify heading1/2/3/4 and custom remark style bindings
                def style_of(substr: str) -> str | None:
                    for sid, _, _, txt in para_summary:
                        if substr in txt:
                            return sid
                    return None

                self.assertEqual(style_of("1. 개요"), styles["제목1"])
                self.assertEqual(style_of("1-1 세부 목표"), styles["제목2"])
                self.assertEqual(style_of("1.1.1 설계 기준"), styles["제목3"])
                self.assertEqual(style_of("1.1.1.1 극한 하중"), styles["제목4"])
                self.assertEqual(style_of("※ 주의:"), styles["주석문"])
                self.assertEqual(style_of("직접 스타일 태그"), styles["주석문"])

                # Verify table caption is BEFORE table, figure caption is AFTER image
                tbl_cap_idx = next(i for i, (_, _, _, t) in enumerate(para_summary) if "표 1. 입력 파라미터 정의" in t)
                tbl_idx = next(i for i, (_, has_tbl, _, _) in enumerate(para_summary) if has_tbl)
                pic_idx = next(i for i, (_, _, has_pic, _) in enumerate(para_summary) if has_pic)
                fig_cap_idx = next(i for i, (_, _, _, t) in enumerate(para_summary) if "그림 1. 주파수 응답 곡선" in t)

                self.assertLess(tbl_cap_idx, tbl_idx)
                self.assertGreater(fig_cap_idx, pic_idx)
                self.assertEqual(para_summary[tbl_cap_idx][0], styles["표 캡션"])
                self.assertEqual(para_summary[fig_cap_idx][0], styles["그림 캡션"])

                # 4) Verify page left margin applied (~25mm = 7087 HWPUNIT)
                m_el = sec.find(f".//{{{HP_NS}}}pagePr/{{{HP_NS}}}margin")
                self.assertIsNotNone(m_el)
                self.assertAlmostEqual(int(m_el.get("left", "0")), round(25.0 * 7200 / 25.4), delta=2)

    def test_cli_init_style_and_apply(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            style_json = root / "my_style.json"
            rc1 = cli_main(["--init-style", str(style_json), "--preset", "official_kr"])
            self.assertEqual(rc1, 0)
            self.assertTrue(style_json.exists())

            md_path = root / "doc.md"
            md_path.write_text("# 1. 테스트\n\n## 1-1 소제목\n\n본문 $x^2$\n", encoding="utf-8")
            rc2 = cli_main([str(md_path), "--to", "hwpx", "--style", str(style_json), "-o", str(root / "out")])
            self.assertEqual(rc2, 0)
            self.assertTrue((root / "out" / "doc.hwpx").exists())


class TestStage2TemplateInheritance(unittest.TestCase):
    def _build_reference_template(self, path: Path) -> Path:
        """Create a realistic reference .hwpx with custom margins, fonts, table colors, header, and footer."""
        ref_prof = StyleProfile.preset("official_kr")
        ref_prof.page.margin_left_mm = 28.0
        ref_prof.page.margin_right_mm = 22.0
        ref_prof.page.margin_top_mm = 25.0
        ref_prof.heading1.font = "휴먼명조"
        ref_prof.heading1.size_pt = 16.0
        ref_prof.body.font = "함초롬바탕"
        ref_prof.body.size_pt = 10.5
        ref_prof.table.header_bg = "#E2E8F0"
        ref_prof.table.header_color = "#111827"
        ref_prof.table.border_color = "#334155"

        sample_md = """# 1. 기존 양식 더미 제목

기존 양식 본문 더미 텍스트입니다.

| 항목 | 값 |
|---|---|
| A | 10 |
| B | 20 |
"""
        ir = parse_markdown(sample_md)
        export_hwpx(ir, path, style_profile=ref_prof)

        # Inject a real <hp:ctrl><hp:header> and <hp:footer> into the template's first paragraph
        from hwpx import HwpxDocument

        doc = HwpxDocument.open(str(path))
        sec_el = doc.sections[0].element
        first_p = sec_el.find(f"{{{HP_NS}}}p")
        assert first_p is not None
        ctrl_run = etree.SubElement(first_p, f"{{{HP_NS}}}run", {"charPrIDRef": "0"})
        ctrl_el = etree.SubElement(ctrl_run, f"{{{HP_NS}}}ctrl")
        hdr_el = etree.SubElement(ctrl_el, f"{{{HP_NS}}}header", {"id": "9001", "applyPageType": "BOTH"})
        sub_h = etree.SubElement(hdr_el, f"{{{HP_NS}}}subList", {"id": "", "textDirection": "HORIZONTAL", "lineWrap": "BREAK", "vertAlign": "TOP", "linkListIDRef": "0", "linkListNextIDRef": "0", "textWidth": "42520", "textHeight": "0", "hasTextRef": "0", "hasNumRef": "0"})
        hp_h = etree.SubElement(sub_h, f"{{{HP_NS}}}p", {"id": "0", "paraPrIDRef": "0", "styleIDRef": "0", "pageBreak": "0", "columnBreak": "0", "merged": "0"})
        hr = etree.SubElement(hp_h, f"{{{HP_NS}}}run", {"charPrIDRef": "0"})
        ht = etree.SubElement(hr, f"{{{HP_NS}}}t")
        ht.text = "회사 기술보고서 머리말"
        etree.SubElement(ctrl_el, f"{{{HP_NS}}}pageNumPos", {"pos": "BOTTOM_CENTER", "formatType": "DIGIT", "sideChar": "-"})
        doc.sections[0].mark_dirty()
        doc.save_to_path(path)
        return path

    def test_extract_style_and_template_inheritance(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tpl_path = self._build_reference_template(root / "company_template.hwpx")

            # 1) Verify StyleProfile.from_hwpx extraction
            extracted = StyleProfile.from_hwpx(tpl_path)
            self.assertAlmostEqual(extracted.page.margin_left_mm, 28.0, delta=0.1)
            self.assertAlmostEqual(extracted.page.margin_right_mm, 22.0, delta=0.1)
            self.assertAlmostEqual(extracted.page.margin_top_mm, 25.0, delta=0.1)
            self.assertEqual(extracted.heading1.font, "휴먼명조")
            self.assertAlmostEqual(extracted.heading1.size_pt, 16.0, delta=0.1)
            self.assertEqual(extracted.body.font, "함초롬바탕")
            self.assertEqual(extracted.table.header_bg.upper(), "#E2E8F0")
            self.assertEqual(extracted.table.border_color.upper(), "#334155")

            # 2) Verify CLI --extract-style
            ext_json = root / "company_style.json"
            rc_ext = cli_main(["--extract-style", str(tpl_path), "-o", str(ext_json)])
            self.assertEqual(rc_ext, 0)
            self.assertTrue(ext_json.exists())

            # 3) Verify CLI --template direct inheritance
            new_md = root / "new_report.md"
            new_md.write_text(
                "# 1. 신규 보고서\n\n## 1.1 수식 검증\n\n에너지 식은 $E = mc^2$ 입니다.\n\n| 변수 | 의미 |\n|---|---|\n| $E$ | 에너지 |\n",
                encoding="utf-8",
            )
            out_dir = root / "out"
            rc_tpl = cli_main([str(new_md), "--to", "hwpx", "--template", str(tpl_path), "-o", str(out_dir)])
            self.assertEqual(rc_tpl, 0)

            out_hwpx = out_dir / "new_report.hwpx"
            self.assertTrue(out_hwpx.exists())

            from hwpx import HwpxDocument
            from hwpx.tools.package_validator import validate_package

            pkg_rep = validate_package(str(out_hwpx))
            self.assertEqual([i for i in pkg_rep.issues if getattr(i, "level", "") == "ERROR"], [])
            hdoc = HwpxDocument.open(str(out_hwpx))
            self.assertEqual(len(hdoc.validate().issues), 0)

            with zipfile.ZipFile(out_hwpx) as zf:
                sec = etree.fromstring(zf.read("Contents/section0.xml"))
                all_text = "".join(t.text or "" for t in sec.findall(f".//{{{HP_NS}}}t"))

                # Old dummy text MUST be removed, new content MUST be present
                self.assertNotIn("기존 양식 본문 더미 텍스트", all_text)
                self.assertIn("1. 신규 보고서", all_text)
                self.assertIn("에너지 식은", all_text)

                # Template chrome (header + pageNumPos + 28mm left margin) MUST be preserved!
                self.assertIn("회사 기술보고서 머리말", all_text)
                self.assertIsNotNone(sec.find(f".//{{{HP_NS}}}header"))
                self.assertIsNotNone(sec.find(f".//{{{HP_NS}}}pageNumPos"))
                m_el = sec.find(f".//{{{HP_NS}}}pagePr/{{{HP_NS}}}margin")
                self.assertIsNotNone(m_el)
                self.assertAlmostEqual(int(m_el.get("left", "0")), round(28.0 * 7200 / 25.4), delta=3)

                # Equations and tables present
                self.assertEqual(len(sec.findall(f".//{{{HP_NS}}}equation")), 2)
                self.assertEqual(len(sec.findall(f".//{{{HP_NS}}}tbl")), 1)


if __name__ == "__main__":
    unittest.main()
