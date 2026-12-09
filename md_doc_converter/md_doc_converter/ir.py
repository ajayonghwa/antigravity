"""Shared Document Intermediate Representation (IR) for Markdown -> HWPX / DOCX / PPTX."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Union


# ---------------------------------------------------------------------------
# Inline elements
# ---------------------------------------------------------------------------

@dataclass
class TextRun:
    text: str
    bold: bool = False
    italic: bool = False
    strike: bool = False
    code: bool = False
    link_url: str | None = None


@dataclass
class InlineMath:
    latex: str


@dataclass
class LineBreak:
    hard: bool = False


@dataclass
class InlineImage:
    src: str
    alt: str = ""
    resolved_path: Path | None = None


InlineNode = Union[TextRun, InlineMath, LineBreak, InlineImage]


# ---------------------------------------------------------------------------
# Block elements
# ---------------------------------------------------------------------------

@dataclass
class HeadingBlock:
    level: int  # 1..6
    inlines: list[InlineNode] = field(default_factory=list)
    style_name: str | None = None


@dataclass
class ParagraphBlock:
    inlines: list[InlineNode] = field(default_factory=list)
    style_name: str | None = None


@dataclass
class DisplayMathBlock:
    latex: str
    label: str | None = None
    style_name: str | None = None


@dataclass
class CodeBlock:
    code: str
    language: str = ""
    style_name: str | None = None


@dataclass
class ImageBlock:
    src: str
    alt: str = ""
    caption: str = ""
    resolved_path: Path | None = None
    style_name: str | None = None


@dataclass
class TableCell:
    inlines: list[InlineNode] = field(default_factory=list)
    align: Literal["left", "center", "right"] = "left"
    is_header: bool = False


@dataclass
class TableBlock:
    headers: list[TableCell] = field(default_factory=list)
    rows: list[list[TableCell]] = field(default_factory=list)
    alignments: list[Literal["left", "center", "right"]] = field(default_factory=list)
    caption: str = ""
    style_name: str | None = None


@dataclass
class ListItem:
    inlines: list[InlineNode] = field(default_factory=list)
    children: list["BlockNode"] = field(default_factory=list)


@dataclass
class ListBlock:
    ordered: bool = False
    start: int = 1
    items: list[ListItem] = field(default_factory=list)
    style_name: str | None = None


@dataclass
class BlockQuoteBlock:
    blocks: list["BlockNode"] = field(default_factory=list)
    callout_type: str | None = None  # NOTE, TIP, IMPORTANT, WARNING, CAUTION
    style_name: str | None = None


@dataclass
class HorizontalRuleBlock:
    style_name: str | None = None


BlockNode = Union[
    HeadingBlock,
    ParagraphBlock,
    DisplayMathBlock,
    CodeBlock,
    ImageBlock,
    TableBlock,
    ListBlock,
    BlockQuoteBlock,
    HorizontalRuleBlock,
]


# ---------------------------------------------------------------------------
# Root Document
# ---------------------------------------------------------------------------

@dataclass
class DocumentIR:
    title: str = ""
    source_path: Path | None = None
    base_dir: Path | None = None
    metadata: dict[str, str] = field(default_factory=dict)
    blocks: list[BlockNode] = field(default_factory=list)

    def plain_text_of_inlines(self, inlines: list[InlineNode]) -> str:
        parts: list[str] = []
        for node in inlines:
            if isinstance(node, TextRun):
                parts.append(node.text)
            elif isinstance(node, InlineMath):
                parts.append(f"${node.latex}$")
            elif isinstance(node, LineBreak):
                parts.append("\n" if node.hard else " ")
            elif isinstance(node, InlineImage):
                parts.append(node.alt or "[image]")
        return "".join(parts)
