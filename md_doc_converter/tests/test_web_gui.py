"""Tests for the 100% offline local browser GUI (web_gui.py)."""

from __future__ import annotations

import base64
import io
import json
import sys
import unittest
import zipfile
from pathlib import Path

from lxml import etree
from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from md_doc_converter.web_gui import (
    INDEX_HTML,
    _JOBS,
    handle_convert_payload,
    handle_extract_style_payload,
)

HP_NS = "http://www.hancom.co.kr/hwpml/2011/paragraph"
OPF_NS = "http://www.idpf.org/2007/opf/"


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (400, 200), (225, 240, 255)).save(buf, format="PNG")
    return buf.getvalue()


class TestWebGuiBackend(unittest.TestCase):
    def test_index_html_is_100_percent_offline(self) -> None:
        self.assertNotIn("http://", INDEX_HTML)
        self.assertNotIn("https://", INDEX_HTML)
        self.assertIn("/api/convert", INDEX_HTML)
        self.assertIn("/api/extract-style", INDEX_HTML)

    def test_convert_md_with_uploaded_image_and_zip_bundle(self) -> None:
        md = """# 1. 웹 GUI 테스트

수식 $E = mc^2$ 및 표 테스트입니다.

표 1. 테스트 표

| 항목 | 값 |
|---|---|
| 질량 | $m = 10$ |

![테스트 그래프](figures/plot.png)
"""
        res = handle_convert_payload(
            {
                "documents": [{"name": "demo.md", "data_b64": _b64(md.encode("utf-8"))}],
                "assets": [{"name": "plot.png", "data_b64": _b64(_png_bytes())}],
                "formats": ["hwpx", "docx"],
                "style_mode": "default",
                "table_theme": "plain",
                "table_caption_pos": "top",
                "figure_caption_pos": "bottom",
            }
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res.get("warnings"), [])
        self.assertEqual(len(res["files"]), 2)
        self.assertIsNotNone(res["zip_url"])

        job = _JOBS[res["job_id"]]
        hwpx_path = next(p for k, p in job["files"].items() if k.endswith(".hwpx"))
        with zipfile.ZipFile(hwpx_path) as zf:
            sec = etree.fromstring(zf.read("Contents/section0.xml"))
            hpf = etree.fromstring(zf.read("Contents/content.hpf"))
            self.assertEqual(len(sec.findall(f".//{{{HP_NS}}}equation")), 2)
            self.assertEqual(len(sec.findall(f".//{{{HP_NS}}}pic")), 1)
            img_items = [
                it for it in hpf.findall(f".//{{{OPF_NS}}}item")
                if (it.get("href") or "").startswith("BinData/")
            ]
            self.assertEqual(len(img_items), 1)
            self.assertEqual(img_items[0].get("isEmbeded"), "1")

    def test_template_inheritance_and_extract_style_via_gui_api(self) -> None:
        # Step 1: Create a reference .hwpx using official_kr preset
        ref_res = handle_convert_payload(
            {
                "documents": [{"name": "ref.md", "data_b64": _b64("# 1. 기준 양식\n\n더미 본문\n".encode("utf-8"))}],
                "formats": ["hwpx"],
                "style_mode": "preset",
                "preset": "official_kr",
            }
        )
        ref_hwpx_path = next(p for k, p in _JOBS[ref_res["job_id"]]["files"].items() if k.endswith(".hwpx"))
        ref_b64 = _b64(ref_hwpx_path.read_bytes())

        # Step 2: Extract style JSON via API
        ext = handle_extract_style_payload({"template_hwpx": {"name": "ref.hwpx", "data_b64": ref_b64}})
        self.assertTrue(ext["ok"])
        parsed_json = json.loads(ext["json_text"])
        self.assertEqual(parsed_json["styles"]["heading1"]["font"], "휴먼명조")

        # Step 3: Convert HTML using that reference .hwpx template via API
        html = "<html><body><h1>1. 새 HTML 보고서</h1><p>수식 $\\alpha + \\beta$</p></body></html>"
        out_res = handle_convert_payload(
            {
                "documents": [{"name": "new.html", "data_b64": _b64(html.encode("utf-8"))}],
                "formats": ["hwpx"],
                "style_mode": "template",
                "template_hwpx": {"name": "ref.hwpx", "data_b64": ref_b64},
            }
        )
        self.assertTrue(out_res["ok"])
        out_hwpx = next(p for k, p in _JOBS[out_res["job_id"]]["files"].items() if k.endswith(".hwpx"))
        with zipfile.ZipFile(out_hwpx) as zf:
            sec = etree.fromstring(zf.read("Contents/section0.xml"))
            txt = "".join(t.text or "" for t in sec.findall(f".//{{{HP_NS}}}t"))
            self.assertIn("1. 새 HTML 보고서", txt)
            self.assertNotIn("더미 본문", txt)
            self.assertEqual(len(sec.findall(f".//{{{HP_NS}}}equation")), 1)


if __name__ == "__main__":
    unittest.main()
