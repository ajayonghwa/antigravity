"""Unit & end-to-end tests for HTML (.html/.htm) -> HWPX / DOCX / PPTX conversion."""

from __future__ import annotations

import base64
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from lxml import etree
from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from md_doc_converter.cli import main as cli_main
from md_doc_converter.html_parser import parse_html
from md_doc_converter.ir import (
    BlockQuoteBlock,
    CodeBlock,
    DisplayMathBlock,
    HeadingBlock,
    ImageBlock,
    InlineMath,
    ListBlock,
    TableBlock,
)

HP_NS = "http://www.hancom.co.kr/hwpml/2011/paragraph"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
OPF_NS = "http://www.idpf.org/2007/opf/"


def _make_base64_png() -> str:
    buf = io.BytesIO()
    Image.new("RGB", (320, 180), color=(210, 230, 255)).save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


class TestHtmlParserAndExporters(unittest.TestCase):
    def test_parse_html_with_katex_table_caption_and_base64_image(self) -> None:
        data_uri = _make_base64_png()
        html = f"""<!DOCTYPE html>
<html>
<head><title>HTML 해석 보고서</title><style>body {{ color: red; }}</style></head>
<body>
  <script>console.log("ignored");</script>
  <h1>1. 개요</h1>
  <p>본문 인라인 수식 $E = mc^2$ 및 KaTeX 수식
    <span class="katex"><math><semantics><annotation encoding="application/x-tex">\\omega_n = \\sqrt{{k/m}}</annotation></semantics></math></span>
  입니다.</p>

  <div class="katex-display">
    <math display="block"><semantics><annotation encoding="application/x-tex">F = \\frac{{1}}{{2}} k x^2</annotation></semantics></math>
  </div>

  <h2>1.1 파라미터 표</h2>
  <table>
    <caption>입력 변수 정의</caption>
    <thead><tr><th>변수</th><th>수식</th></tr></thead>
    <tbody><tr><td>감쇠비</td><td>$\\zeta = \\frac{{c}}{{2\\sqrt{{km}}}}$</td></tr></tbody>
  </table>

  <figure>
    <img src="{data_uri}" alt="응답 그래프"/>
    <figcaption>주파수 응답 곡선</figcaption>
  </figure>

  <!-- style: 주석문 -->
  <p>스타일 주석으로 지정한 문단입니다.</p>

  <blockquote><p>[!NOTE] 공진 회피 주의</p></blockquote>
  <pre><code class="language-python">x = 42</code></pre>
  <ul><li>항목 1</li><li>항목 2</li></ul>
</body>
</html>"""

        ir = parse_html(html)
        self.assertEqual(ir.title, "HTML 해석 보고서")
        types = [type(b) for b in ir.blocks]
        self.assertIn(HeadingBlock, types)
        self.assertIn(DisplayMathBlock, types)
        self.assertIn(TableBlock, types)
        self.assertIn(ImageBlock, types)
        self.assertIn(BlockQuoteBlock, types)
        self.assertIn(CodeBlock, types)
        self.assertIn(ListBlock, types)

        # Ensure script/style text did NOT leak
        all_plain = " ".join(
            ir.plain_text_of_inlines(b.inlines)
            for b in ir.blocks
            if hasattr(b, "inlines")
        )
        self.assertNotIn("console.log", all_plain)
        self.assertNotIn("color: red", all_plain)

        tbl = next(b for b in ir.blocks if isinstance(b, TableBlock))
        self.assertEqual(tbl.caption, "입력 변수 정의")
        self.assertTrue(any(isinstance(n, InlineMath) for n in tbl.rows[0][1].inlines))

        img = next(b for b in ir.blocks if isinstance(b, ImageBlock))
        self.assertEqual(img.caption, "주파수 응답 곡선")
        self.assertIsNotNone(img.resolved_path)
        self.assertTrue(img.resolved_path.exists())

    def test_cli_html_to_hwpx_docx_pptx(self) -> None:
        data_uri = _make_base64_png()
        html = f"""<html><body>
<h1>1. 진동 해석</h1>
<h2>1-1 지배 방정식</h2>
<p>운동방정식 $$m\\ddot{{u}} + k u = 0$$ 및 고유진동수 $\\omega_n = \\sqrt{{k/m}}$ 입니다.</p>
<table><caption>핵심 변수</caption><tr><th>기호</th><th>의미</th></tr><tr><td>$\\omega_n$</td><td>고유진동수</td></tr></table>
<figure><img src="{data_uri}"/><figcaption>응답 곡선</figcaption></figure>
</body></html>"""

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            html_path = root / "report.html"
            html_path.write_text(html, encoding="utf-8")
            out_dir = root / "out"

            rc = cli_main([str(html_path), "--to", "all", "-o", str(out_dir)])
            self.assertEqual(rc, 0)

            hwpx_path = out_dir / "report.hwpx"
            docx_path = out_dir / "report.docx"
            pptx_path = out_dir / "report.pptx"
            for p in (hwpx_path, docx_path, pptx_path):
                self.assertTrue(p.exists() and p.stat().st_size > 4000, f"Missing/tiny {p}")

            # Verify HWPX equations + embedded base64 image with isEmbeded="1"
            from hwpx import HwpxDocument
            from hwpx.tools.package_validator import validate_package

            pkg_rep = validate_package(str(hwpx_path))
            self.assertEqual([i for i in pkg_rep.issues if getattr(i, "level", "") == "ERROR"], [])
            hdoc = HwpxDocument.open(str(hwpx_path))
            self.assertEqual(len(hdoc.validate().issues), 0)

            with zipfile.ZipFile(hwpx_path) as zf:
                sec = etree.fromstring(zf.read("Contents/section0.xml"))
                hpf = etree.fromstring(zf.read("Contents/content.hpf"))
                self.assertEqual(len(sec.findall(f".//{{{HP_NS}}}equation")), 3)
                self.assertEqual(len(sec.findall(f".//{{{HP_NS}}}pic")), 1)
                self.assertEqual(len(sec.findall(f".//{{{HP_NS}}}tbl")), 1)
                img_items = [
                    it for it in hpf.findall(f".//{{{OPF_NS}}}item")
                    if (it.get("href") or "").startswith("BinData/")
                ]
                self.assertEqual(len(img_items), 1)
                self.assertEqual(img_items[0].get("isEmbeded"), "1")

            # Verify DOCX equations
            with zipfile.ZipFile(docx_path) as zf:
                dxml = etree.fromstring(zf.read("word/document.xml"))
                self.assertEqual(len(dxml.findall(f".//{{{M_NS}}}oMath")), 3)


if __name__ == "__main__":
    unittest.main()
