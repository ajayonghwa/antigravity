"""Comprehensive unit & end-to-end test suite for md_doc_converter (HWPX + DOCX)."""

from __future__ import annotations

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from lxml import etree

PROJECT_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_VENV = PROJECT_ROOT.parent / ".unified_venv"
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
for sp in WORKSPACE_VENV.glob("lib/python*/site-packages"):
    if sp.is_dir() and str(sp) not in sys.path:
        sys.path.append(str(sp))

from md_doc_converter.cli import convert_file, main as cli_main
from md_doc_converter.equation_hwp import estimate_hwp_equation_box, latex_to_hwp_script
from md_doc_converter.equation_omml import A14_NS, A_NS, M_NS, MC_NS, W_NS, latex_to_omml_element
from md_doc_converter.equation_unicode import latex_to_unicode
from md_doc_converter.ir import (
    BlockQuoteBlock,
    CodeBlock,
    DisplayMathBlock,
    HeadingBlock,
    InlineMath,
    ListBlock,
    ParagraphBlock,
    TableBlock,
)
from md_doc_converter.md_parser import parse_markdown

HP_NS = "http://www.hancom.co.kr/hwpml/2011/paragraph"
HC_NS = "http://www.hancom.co.kr/hwpml/2011/core"
OPF_NS = "http://www.idpf.org/2007/opf/"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"


class TestLatexEquations(unittest.TestCase):
    def test_hwp_fractions_and_roots(self) -> None:
        self.assertEqual(latex_to_hwp_script(r"\frac{a+b}{c}"), "{a + b} over {c}")
        self.assertEqual(latex_to_hwp_script(r"\sqrt{x^2+1}"), "sqrt {x ^{2} + 1}")
        self.assertEqual(latex_to_hwp_script(r"\sqrt[3]{x}"), "root {3} of {x}")
        self.assertIn("atop", latex_to_hwp_script(r"\binom{n}{k}"))

    def test_hwp_greek_case_and_accents_and_styles(self) -> None:
        s = latex_to_hwp_script(r"\Delta \sigma_0 = \hat{\mathbf{e}}_i + \ddot{x} + \operatorname{Im}\{k\}")
        self.assertIn("DELTA", s)
        self.assertIn("sigma _{0}", s)
        self.assertIn("hat {bold {e}}", s)
        self.assertIn("ddot {x}", s)
        self.assertIn('rm {"Im"}', s)
        self.assertIn("lbrace", s)
        self.assertIn("rbrace", s)

    def test_hwp_matrices_and_cases(self) -> None:
        mat = latex_to_hwp_script(r"\begin{bmatrix} a & b \\ c & d \end{bmatrix}")
        self.assertIn("left [ matrix {a & b # c & d} right ]", mat)
        cas = latex_to_hwp_script(r"f(x) = \begin{cases} x^2 & x \ge 0 \\ -x & x < 0 \end{cases}")
        self.assertIn("cases {x ^{2} & x >= 0 # - x & x < 0}", cas)

    def test_hwp_left_right_none_balance(self) -> None:
        s = latex_to_hwp_script(r"\left. \frac{dy}{dx} \right|_{x=0}")
        self.assertIn("left none", s)
        self.assertIn("right |", s)

    def test_hwp_size_estimator_nonzero(self) -> None:
        w1, h1, b1 = estimate_hwp_equation_box(r"x^2")
        w2, h2, b2 = estimate_hwp_equation_box(r"\frac{\int_0^L f(x)\,dx}{1 + \sqrt{x}}")
        self.assertGreater(w1, 0)
        self.assertGreater(h1, 0)
        self.assertGreater(w2, w1)
        self.assertGreater(h2, h1)
        self.assertGreater(b1, b2)

    def test_omml_docx_schema_compliance(self) -> None:
        eq = r"F_{\text{ss}} = \lambda_y A_0 \sigma_0 \frac{1+B}{B}\left[1 - \left(\frac{R_0}{R_1}\right)^B\right]"
        el_w = latex_to_omml_element(eq, target="docx", display=True)

        self.assertGreater(len(el_w.findall(f".//{{{W_NS}}}rPr")), 0)
        self.assertEqual(len(el_w.findall(f".//{{{A_NS}}}rPr")), 0)

        for tag in ("oMath", "num", "den", "e", "sub", "sup"):
            for node in el_w.findall(f".//{{{M_NS}}}{tag}"):
                self.assertGreater(len(node), 0, f"Empty <m:{tag}> found!")
        for mrpr in el_w.findall(f".//{{{M_NS}}}rPr"):
            has_nor = mrpr.find(f"{{{M_NS}}}nor") is not None
            has_sty = mrpr.find(f"{{{M_NS}}}sty") is not None
            self.assertFalse(has_nor and has_sty, "OOXML CT_RPR violation: m:nor and m:sty coexist!")

    def test_unicode_fallback(self) -> None:
        u = latex_to_unicode(r"\alpha^2 + \beta_1 \le \infty")
        self.assertIn("α²", u)
        self.assertIn("β₁", u)
        self.assertIn("≤", u)
        self.assertIn("∞", u)


class TestMarkdownParser(unittest.TestCase):
    def test_parse_rich_document(self) -> None:
        md = """---
title: 테스트 엔지니어링 문서
---

# 1. 개요

본문 수식 $E = mc^2$ 와 **굵은 글씨** 및 `inline_code`입니다.

$$
F = \\frac{1}{2} m v^2 + \\int_0^L k(x)\\,dx
$$

| 변수 | 수식 | 설명 |
|---|---|---|
| 응력 | $\\sigma_0 = \\frac{F}{A}$ | 평균 응력 |
| 변형률 | $\\varepsilon_\\theta = \\ln(R_1/R_0)$ | 원주 변형률 |

> [!NOTE]
> 중요 참고 사항: $\\alpha > 0$

```python
x = 1 + 2
```

- 항목 1 ($a_1$)
  - 하위 항목 ($a_{1,1}$)
"""
        ir = parse_markdown(md)
        self.assertEqual(ir.title, "테스트 엔지니어링 문서")
        types = [type(b) for b in ir.blocks]
        self.assertIn(HeadingBlock, types)
        self.assertIn(ParagraphBlock, types)
        self.assertIn(DisplayMathBlock, types)
        self.assertIn(TableBlock, types)
        self.assertIn(BlockQuoteBlock, types)
        self.assertIn(CodeBlock, types)
        self.assertIn(ListBlock, types)

        tbl = next(b for b in ir.blocks if isinstance(b, TableBlock))
        self.assertEqual(len(tbl.headers), 3)
        self.assertEqual(len(tbl.rows), 2)
        self.assertTrue(any(isinstance(n, InlineMath) for n in tbl.rows[0][1].inlines))

        bq = next(b for b in ir.blocks if isinstance(b, BlockQuoteBlock))
        self.assertEqual(bq.callout_type, "NOTE")


class TestEndToEndExporters(unittest.TestCase):
    def _create_sample_png(self, path: Path) -> None:
        from PIL import Image, ImageDraw
        im = Image.new("RGB", (800, 450), color=(240, 245, 255))
        draw = ImageDraw.Draw(im)
        draw.rectangle([20, 20, 780, 430], outline=(27, 54, 93), width=6)
        draw.line([(60, 380), (740, 80)], fill=(37, 99, 235), width=5)
        im.save(path, format="PNG")

    def test_full_pipeline_hwpx_and_docx(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            img_path = root / "plot.png"
            self._create_sample_png(img_path)

            md_path = root / "sample.md"
            md_path.write_text(
                """# 구조 동역학 해석 보고서

## 1. 지배 방정식

단자유도 감쇠 진동계의 운동방정식은 다음과 같습니다:

$$
m \\ddot{u} + c \\dot{u} + k u = F_0 \\sin(\\omega t)
$$

고유진동수는 $\\omega_n = \\sqrt{k/m}$ 이며, 감쇠비는 $\\zeta = \\frac{c}{2\\sqrt{km}}$ 입니다.

| 항목 | 기호 | 수식 |
|---|---|---|
| 고유진동수 | $\\omega_n$ | $\\sqrt{k/m}$ |
| 감쇠비 | $\\zeta$ | $\\frac{c}{2\\sqrt{km}}$ |

## 2. 응답 그래프 및 행렬식

![동역학 응답 곡선](plot.png)

행렬 표현:

$$
\\mathbf{M}\\ddot{\\mathbf{u}} + \\mathbf{K}\\mathbf{u} = \\begin{bmatrix} F_1 \\\\ F_2 \\end{bmatrix}
$$

> [!IMPORTANT]
> 공진 회피 조건: $\\omega / \\omega_n \\notin [0.8, 1.2]$

```python
omega_n = (k / m) ** 0.5
```
""",
                encoding="utf-8",
            )

            out_dir = root / "out"
            outputs = convert_file(md_path, out_dir, ["hwpx", "docx", "pptx"])

            # 1) Verify HWPX (including isEmbeded="1" manifest fix for HWP Viewer!)
            hwpx_path = outputs["hwpx"]
            self.assertTrue(hwpx_path.exists())
            from hwpx import HwpxDocument
            from hwpx.tools.package_validator import validate_package

            pkg_rep = validate_package(str(hwpx_path))
            pkg_errs = [i for i in pkg_rep.issues if getattr(i, "level", "") == "ERROR"]
            self.assertEqual(pkg_errs, [], f"HWPX package errors: {pkg_errs}")

            hdoc = HwpxDocument.open(str(hwpx_path))
            val_rep = hdoc.validate()
            self.assertEqual(len(val_rep.issues), 0, f"HWPX schema issues: {val_rep.issues}")

            with zipfile.ZipFile(hwpx_path) as zf:
                sec = etree.fromstring(zf.read("Contents/section0.xml"))
                hpf = etree.fromstring(zf.read("Contents/content.hpf"))
                eqs = sec.findall(f".//{{{HP_NS}}}equation")
                pics = sec.findall(f".//{{{HP_NS}}}pic")
                tbls = sec.findall(f".//{{{HP_NS}}}tbl")
                self.assertEqual(len(eqs), 9)
                self.assertEqual(len(pics), 1)
                self.assertEqual(len(tbls), 1)

                # Verify isEmbeded="1" on every BinData manifest item (prevents broken image icon in HWP Viewer)
                img_items = [
                    it for it in hpf.findall(f".//{{{OPF_NS}}}item")
                    if (it.get("href") or "").startswith("BinData/")
                ]
                self.assertEqual(len(img_items), 1)
                for it in img_items:
                    self.assertEqual(it.get("isEmbeded"), "1")
                    self.assertIn(it.get("href"), zf.namelist())

                # Verify <hp:pic> references the exact manifest id and has <hp:shapeComment/>
                hc_img = pics[0].find(f"{{{HC_NS}}}img")
                self.assertIsNotNone(hc_img)
                self.assertEqual(hc_img.get("binaryItemIDRef"), img_items[0].get("id"))
                self.assertIsNotNone(pics[0].find(f"{{{HP_NS}}}shapeComment"))

                # Ensure all equation boxes are non-zero
                for eq in eqs:
                    sz = eq.find(f"{{{HP_NS}}}sz")
                    self.assertIsNotNone(sz)
                    self.assertGreater(int(sz.get("width", "0")), 0)
                    self.assertGreater(int(sz.get("height", "0")), 0)

            # 2) Verify DOCX
            docx_path = outputs["docx"]
            self.assertTrue(docx_path.exists())
            import docx
            wdoc = docx.Document(str(docx_path))
            self.assertEqual(len(wdoc.tables), 1)
            with zipfile.ZipFile(docx_path) as zf:
                doc_xml = etree.fromstring(zf.read("word/document.xml"))
                omaths = doc_xml.findall(f".//{{{M_NS}}}oMath")
                self.assertEqual(len(omaths), 9)
                self.assertEqual(len(doc_xml.findall(f".//{{{M_NS}}}r/{{{A_NS}}}rPr")), 0)

            # 3) Verify PPTX (native OMML + mc:AlternateContent + unique IDs + 0 w:rPr)
            pptx_path = outputs["pptx"]
            self.assertTrue(pptx_path.exists())
            from pptx import Presentation
            prs = Presentation(str(pptx_path))
            self.assertGreaterEqual(len(prs.slides), 3)
            with zipfile.ZipFile(pptx_path) as zf:
                slide_names = [n for n in zf.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml")]
                total_alt = 0
                total_a14m = 0
                for sn in slide_names:
                    sxml = etree.fromstring(zf.read(sn))
                    total_alt += len(sxml.findall(f".//{{{MC_NS}}}AlternateContent"))
                    total_a14m += len(sxml.findall(f".//{{{A14_NS}}}m"))
                    self.assertEqual(len(sxml.findall(f".//{{{W_NS}}}rPr")), 0)
                    ids = [el.get("id") for el in sxml.findall(f".//{{{P_NS}}}cNvPr")]
                    self.assertEqual(len(ids), len(set(ids)), f"Duplicate cNvPr id in {sn}: {ids}")
                self.assertGreater(total_alt, 0)
                self.assertGreater(total_a14m, 0)

    def test_cli_real_workspace_doc(self) -> None:
        real_md = Path("/Users/yonghwaheo/Documents/antigravity/crash_pad/USER_MANUAL.md")
        if not real_md.exists():
            self.skipTest("crash_pad/USER_MANUAL.md not found")
        with tempfile.TemporaryDirectory() as td:
            rc = cli_main([str(real_md), "--to", "all", "-o", td])
            self.assertEqual(rc, 0)
            for ext in (".hwpx", ".docx", ".pptx"):
                out = Path(td) / f"USER_MANUAL{ext}"
                self.assertTrue(out.exists() and out.stat().st_size > 5000, f"Missing or tiny {out}")


if __name__ == "__main__":
    unittest.main()
