"""Markdown + LaTeX math + GFM table + image + style/caption directive parser."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from markdown_it import MarkdownIt
from markdown_it.token import Token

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

_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_CALLOUT_RE = re.compile(r"^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*", re.IGNORECASE)

# HTML comment directives: <!-- style: 스타일명 --> and <!-- caption: 캡션 텍스트 -->
_STYLE_COMMENT_RE = re.compile(r"^\s*<!--\s*style\s*:\s*(.+?)\s*-->\s*$", re.IGNORECASE)
_CAPTION_COMMENT_RE = re.compile(r"^\s*<!--\s*caption\s*:\s*(.+?)\s*-->\s*$", re.IGNORECASE)

# Natural Korean/English table caption lines placed right above or below a table
_TABLE_CAPTION_LINE_RE = re.compile(
    r"^\s*(?:[<\[(\s]*)(?:표|Table|TABLE)\s*(?:\d+(?:[.\-]\d+)*)?\s*(?:[>\])\.:\-]*)\s*(.*)$"
)
_FIGURE_CAPTION_LINE_RE = re.compile(
    r"^\s*(?:[<\[(\s]*)(?:그림|Fig\.?|Figure|FIGURE)\s*(?:\d+(?:[.\-]\d+)*)?\s*(?:[>\])\.:\-]*)\s*(.*)$"
)

_DISPLAY_MATH_PREFIX = "MDMATHDISPLAYTOKEN"
_INLINE_MATH_PREFIX = "MDMATHINLINETOKEN"
_PLACEHOLDER_RE = re.compile(r"(MDMATHDISPLAYTOKEN|MDMATHINLINETOKEN)(\d+)END")


def _extract_frontmatter(text: str) -> tuple[dict[str, str], str]:
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}, text
    meta: dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip('"').strip("'")
    return meta, text[m.end():]


def _protect_math(md_text: str) -> tuple[str, list[str], list[str]]:
    """Replace LaTeX math outside code fences/spans with safe alphanumeric placeholders."""
    display_store: list[str] = []
    inline_store: list[str] = []

    def add_display(latex: str) -> str:
        idx = len(display_store)
        display_store.append(latex.strip())
        return f"{_DISPLAY_MATH_PREFIX}{idx}END"

    def add_inline(latex: str) -> str:
        idx = len(inline_store)
        inline_store.append(latex.strip())
        return f"{_INLINE_MATH_PREFIX}{idx}END"

    out_lines: list[str] = []
    lines = md_text.splitlines(keepends=True)
    in_fence = False
    fence_char = ""
    fence_len = 0
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.lstrip(" ")

        if not in_fence:
            fm = re.match(r"^(`{3,}|~{3,})", stripped)
            if fm:
                in_fence = True
                fence_char = fm.group(1)[0]
                fence_len = len(fm.group(1))
                out_lines.append(line)
                i += 1
                continue
        else:
            if re.match(rf"^{re.escape(fence_char)}{{{fence_len},}}\s*$", stripped):
                in_fence = False
            out_lines.append(line)
            i += 1
            continue

        dm_open = re.match(r"^([ \t]*)\$\$[ \t]*\r?\n?$", line)
        if dm_open:
            indent = dm_open.group(1)
            j = i + 1
            buf: list[str] = []
            found_close = False
            while j < n:
                if re.match(r"^[ \t]*\$\$[ \t]*\r?\n?$", lines[j]):
                    found_close = True
                    break
                buf.append(lines[j])
                j += 1
            if found_close:
                tok = add_display("".join(buf))
                out_lines.append(f"{indent}{tok}\n")
                i = j + 1
                continue

        dm_single = re.match(r"^([ \t]*)\$\$(.+?)\$\$[ \t]*\r?\n?$", line)
        if dm_single and "$$" not in dm_single.group(2):
            indent = dm_single.group(1)
            tok = add_display(dm_single.group(2))
            out_lines.append(f"{indent}{tok}\n")
            i += 1
            continue

        bm_open = re.match(r"^([ \t]*)\\\[[ \t]*\r?\n?$", line)
        if bm_open:
            indent = bm_open.group(1)
            j = i + 1
            buf = []
            found_close = False
            while j < n:
                if re.match(r"^[ \t]*\\\][ \t]*\r?\n?$", lines[j]):
                    found_close = True
                    break
                buf.append(lines[j])
                j += 1
            if found_close:
                tok = add_display("".join(buf))
                out_lines.append(f"{indent}{tok}\n")
                i = j + 1
                continue

        out_lines.append(_protect_inline_math_in_line(line, add_inline, add_display))
        i += 1

    return "".join(out_lines), display_store, inline_store


def _protect_inline_math_in_line(line: str, add_inline, add_display) -> str:
    res: list[str] = []
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == "\\" and i + 1 < n and line[i + 1] == "$":
            res.append("\\$")
            i += 2
            continue
        if ch == "`":
            ticks = 1
            while i + ticks < n and line[i + ticks] == "`":
                ticks += 1
            end = line.find("`" * ticks, i + ticks)
            if end != -1:
                res.append(line[i : end + ticks])
                i = end + ticks
                continue
            res.append(line[i : i + ticks])
            i += ticks
            continue
        if ch == "\\" and i + 1 < n and line[i + 1] == "(":
            end = line.find("\\)", i + 2)
            if end != -1:
                res.append(add_inline(line[i + 2 : end]))
                i = end + 2
                continue
        if ch == "$" and i + 1 < n and line[i + 1] == "$":
            end = line.find("$$", i + 2)
            if end != -1 and end > i + 2:
                res.append(add_display(line[i + 2 : end]))
                i = end + 2
                continue
        if ch == "$":
            if i + 1 < n and line[i + 1] not in (" ", "\t", "\n", "\r", "$"):
                j = i + 1
                while j < n:
                    if line[j] == "\\" and j + 1 < n:
                        j += 2
                        continue
                    if line[j] == "$":
                        prev_ch = line[j - 1]
                        next_ch = line[j + 1] if j + 1 < n else ""
                        if prev_ch not in (" ", "\t") and not next_ch.isdigit():
                            content = line[i + 1 : j]
                            if content.strip():
                                res.append(add_inline(content))
                                i = j + 1
                                break
                        j += 1
                        continue
                    j += 1
                else:
                    res.append("$")
                    i += 1
                continue
        res.append(ch)
        i += 1
    return "".join(res)


def _inlines_plain(inlines: list[InlineNode]) -> str:
    out: list[str] = []
    for n in inlines:
        if isinstance(n, TextRun):
            out.append(n.text)
        elif isinstance(n, InlineMath):
            out.append(f"${n.latex}$")
        elif isinstance(n, LineBreak):
            out.append(" ")
    return "".join(out).strip()


def _is_standalone_caption_para(block: BlockNode, kind: Literal["table", "figure"]) -> str | None:
    """Return raw caption string if *block* is a short standalone Table/Figure caption paragraph."""
    if not isinstance(block, ParagraphBlock) or not block.inlines or block.style_name:
        return None
    if any(isinstance(n, InlineImage) for n in block.inlines):
        return None
    txt = _inlines_plain(block.inlines)
    if not txt or len(txt) > 140 or "\n" in txt:
        return None
    pattern = _TABLE_CAPTION_LINE_RE if kind == "table" else _FIGURE_CAPTION_LINE_RE
    m = pattern.match(txt)
    if not m:
        return None
    # Require either a number or delimiter/punctuation after 표/Table/그림/Figure so normal prose
    # like "표에서 알 수 있듯이..." is NOT falsely treated as a caption!
    if re.match(
        r"^\s*(?:[<\[(]\s*)?(?:표|Table|TABLE|그림|Fig\.?|Figure|FIGURE)\s*(?:\d+(?:[.\-]\d+)*|[>\]\):\-])",
        txt,
    ):
        return txt
    return None


def _attach_adjacent_captions(blocks: list[BlockNode]) -> list[BlockNode]:
    """Absorb adjacent standalone caption paragraphs into TableBlock.caption / ImageBlock.caption."""
    out: list[BlockNode] = []
    i = 0
    n = len(blocks)
    while i < n:
        b = blocks[i]
        # Recurse into blockquotes and list children
        if isinstance(b, BlockQuoteBlock):
            b.blocks = _attach_adjacent_captions(b.blocks)
        elif isinstance(b, ListBlock):
            for it in b.items:
                if it.children:
                    it.children = _attach_adjacent_captions(it.children)

        # Case 1: Caption paragraph immediately BEFORE a TableBlock (or ImageBlock without caption)
        if i + 1 < n and isinstance(blocks[i + 1], TableBlock) and not blocks[i + 1].caption:
            cap = _is_standalone_caption_para(b, "table")
            if cap is not None:
                blocks[i + 1].caption = cap
                i += 1
                continue

        if i + 1 < n and isinstance(blocks[i + 1], ImageBlock) and not blocks[i + 1].caption:
            cap = _is_standalone_caption_para(b, "figure")
            if cap is not None:
                blocks[i + 1].caption = cap
                i += 1
                continue

        # Case 2: TableBlock (without caption) followed immediately by a Table caption paragraph
        if isinstance(b, TableBlock) and not b.caption and i + 1 < n:
            cap = _is_standalone_caption_para(blocks[i + 1], "table")
            if cap is not None:
                b.caption = cap
                out.append(b)
                i += 2
                continue

        # Case 3: ImageBlock (without caption) followed immediately by a Figure caption paragraph
        if isinstance(b, ImageBlock) and not b.caption and i + 1 < n:
            cap = _is_standalone_caption_para(blocks[i + 1], "figure")
            if cap is not None:
                b.caption = cap
                out.append(b)
                i += 2
                continue

        out.append(b)
        i += 1
    return out


class _IRBuilder:
    def __init__(
        self,
        display_store: list[str],
        inline_store: list[str],
        base_dir: Path | None,
    ) -> None:
        self.display_store = display_store
        self.inline_store = inline_store
        self.base_dir = base_dir

    def resolve_image(self, src: str) -> Path | None:
        if not src or src.startswith(("http://", "https://", "data:")):
            return None
        p = Path(src)
        if p.is_absolute():
            return p if p.exists() else None
        if self.base_dir is not None:
            candidate = (self.base_dir / p).resolve()
            if candidate.exists():
                return candidate
            # Fallback 1: basename match directly in base_dir (e.g. browser multi-file upload)
            flat = (self.base_dir / p.name).resolve()
            if flat.exists():
                return flat
            # Fallback 2: search subdirectories of base_dir by basename
            for hit in self.base_dir.rglob(p.name):
                if hit.is_file():
                    return hit.resolve()
        return p.resolve() if p.exists() else None

    def parse_inlines(self, inline_token: Token) -> list[InlineNode]:
        nodes: list[InlineNode] = []
        bold = False
        italic = False
        strike = False
        link_url: str | None = None

        for tok in inline_token.children or []:
            t = tok.type
            if t == "strong_open":
                bold = True
            elif t == "strong_close":
                bold = False
            elif t == "em_open":
                italic = True
            elif t == "em_close":
                italic = False
            elif t == "s_open":
                strike = True
            elif t == "s_close":
                strike = False
            elif t == "link_open":
                link_url = tok.attrGet("href")
            elif t == "link_close":
                link_url = None
            elif t == "code_inline":
                nodes.append(
                    TextRun(
                        text=tok.content,
                        bold=bold,
                        italic=italic,
                        strike=strike,
                        code=True,
                        link_url=link_url,
                    )
                )
            elif t == "softbreak":
                nodes.append(LineBreak(hard=False))
            elif t == "hardbreak":
                nodes.append(LineBreak(hard=True))
            elif t == "image":
                src = tok.attrGet("src") or ""
                alt = tok.content or ""
                nodes.append(
                    InlineImage(
                        src=src,
                        alt=alt,
                        resolved_path=self.resolve_image(src),
                    )
                )
            elif t in ("text", "html_inline"):
                text = tok.content
                if t == "html_inline":
                    if re.match(r"^<br\s*/?>$", text.strip(), re.IGNORECASE):
                        nodes.append(LineBreak(hard=True))
                        continue
                    text = re.sub(r"<[^>]+>", "", text)
                    if not text:
                        continue
                self._expand_text_with_math(
                    text, nodes, bold=bold, italic=italic, strike=strike, link_url=link_url
                )
        return nodes

    def _expand_text_with_math(
        self,
        text: str,
        nodes: list[InlineNode],
        *,
        bold: bool,
        italic: bool,
        strike: bool,
        link_url: str | None,
    ) -> None:
        pos = 0
        for m in _PLACEHOLDER_RE.finditer(text):
            if m.start() > pos:
                chunk = text[pos : m.start()]
                if chunk:
                    nodes.append(
                        TextRun(
                            text=chunk,
                            bold=bold,
                            italic=italic,
                            strike=strike,
                            link_url=link_url,
                        )
                    )
            kind, idx_s = m.group(1), m.group(2)
            idx = int(idx_s)
            if kind == _INLINE_MATH_PREFIX:
                nodes.append(InlineMath(latex=self.inline_store[idx]))
            else:
                nodes.append(InlineMath(latex=self.display_store[idx]))
            pos = m.end()
        if pos < len(text):
            tail = text[pos:]
            if tail:
                nodes.append(
                    TextRun(
                        text=tail,
                        bold=bold,
                        italic=italic,
                        strike=strike,
                        link_url=link_url,
                    )
                )

    def build_blocks(self, tokens: list[Token], start: int = 0, end: int | None = None) -> list[BlockNode]:
        if end is None:
            end = len(tokens)
        blocks: list[BlockNode] = []
        pending_style: str | None = None
        pending_caption: str | None = None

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

        i = start
        while i < end:
            tok = tokens[i]
            t = tok.type

            if t == "html_block":
                content = tok.content.strip()
                sm = _STYLE_COMMENT_RE.match(content)
                if sm:
                    pending_style = sm.group(1).strip()
                    i += 1
                    continue
                cm = _CAPTION_COMMENT_RE.match(content)
                if cm:
                    pending_caption = cm.group(1).strip()
                    i += 1
                    continue
                i += 1
                continue

            if t == "heading_open":
                level = int(tok.tag[1]) if len(tok.tag) > 1 and tok.tag[1].isdigit() else 1
                inlines = self.parse_inlines(tokens[i + 1]) if i + 1 < end else []
                blocks.append(apply_pending(HeadingBlock(level=level, inlines=inlines)))
                i += 3
                continue

            if t == "paragraph_open":
                inline_tok = tokens[i + 1] if i + 1 < end else None
                if inline_tok is not None:
                    raw = inline_tok.content.strip()
                    # Check inline comment directives if markdown-it wrapped them in a paragraph
                    sm = _STYLE_COMMENT_RE.match(raw)
                    if sm:
                        pending_style = sm.group(1).strip()
                        i += 3
                        continue
                    cm = _CAPTION_COMMENT_RE.match(raw)
                    if cm:
                        pending_caption = cm.group(1).strip()
                        i += 3
                        continue

                    dm = re.fullmatch(rf"{_DISPLAY_MATH_PREFIX}(\d+)END", raw)
                    if dm:
                        blocks.append(apply_pending(DisplayMathBlock(latex=self.display_store[int(dm.group(1))])))
                        i += 3
                        continue

                    if _DISPLAY_MATH_PREFIX in raw:
                        split_blks = self._split_paragraph_with_display_math(inline_tok)
                        for idx_s, sb in enumerate(split_blks):
                            blocks.append(apply_pending(sb) if idx_s == 0 else sb)
                        i += 3
                        continue

                    inlines = self.parse_inlines(inline_tok)
                    meaningful = [
                        n for n in inlines
                        if not (isinstance(n, TextRun) and not n.text.strip())
                    ]
                    if len(meaningful) == 1 and isinstance(meaningful[0], InlineImage):
                        img = meaningful[0]
                        blocks.append(
                            apply_pending(
                                ImageBlock(
                                    src=img.src,
                                    alt=img.alt,
                                    caption=img.alt,
                                    resolved_path=img.resolved_path,
                                )
                            )
                        )
                    elif inlines:
                        blocks.append(apply_pending(ParagraphBlock(inlines=inlines)))
                i += 3
                continue

            if t in ("fence", "code_block"):
                lang = (tok.info or "").strip().split()[0] if tok.info else ""
                code_text = tok.content.rstrip("\n")
                blocks.append(apply_pending(CodeBlock(code=code_text, language=lang)))
                i += 1
                continue

            if t == "hr":
                blocks.append(apply_pending(HorizontalRuleBlock()))
                i += 1
                continue

            if t == "blockquote_open":
                close_idx = self._find_matching_close(tokens, i, "blockquote_open", "blockquote_close")
                inner = self.build_blocks(tokens, i + 1, close_idx)
                callout_type = None
                if inner and isinstance(inner[0], ParagraphBlock) and inner[0].inlines:
                    first_node = inner[0].inlines[0]
                    if isinstance(first_node, TextRun):
                        cm = _CALLOUT_RE.match(first_node.text)
                        if cm:
                            callout_type = cm.group(1).upper()
                            rem = first_node.text[cm.end():]
                            if rem:
                                first_node.text = rem
                            else:
                                inner[0].inlines.pop(0)
                                if inner[0].inlines and isinstance(inner[0].inlines[0], LineBreak):
                                    inner[0].inlines.pop(0)
                blocks.append(apply_pending(BlockQuoteBlock(blocks=inner, callout_type=callout_type)))
                i = close_idx + 1
                continue

            if t in ("bullet_list_open", "ordered_list_open"):
                ordered = t == "ordered_list_open"
                close_type = "ordered_list_close" if ordered else "bullet_list_close"
                close_idx = self._find_matching_close(tokens, i, t, close_type)
                start_num = int(tok.attrGet("start") or 1)
                items = self._parse_list_items(tokens, i + 1, close_idx)
                blocks.append(apply_pending(ListBlock(ordered=ordered, start=start_num, items=items)))
                i = close_idx + 1
                continue

            if t == "table_open":
                close_idx = self._find_matching_close(tokens, i, "table_open", "table_close")
                blocks.append(apply_pending(self._parse_table(tokens, i + 1, close_idx)))
                i = close_idx + 1
                continue

            i += 1
        return blocks

    def _split_paragraph_with_display_math(self, inline_tok: Token) -> list[BlockNode]:
        result: list[BlockNode] = []
        current_inlines: list[InlineNode] = []

        def flush_para() -> None:
            nonlocal current_inlines
            while current_inlines and isinstance(current_inlines[0], LineBreak):
                current_inlines.pop(0)
            while current_inlines and isinstance(current_inlines[-1], LineBreak):
                current_inlines.pop()
            if current_inlines:
                if any(
                    not (isinstance(n, TextRun) and not n.text.strip())
                    for n in current_inlines
                ):
                    result.append(ParagraphBlock(inlines=current_inlines))
            current_inlines = []

        bold = italic = strike = False
        link_url: str | None = None
        for tok in inline_tok.children or []:
            t = tok.type
            if t == "strong_open":
                bold = True
            elif t == "strong_close":
                bold = False
            elif t == "em_open":
                italic = True
            elif t == "em_close":
                italic = False
            elif t == "s_open":
                strike = True
            elif t == "s_close":
                strike = False
            elif t == "link_open":
                link_url = tok.attrGet("href")
            elif t == "link_close":
                link_url = None
            elif t == "code_inline":
                current_inlines.append(
                    TextRun(tok.content, bold=bold, italic=italic, strike=strike, code=True, link_url=link_url)
                )
            elif t == "softbreak":
                current_inlines.append(LineBreak(hard=False))
            elif t == "hardbreak":
                current_inlines.append(LineBreak(hard=True))
            elif t == "image":
                src = tok.attrGet("src") or ""
                current_inlines.append(InlineImage(src=src, alt=tok.content or "", resolved_path=self.resolve_image(src)))
            elif t == "text":
                text = tok.content
                pos = 0
                for m in _PLACEHOLDER_RE.finditer(text):
                    if m.start() > pos:
                        chunk = text[pos : m.start()]
                        if chunk:
                            current_inlines.append(
                                TextRun(chunk, bold=bold, italic=italic, strike=strike, link_url=link_url)
                            )
                    kind, idx = m.group(1), int(m.group(2))
                    if kind == _DISPLAY_MATH_PREFIX:
                        flush_para()
                        result.append(DisplayMathBlock(latex=self.display_store[idx]))
                    else:
                        current_inlines.append(InlineMath(latex=self.inline_store[idx]))
                    pos = m.end()
                if pos < len(text):
                    tail = text[pos:]
                    if tail:
                        current_inlines.append(
                            TextRun(tail, bold=bold, italic=italic, strike=strike, link_url=link_url)
                        )

        flush_para()
        return result

    def _parse_list_items(self, tokens: list[Token], start: int, end: int) -> list[ListItem]:
        items: list[ListItem] = []
        i = start
        while i < end:
            if tokens[i].type == "list_item_open":
                close_idx = self._find_matching_close(tokens, i, "list_item_open", "list_item_close")
                inner_blocks = self.build_blocks(tokens, i + 1, close_idx)
                inlines: list[InlineNode] = []
                children: list[BlockNode] = []
                if inner_blocks and isinstance(inner_blocks[0], ParagraphBlock):
                    inlines = inner_blocks[0].inlines
                    children = inner_blocks[1:]
                else:
                    children = inner_blocks
                items.append(ListItem(inlines=inlines, children=children))
                i = close_idx + 1
            else:
                i += 1
        return items

    def _parse_table(self, tokens: list[Token], start: int, end: int) -> TableBlock:
        headers: list[TableCell] = []
        rows: list[list[TableCell]] = []
        alignments: list[Literal["left", "center", "right"]] = []
        in_head = False
        current_row: list[TableCell] = []

        i = start
        while i < end:
            tok = tokens[i]
            t = tok.type
            if t == "thead_open":
                in_head = True
            elif t == "thead_close":
                in_head = False
            elif t == "tr_open":
                current_row = []
            elif t == "tr_close":
                if in_head:
                    headers = current_row
                else:
                    rows.append(current_row)
            elif t in ("th_open", "td_open"):
                style = tok.attrGet("style") or ""
                align: Literal["left", "center", "right"] = "left"
                if "center" in style:
                    align = "center"
                elif "right" in style:
                    align = "right"
                if in_head:
                    alignments.append(align)
                cell_inlines = self.parse_inlines(tokens[i + 1]) if i + 1 < end else []
                current_row.append(
                    TableCell(inlines=cell_inlines, align=align, is_header=in_head)
                )
                i += 3
                continue
            i += 1

        return TableBlock(headers=headers, rows=rows, alignments=alignments)

    @staticmethod
    def _find_matching_close(tokens: list[Token], open_idx: int, open_type: str, close_type: str) -> int:
        depth = 0
        for j in range(open_idx, len(tokens)):
            if tokens[j].type == open_type:
                depth += 1
            elif tokens[j].type == close_type:
                depth -= 1
                if depth == 0:
                    return j
        return len(tokens) - 1


def parse_markdown(
    md_text: str,
    *,
    source_path: Path | str | None = None,
    base_dir: Path | str | None = None,
) -> DocumentIR:
    """Parse Markdown text (with LaTeX equations, GFM tables, images, style/caption directives)."""
    src_path = Path(source_path).resolve() if source_path else None
    b_dir = Path(base_dir).resolve() if base_dir else (src_path.parent if src_path else Path.cwd())

    metadata, body = _extract_frontmatter(md_text)
    protected, display_store, inline_store = _protect_math(body)

    md = MarkdownIt("gfm-like", {"html": True, "linkify": False, "typographer": False})
    md.enable("table")
    md.enable("strikethrough")

    tokens = md.parse(protected)
    builder = _IRBuilder(display_store, inline_store, b_dir)
    blocks = _attach_adjacent_captions(builder.build_blocks(tokens))

    title = metadata.get("title", "")
    if not title:
        for b in blocks:
            if isinstance(b, HeadingBlock) and b.level == 1:
                doc_tmp = DocumentIR()
                title = doc_tmp.plain_text_of_inlines(b.inlines).strip()
                break
    if not title and src_path:
        title = src_path.stem

    return DocumentIR(
        title=title,
        source_path=src_path,
        base_dir=b_dir,
        metadata=metadata,
        blocks=blocks,
    )


def parse_markdown_file(path: Path | str) -> DocumentIR:
    p = Path(path).resolve()
    return parse_markdown(p.read_text(encoding="utf-8"), source_path=p, base_dir=p.parent)
