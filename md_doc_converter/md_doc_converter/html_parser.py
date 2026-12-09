"""HTML + LaTeX/KaTeX math + table + image (including base64 data URI) parser -> DocumentIR.

Reuses the exact same DocumentIR, StyleProfile, equation engine, and HWPX/DOCX/PPTX exporters.
Zero additional third-party dependencies (uses ``lxml.html``, already required by the project).
"""

from __future__ import annotations

import base64
import hashlib
import re
import tempfile
from pathlib import Path
from typing import Literal

from lxml import etree, html as lxml_html

from .ir import (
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
    ListItem,
    ParagraphBlock,
    TableBlock,
    TableCell,
    TextRun,
)
from .md_parser import _attach_adjacent_captions

_SKIP_TAGS = {"script", "style", "noscript", "template", "head", "meta", "link", "iframe", "svg"}
_CONTAINER_TAGS = {"html", "body", "main", "article", "section", "div", "header", "footer", "aside", "center"}
_HEADING_TAGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}

_STYLE_COMMENT_RE = re.compile(r"^\s*style\s*:\s*(.+?)\s*$", re.IGNORECASE)
_CAPTION_COMMENT_RE = re.compile(r"^\s*caption\s*:\s*(.+?)\s*$", re.IGNORECASE)
_DATA_URI_RE = re.compile(r"^data:image/([a-zA-Z0-9.+-]+);base64,(.+)$", re.DOTALL)
_CALLOUT_RE = re.compile(r"^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*", re.IGNORECASE)

# Math token patterns in plain HTML text: $$...$$, \[...\], \(...\), $...$
_TEXT_MATH_RE = re.compile(
    r"(\$\$(.+?)\$\$|\\\[(.+?)\\\]|\\\((.+?)\\\)|(?<!\\)\$(?!\s)([^$\n]+?)(?<!\s)\$(?!\d))",
    re.DOTALL,
)


def _tag_name(el: etree._Element) -> str:
    if not isinstance(el.tag, str):
        return ""
    return el.tag.split("}", 1)[-1].lower()


def _classes(el: etree._Element) -> set[str]:
    return {c.strip().lower() for c in (el.get("class") or "").split() if c.strip()}


def _decode_data_uri_image(src: str) -> Path | None:
    """Decode ``data:image/...;base64,...`` into a deterministic temp file so all exporters work identically."""
    m = _DATA_URI_RE.match(src.strip())
    if not m:
        return None
    mime_sub = m.group(1).lower()
    ext = {"jpeg": "jpg", "svg+xml": "svg", "x-icon": "ico"}.get(mime_sub, mime_sub)
    try:
        raw = base64.b64decode(re.sub(r"\s+", "", m.group(2)))
    except Exception:
        return None
    digest = hashlib.sha1(raw).hexdigest()[:16]
    cache_dir = Path(tempfile.gettempdir()) / "md_doc_converter_html_imgs"
    cache_dir.mkdir(parents=True, exist_ok=True)
    out = cache_dir / f"img_{digest}.{ext}"
    if not out.exists():
        out.write_bytes(raw)
    return out


def _extract_katex_or_mathml_latex(el: etree._Element) -> tuple[str, bool] | None:
    """Extract (latex, is_display) from pre-rendered KaTeX / MathJax / MathML nodes."""
    tag = _tag_name(el)
    cls = _classes(el)

    is_math_wrapper = (
        tag in ("math", "mjx-container")
        or "katex" in cls
        or "katex-display" in cls
        or "math" in cls
        or "arithmatex" in cls
    )
    if not is_math_wrapper:
        return None

    is_display = (
        "katex-display" in cls
        or "display" in cls
        or (el.get("display") or "").lower() == "block"
        or (el.get("display") or "").lower() == "true"
        or tag == "div"
    )

    # 1) Look for <annotation encoding="application/x-tex"> (standard in KaTeX & MathJax)
    for ann in el.iter():
        if _tag_name(ann) == "annotation":
            enc = (ann.get("encoding") or "").lower()
            if "tex" in enc or not enc:
                tex = "".join(ann.itertext()).strip()
                if tex:
                    return tex, is_display

    # 2) Look for data-tex / data-latex attribute
    for attr in ("data-tex", "data-latex", "aria-label"):
        val = (el.get(attr) or "").strip()
        if val and attr != "aria-label":
            return val, is_display

    # 3) Arithmatex / MathJax raw text inside <span class="arithmatex">\( ... \)</span>
    if "arithmatex" in cls or "math" in cls:
        raw = "".join(el.itertext()).strip()
        for open_d, close_d, disp in (("$$", "$$", True), ("\\[", "\\]", True), ("\\(", "\\)", False), ("$", "$", False)):
            if raw.startswith(open_d) and raw.endswith(close_d) and len(raw) > len(open_d) + len(close_d):
                return raw[len(open_d) : -len(close_d)].strip(), disp

    return None


def _normalize_ws(text: str, preserve: bool = False) -> str:
    if preserve:
        return text
    return re.sub(r"[ \t\r\n]+", " ", text)


class _HtmlIRBuilder:
    def __init__(self, base_dir: Path | None) -> None:
        self.base_dir = base_dir

    def resolve_image(self, src: str) -> Path | None:
        if not src:
            return None
        if src.startswith("data:image/"):
            return _decode_data_uri_image(src)
        if src.startswith(("http://", "https://")):
            return None
        p = Path(src)
        if p.is_absolute():
            return p if p.exists() else None
        if self.base_dir is not None:
            cand = (self.base_dir / p).resolve()
            if cand.exists():
                return cand
            flat = (self.base_dir / p.name).resolve()
            if flat.exists():
                return flat
            for hit in self.base_dir.rglob(p.name):
                if hit.is_file():
                    return hit.resolve()
        return p.resolve() if p.exists() else None

    def _split_text_with_math(
        self,
        text: str,
        out: list[InlineNode],
        *,
        bold: bool,
        italic: bool,
        strike: bool,
        code: bool,
        link_url: str | None,
    ) -> None:
        if not text:
            return
        if code:
            out.append(TextRun(text=text, bold=bold, italic=italic, strike=strike, code=True, link_url=link_url))
            return

        pos = 0
        for m in _TEXT_MATH_RE.finditer(text):
            if m.start() > pos:
                chunk = _normalize_ws(text[pos : m.start()])
                if chunk:
                    out.append(TextRun(text=chunk, bold=bold, italic=italic, strike=strike, link_url=link_url))
            latex = next((g for g in m.groups()[1:] if g is not None), "").strip()
            if latex:
                out.append(InlineMath(latex=latex))
            pos = m.end()
        if pos < len(text):
            tail = _normalize_ws(text[pos:])
            if tail:
                out.append(TextRun(text=tail, bold=bold, italic=italic, strike=strike, link_url=link_url))

    def collect_inlines(
        self,
        el: etree._Element,
        *,
        bold: bool = False,
        italic: bool = False,
        strike: bool = False,
        code: bool = False,
        link_url: str | None = None,
    ) -> list[InlineNode]:
        nodes: list[InlineNode] = []
        if el.text:
            self._split_text_with_math(
                el.text, nodes, bold=bold, italic=italic, strike=strike, code=code, link_url=link_url
            )

        for child in el:
            if isinstance(child, etree._Comment):
                if child.tail:
                    self._split_text_with_math(
                        child.tail, nodes, bold=bold, italic=italic, strike=strike, code=code, link_url=link_url
                    )
                continue

            tag = _tag_name(child)
            if tag in _SKIP_TAGS:
                if child.tail:
                    self._split_text_with_math(
                        child.tail, nodes, bold=bold, italic=italic, strike=strike, code=code, link_url=link_url
                    )
                continue

            # Pre-rendered KaTeX / MathJax math node
            math_hit = _extract_katex_or_mathml_latex(child)
            if math_hit is not None:
                tex, _ = math_hit
                nodes.append(InlineMath(latex=tex))
            elif tag == "br":
                nodes.append(LineBreak(hard=True))
            elif tag == "img":
                src = (child.get("src") or "").strip()
                alt = (child.get("alt") or child.get("title") or "").strip()
                nodes.append(InlineImage(src=src, alt=alt, resolved_path=self.resolve_image(src)))
            else:
                c_bold = bold or tag in ("b", "strong")
                c_italic = italic or tag in ("i", "em", "cite")
                c_strike = strike or tag in ("s", "del", "strike")
                c_code = code or tag in ("code", "kbd", "samp", "tt")
                c_link = child.get("href") if tag == "a" else link_url
                nodes.extend(
                    self.collect_inlines(
                        child,
                        bold=c_bold,
                        italic=c_italic,
                        strike=c_strike,
                        code=c_code,
                        link_url=c_link,
                    )
                )

            if child.tail:
                self._split_text_with_math(
                    child.tail, nodes, bold=bold, italic=italic, strike=strike, code=code, link_url=link_url
                )

        return self._trim_inlines(nodes)

    @staticmethod
    def _trim_inlines(nodes: list[InlineNode]) -> list[InlineNode]:
        # Strip leading/trailing pure-whitespace TextRuns
        while nodes and isinstance(nodes[0], TextRun) and not nodes[0].text.strip():
            nodes.pop(0)
        while nodes and isinstance(nodes[-1], TextRun) and not nodes[-1].text.strip():
            nodes.pop()
        if nodes and isinstance(nodes[0], TextRun):
            nodes[0].text = nodes[0].text.lstrip()
        if nodes and isinstance(nodes[-1], TextRun):
            nodes[-1].text = nodes[-1].text.rstrip()
        return [n for n in nodes if not (isinstance(n, TextRun) and not n.text)]

    def parse_children_as_blocks(self, parent: etree._Element) -> list[BlockNode]:
        blocks: list[BlockNode] = []
        pending_style: str | None = None
        pending_caption: str | None = None
        loose_inlines: list[InlineNode] = []

        def apply_pending(blk: BlockNode) -> BlockNode:
            nonlocal pending_style, pending_caption
            if pending_style is not None:
                blk.style_name = pending_style
                pending_style = None
            if pending_caption is not None:
                if isinstance(blk, (TableBlock, ImageBlock)):
                    blk.caption = pending_caption
                pending_caption = None
            return blk

        def flush_loose() -> None:
            nonlocal loose_inlines
            trimmed = self._trim_inlines(loose_inlines)
            loose_inlines = []
            if trimmed:
                blocks.append(apply_pending(ParagraphBlock(inlines=trimmed)))

        if parent.text and parent.text.strip():
            self._split_text_with_math(
                parent.text, loose_inlines, bold=False, italic=False, strike=False, code=False, link_url=None
            )

        for child in parent:
            if isinstance(child, etree._Comment):
                cm_txt = (child.text or "").strip()
                sm = _STYLE_COMMENT_RE.match(cm_txt)
                if sm:
                    flush_loose()
                    pending_style = sm.group(1).strip()
                else:
                    capm = _CAPTION_COMMENT_RE.match(cm_txt)
                    if capm:
                        flush_loose()
                        pending_caption = capm.group(1).strip()
                if child.tail and child.tail.strip():
                    self._split_text_with_math(
                        child.tail, loose_inlines, bold=False, italic=False, strike=False, code=False, link_url=None
                    )
                continue

            tag = _tag_name(child)
            if tag in _SKIP_TAGS:
                if child.tail and child.tail.strip():
                    self._split_text_with_math(
                        child.tail, loose_inlines, bold=False, italic=False, strike=False, code=False, link_url=None
                    )
                continue

            # Pre-rendered display math block (<div class="katex-display"> / <math display="block">)
            math_hit = _extract_katex_or_mathml_latex(child)
            if math_hit is not None:
                tex, is_disp = math_hit
                if is_disp:
                    flush_loose()
                    blocks.append(apply_pending(DisplayMathBlock(latex=tex)))
                else:
                    loose_inlines.append(InlineMath(latex=tex))
            elif tag in _HEADING_TAGS:
                flush_loose()
                inlines = self.collect_inlines(child)
                if inlines:
                    blocks.append(apply_pending(HeadingBlock(level=_HEADING_TAGS[tag], inlines=inlines)))
            elif tag == "p":
                flush_loose()
                blocks.extend(self._parse_paragraph_el(child, apply_pending))
            elif tag == "pre":
                flush_loose()
                blocks.append(apply_pending(self._parse_code_el(child)))
            elif tag == "hr":
                flush_loose()
                blocks.append(apply_pending(HorizontalRuleBlock()))
            elif tag == "blockquote":
                flush_loose()
                blocks.append(apply_pending(self._parse_blockquote_el(child)))
            elif tag in ("ul", "ol"):
                flush_loose()
                blocks.append(apply_pending(self._parse_list_el(child, ordered=(tag == "ol"))))
            elif tag == "table":
                flush_loose()
                blocks.append(apply_pending(self._parse_table_el(child)))
            elif tag == "figure":
                flush_loose()
                fig_blk = self._parse_figure_el(child)
                if fig_blk is not None:
                    blocks.append(apply_pending(fig_blk))
            elif tag == "img":
                flush_loose()
                src = (child.get("src") or "").strip()
                alt = (child.get("alt") or child.get("title") or "").strip()
                blocks.append(
                    apply_pending(
                        ImageBlock(src=src, alt=alt, caption=alt, resolved_path=self.resolve_image(src))
                    )
                )
            elif tag in _CONTAINER_TAGS:
                flush_loose()
                sub = self.parse_children_as_blocks(child)
                if sub:
                    sub[0] = apply_pending(sub[0])
                    blocks.extend(sub)
            else:
                # Inline element sitting directly inside a container (e.g., <strong>, <a>, <span>)
                c_bold = tag in ("b", "strong")
                c_italic = tag in ("i", "em")
                c_strike = tag in ("s", "del", "strike")
                c_code = tag in ("code", "kbd", "samp", "tt")
                c_link = child.get("href") if tag == "a" else None
                if tag == "br":
                    loose_inlines.append(LineBreak(hard=True))
                else:
                    loose_inlines.extend(
                        self.collect_inlines(
                            child, bold=c_bold, italic=c_italic, strike=c_strike, code=c_code, link_url=c_link
                        )
                    )

            if child.tail and child.tail.strip():
                self._split_text_with_math(
                    child.tail, loose_inlines, bold=False, italic=False, strike=False, code=False, link_url=None
                )

        flush_loose()
        return blocks

    def _parse_paragraph_el(self, el: etree._Element, apply_pending) -> list[BlockNode]:
        raw_full = "".join(el.itertext()).strip()
        # Standalone display math paragraph: $$...$$ or \[...\]
        if (raw_full.startswith("$$") and raw_full.endswith("$$") and raw_full.count("$$") == 2) or (
            raw_full.startswith("\\[") and raw_full.endswith("\\]")
        ):
            inner = raw_full[2:-2].strip()
            if inner:
                return [apply_pending(DisplayMathBlock(latex=inner))]

        inlines = self.collect_inlines(el)
        if not inlines:
            return []
        meaningful = [n for n in inlines if not (isinstance(n, TextRun) and not n.text.strip())]
        if len(meaningful) == 1 and isinstance(meaningful[0], InlineImage):
            img = meaningful[0]
            return [
                apply_pending(
                    ImageBlock(src=img.src, alt=img.alt, caption=img.alt, resolved_path=img.resolved_path)
                )
            ]
        return [apply_pending(ParagraphBlock(inlines=inlines))]

    def _parse_code_el(self, el: etree._Element) -> CodeBlock:
        lang = ""
        code_child = el.find("code")
        target = code_child if code_child is not None else el
        for cls in (target.get("class") or "").split():
            if cls.startswith("language-"):
                lang = cls[len("language-"):]
                break
            if cls.startswith("lang-"):
                lang = cls[len("lang-"):]
                break
        code_txt = "".join(target.itertext()).rstrip("\n")
        return CodeBlock(code=code_txt, language=lang)

    def _parse_blockquote_el(self, el: etree._Element) -> BlockQuoteBlock:
        inner = self.parse_children_as_blocks(el)
        callout_type = None
        if inner and isinstance(inner[0], ParagraphBlock) and inner[0].inlines:
            first = inner[0].inlines[0]
            if isinstance(first, TextRun):
                cm = _CALLOUT_RE.match(first.text)
                if cm:
                    callout_type = cm.group(1).upper()
                    rem = first.text[cm.end():].lstrip()
                    if rem:
                        first.text = rem
                    else:
                        inner[0].inlines.pop(0)
        return BlockQuoteBlock(blocks=inner, callout_type=callout_type)

    def _parse_list_el(self, el: etree._Element, *, ordered: bool) -> ListBlock:
        try:
            start = int(el.get("start") or 1)
        except ValueError:
            start = 1
        items: list[ListItem] = []
        for li in el:
            if _tag_name(li) != "li":
                continue
            sub_blocks = self.parse_children_as_blocks(li)
            if sub_blocks and isinstance(sub_blocks[0], ParagraphBlock):
                items.append(ListItem(inlines=sub_blocks[0].inlines, children=sub_blocks[1:]))
            else:
                items.append(ListItem(inlines=[], children=sub_blocks))
        return ListBlock(ordered=ordered, start=start, items=items)

    def _parse_figure_el(self, el: etree._Element) -> BlockNode | None:
        cap_el = el.find(".//figcaption")
        caption = "".join(cap_el.itertext()).strip() if cap_el is not None else ""
        img_el = el.find(".//img")
        if img_el is not None:
            src = (img_el.get("src") or "").strip()
            alt = (img_el.get("alt") or img_el.get("title") or "").strip()
            return ImageBlock(
                src=src,
                alt=alt,
                caption=caption or alt,
                resolved_path=self.resolve_image(src),
            )
        tbl_el = el.find(".//table")
        if tbl_el is not None:
            tb = self._parse_table_el(tbl_el)
            if caption and not tb.caption:
                tb.caption = caption
            return tb
        return None

    def _parse_table_el(self, el: etree._Element) -> TableBlock:
        cap_el = el.find("caption")
        caption = "".join(cap_el.itertext()).strip() if cap_el is not None else ""

        headers: list[TableCell] = []
        rows: list[list[TableCell]] = []
        alignments: list[Literal["left", "center", "right"]] = []

        def parse_align(cell_el: etree._Element) -> Literal["left", "center", "right"]:
            al = (cell_el.get("align") or "").lower()
            st = (cell_el.get("style") or "").lower()
            if al == "center" or "text-align:center" in st.replace(" ", ""):
                return "center"
            if al == "right" or "text-align:right" in st.replace(" ", ""):
                return "right"
            return "left"

        tr_list: list[tuple[bool, etree._Element]] = []
        for child in el:
            t = _tag_name(child)
            if t == "thead":
                for tr in child:
                    if _tag_name(tr) == "tr":
                        tr_list.append((True, tr))
            elif t in ("tbody", "tfoot"):
                for tr in child:
                    if _tag_name(tr) == "tr":
                        tr_list.append((False, tr))
            elif t == "tr":
                tr_list.append((False, child))

        for ri, (in_thead, tr) in enumerate(tr_list):
            cells: list[TableCell] = []
            all_th = True
            for c_el in tr:
                ct = _tag_name(c_el)
                if ct not in ("th", "td"):
                    continue
                if ct != "th":
                    all_th = False
                is_hdr = in_thead or (ct == "th")
                cells.append(
                    TableCell(
                        inlines=self.collect_inlines(c_el),
                        align=parse_align(c_el),
                        is_header=is_hdr,
                    )
                )
            if not cells:
                continue
            if not headers and (in_thead or (ri == 0 and all_th)):
                headers = cells
                alignments = [c.align for c in cells]
            else:
                rows.append(cells)

        return TableBlock(headers=headers, rows=rows, alignments=alignments, caption=caption)


def parse_html(
    html_text: str,
    *,
    source_path: Path | str | None = None,
    base_dir: Path | str | None = None,
) -> DocumentIR:
    """Parse an HTML document into DocumentIR (reusing all downstream exporters & styles)."""
    src_path = Path(source_path).resolve() if source_path else None
    b_dir = Path(base_dir).resolve() if base_dir else (src_path.parent if src_path else Path.cwd())

    root = lxml_html.fromstring(html_text)
    title_el = root.find(".//title")
    title = "".join(title_el.itertext()).strip() if title_el is not None else ""

    body = root.find(".//body")
    target_root = body if body is not None else root

    builder = _HtmlIRBuilder(b_dir)
    blocks = _attach_adjacent_captions(builder.parse_children_as_blocks(target_root))

    if not title:
        for b in blocks:
            if isinstance(b, HeadingBlock) and b.level == 1:
                title = DocumentIR().plain_text_of_inlines(b.inlines).strip()
                break
    if not title and src_path:
        title = src_path.stem

    return DocumentIR(
        title=title,
        source_path=src_path,
        base_dir=b_dir,
        blocks=blocks,
    )


def parse_html_file(path: Path | str) -> DocumentIR:
    p = Path(path).resolve()
    return parse_html(p.read_text(encoding="utf-8"), source_path=p, base_dir=p.parent)
