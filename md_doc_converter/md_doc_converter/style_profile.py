"""Extensible StyleProfile, number-based heading classifier, caption formatter, and custom style matcher.

Shared architecture for:
- Stage 1: Editable JSON style profile (6 core styles + arbitrary ``custom_styles``)
- Stage 2: Template inheritance / extraction from a reference ``.hwpx`` document
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

AlignType = Literal["LEFT", "CENTER", "RIGHT", "JUSTIFY"]
CaptionPos = Literal["top", "bottom", "none"]
HeadingMode = Literal["number_first", "markdown_level"]

# Numbering prefix pattern for Korean/engineering headings:
#   "1. 개요" / "1) 개요" / "1 개요"       -> depth 1
#   "1.1 배경" / "1-1 배경" / "2.3. 결과"  -> depth 2
#   "1.1.1 상세" / "1-1-1 상세" / "1.2.3.4" -> depth 3 / 4
# Excludes 4-digit years like "2026-12-09" by capping each numeric segment to 1..2 digits.
_HEADING_NUMBER_RE = re.compile(
    r"^\s*(\d{1,2}(?:[.\-]\d{1,2})*)[.)]?(?:\s+|$)"
)
# Also recognize Korean chapter heading "제1장 ..." as depth 1
_CHAPTER_KR_RE = re.compile(r"^\s*제\s*\d{1,2}\s*[장절편부](?:\s+|$)")

# Duplicate caption prefix strippers (so auto_number never creates "표 1. 표 1. ...")
_STRIP_TABLE_PREFIX_RE = re.compile(
    r"^\s*(?:[<\[(]\s*)?(?:표|Table|TABLE)\s*(?:\d+(?:[.\-]\d+)*)?\s*(?:[>\]\)\.:\-]*)\s*"
)
_STRIP_FIGURE_PREFIX_RE = re.compile(
    r"^\s*(?:[<\[(]\s*)?(?:그림|Fig\.?|Figure|FIGURE)\s*(?:\d+(?:[.\-]\d+)*)?\s*(?:[>\]\)\.:\-]*)\s*"
)


def classify_heading_number_depth(text: str) -> int | None:
    """Detect numeric heading depth from leading numbering (``1.``->1, ``1.1``/``1-1``->2, ``1.1.1``->3)."""
    s = text.strip()
    if not s:
        return None
    if _CHAPTER_KR_RE.match(s):
        return 1
    m = _HEADING_NUMBER_RE.match(s)
    if not m:
        return None
    token = m.group(1)
    parts = [p for p in re.split(r"[.\-]", token) if p]
    if not parts:
        return None
    # Single bare integer without punctuation followed by unit/symbol (e.g., "10 g", "3D", "50 ms"):
    # Require either '.' / ')' after single number, OR multi-segment (1.1 / 1-1), OR non-unit word
    if len(parts) == 1:
        after_num = s[len(token):]
        has_delim = after_num.startswith((".", ")"))
        if not has_delim:
            rest = after_num.lstrip()
            # Reject common numeric measurements like "10 kg", "50 ms", "3 축"
            if re.match(r"^(?:mm|cm|m|km|kg|g|ms|s|Hz|kHz|MPa|GPa|N|kN|°|%|개|배)\b", rest, re.IGNORECASE):
                return None
    return len(parts)


# ---------------------------------------------------------------------------
# Style Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class PageStyle:
    width_mm: float = 210.0
    height_mm: float = 297.0
    margin_top_mm: float = 20.0
    margin_bottom_mm: float = 15.0
    margin_left_mm: float = 20.0
    margin_right_mm: float = 20.0
    margin_header_mm: float = 15.0
    margin_footer_mm: float = 15.0


@dataclass
class HeadingRules:
    mode: HeadingMode = "number_first"
    promote_plain_numbered_lines: bool = False


@dataclass
class ParagraphStyleSpec:
    name: str = "본문"
    eng_name: str = "Body"
    font: str = "맑은 고딕"
    size_pt: float = 10.0
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False
    color: str = "#000000"
    align: AlignType = "JUSTIFY"
    line_spacing: int = 160
    space_before_pt: float = 0.0
    space_after_pt: float = 4.0
    left_indent_pt: float = 0.0
    right_indent_pt: float = 0.0
    first_line_indent_pt: float = 0.0
    keep_with_next: bool = False
    shade_color: str = "none"


@dataclass
class CustomStyleSpec(ParagraphStyleSpec):
    """User-extensible style defined directly in style_profile.json."""

    match: dict[str, Any] = field(default_factory=dict)
    # Supported match keys:
    #   "number_depth": int (e.g. 4 -> matches 1.1.1.1)
    #   "heading_level": int (e.g. 4 -> matches ####)
    #   "prefix": str | list[str] (e.g. ["※", "주)"])
    #   "regex": str (e.g. "^(부록|Appendix)\\s+")


@dataclass
class TableStyleSpec:
    font: str = "맑은 고딕"
    size_pt: float = 9.5
    header_font: str = "맑은 고딕"
    header_size_pt: float = 9.5
    header_bold: bool = True
    header_bg: str = "none"
    header_color: str = "#000000"
    header_align: AlignType = "CENTER"
    body_color: str = "#000000"
    body_align: AlignType = "LEFT"
    stripe_bg: str = "none"
    border_color: str = "#000000"
    border_width_mm: float = 0.12
    caption_position: CaptionPos = "top"
    caption_format: str = "표 {n}. {text}"
    caption_auto_number: bool = True
    caption_when_missing: bool = False
    caption_style: ParagraphStyleSpec = field(
        default_factory=lambda: ParagraphStyleSpec(
            name="표 캡션",
            eng_name="Table Caption",
            font="맑은 고딕",
            size_pt=9.5,
            bold=True,
            color="#1E293B",
            align="CENTER",
            line_spacing=140,
            space_before_pt=8.0,
            space_after_pt=3.0,
            keep_with_next=True,
        )
    )


@dataclass
class FigureStyleSpec:
    align: AlignType = "CENTER"
    max_width_mm: float = 150.0
    max_height_mm: float = 200.0
    caption_position: CaptionPos = "bottom"
    caption_format: str = "그림 {n}. {text}"
    caption_auto_number: bool = True
    caption_when_missing: bool = False
    caption_style: ParagraphStyleSpec = field(
        default_factory=lambda: ParagraphStyleSpec(
            name="그림 캡션",
            eng_name="Figure Caption",
            font="맑은 고딕",
            size_pt=9.5,
            bold=False,
            italic=False,
            color="#334155",
            align="CENTER",
            line_spacing=140,
            space_before_pt=3.0,
            space_after_pt=8.0,
        )
    )


def _merge_dataclass(instance: Any, data: dict[str, Any]) -> Any:
    """Recursively merge a partial JSON dict into a dataclass instance."""
    if not isinstance(data, dict):
        return instance
    for k, v in data.items():
        if not hasattr(instance, k):
            continue
        cur = getattr(instance, k)
        if hasattr(cur, "__dataclass_fields__") and isinstance(v, dict):
            _merge_dataclass(cur, v)
        else:
            setattr(instance, k, v)
    return instance


@dataclass
class StyleProfile:
    """Complete style profile shared by Stage 1 (JSON) and Stage 2 (.hwpx template)."""

    profile_name: str = "tech_report"
    page: PageStyle = field(default_factory=PageStyle)
    heading_rules: HeadingRules = field(default_factory=HeadingRules)

    # 6 Core Styles (heading1, heading2, heading3, body, table, figure)
    heading1: ParagraphStyleSpec = field(
        default_factory=lambda: ParagraphStyleSpec(
            name="제목1",
            eng_name="Heading 1",
            font="맑은 고딕",
            size_pt=15.0,
            bold=True,
            color="#1B365D",
            align="LEFT",
            line_spacing=150,
            space_before_pt=14.0,
            space_after_pt=6.0,
            keep_with_next=True,
        )
    )
    heading2: ParagraphStyleSpec = field(
        default_factory=lambda: ParagraphStyleSpec(
            name="제목2",
            eng_name="Heading 2",
            font="맑은 고딕",
            size_pt=13.0,
            bold=True,
            color="#1F4E79",
            align="LEFT",
            line_spacing=150,
            space_before_pt=10.0,
            space_after_pt=4.0,
            keep_with_next=True,
        )
    )
    heading3: ParagraphStyleSpec = field(
        default_factory=lambda: ParagraphStyleSpec(
            name="제목3",
            eng_name="Heading 3",
            font="맑은 고딕",
            size_pt=11.5,
            bold=True,
            color="#2B547E",
            align="LEFT",
            line_spacing=150,
            space_before_pt=8.0,
            space_after_pt=3.0,
            keep_with_next=True,
        )
    )
    body: ParagraphStyleSpec = field(
        default_factory=lambda: ParagraphStyleSpec(
            name="본문",
            eng_name="Body",
            font="맑은 고딕",
            size_pt=10.0,
            bold=False,
            color="#000000",
            align="JUSTIFY",
            line_spacing=160,
            space_before_pt=0.0,
            space_after_pt=4.0,
        )
    )
    table: TableStyleSpec = field(default_factory=TableStyleSpec)
    figure: FigureStyleSpec = field(default_factory=FigureStyleSpec)

    # User-extensible styles: add any new style directly in JSON without editing Python code!
    custom_styles: dict[str, CustomStyleSpec] = field(default_factory=dict)

    # ------------------------------------------------------------------
    # Presets & JSON serialization
    # ------------------------------------------------------------------

    @classmethod
    def preset(cls, name: Literal["tech_report", "official_kr"] = "tech_report") -> "StyleProfile":
        if name == "official_kr":
            prof = cls(profile_name="official_kr")
            prof.page = PageStyle(
                margin_top_mm=20.0,
                margin_bottom_mm=15.0,
                margin_left_mm=20.0,
                margin_right_mm=20.0,
                margin_header_mm=15.0,
                margin_footer_mm=15.0,
            )
            prof.heading1 = ParagraphStyleSpec(
                name="제목1", eng_name="Heading 1", font="휴먼명조", size_pt=14.0,
                bold=True, color="#000000", align="LEFT", line_spacing=160,
                space_before_pt=12.0, space_after_pt=5.0, keep_with_next=True,
            )
            prof.heading2 = ParagraphStyleSpec(
                name="제목2", eng_name="Heading 2", font="휴먼명조", size_pt=12.0,
                bold=True, color="#000000", align="LEFT", line_spacing=160,
                space_before_pt=9.0, space_after_pt=4.0, keep_with_next=True,
            )
            prof.heading3 = ParagraphStyleSpec(
                name="제목3", eng_name="Heading 3", font="휴먼명조", size_pt=11.0,
                bold=True, color="#000000", align="LEFT", line_spacing=160,
                space_before_pt=6.0, space_after_pt=3.0, keep_with_next=True,
            )
            prof.body = ParagraphStyleSpec(
                name="본문", eng_name="Body", font="함초롬바탕", size_pt=10.5,
                bold=False, color="#000000", align="JUSTIFY", line_spacing=160,
                space_before_pt=0.0, space_after_pt=4.0,
            )
            prof.table.font = "함초롬돋움"
            prof.table.header_font = "함초롬돋움"
            prof.table.header_bg = "#E2E8F0"
            prof.table.header_color = "#000000"
            prof.table.stripe_bg = "#FFFFFF"
            prof.table.border_color = "#64748B"
            prof.table.caption_format = "<표 {n}> {text}"
            prof.table.caption_style.font = "함초롬돋움"
            prof.table.caption_style.color = "#000000"
            prof.figure.caption_format = "[그림 {n}] {text}"
            prof.figure.caption_style.font = "함초롬돋움"
            prof.figure.caption_style.color = "#000000"
            return prof

        # Default: tech_report (with one helpful custom_style example ready to edit)
        prof = cls(profile_name="tech_report")
        prof.custom_styles = {
            "remark": CustomStyleSpec(
                name="주석문",
                eng_name="Remark",
                font="맑은 고딕",
                size_pt=9.0,
                color="#475569",
                align="LEFT",
                line_spacing=145,
                space_before_pt=2.0,
                space_after_pt=3.0,
                left_indent_pt=8.0,
                match={"prefix": ["※", "주)"]},
            )
        }
        return prof

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile_name": self.profile_name,
            "page": asdict(self.page),
            "heading_rules": asdict(self.heading_rules),
            "styles": {
                "heading1": asdict(self.heading1),
                "heading2": asdict(self.heading2),
                "heading3": asdict(self.heading3),
                "body": asdict(self.body),
                "table": asdict(self.table),
                "figure": asdict(self.figure),
            },
            "custom_styles": {k: asdict(v) for k, v in self.custom_styles.items()},
        }

    def to_json(self, path: str | Path) -> Path:
        out = Path(path).resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "StyleProfile":
        preset_name = data.get("profile_name", "tech_report")
        base = cls.preset(preset_name if preset_name in ("tech_report", "official_kr") else "tech_report")
        if "profile_name" in data:
            base.profile_name = str(data["profile_name"])
        if "page" in data and isinstance(data["page"], dict):
            _merge_dataclass(base.page, data["page"])
        if "heading_rules" in data and isinstance(data["heading_rules"], dict):
            _merge_dataclass(base.heading_rules, data["heading_rules"])

        styles_raw = data.get("styles", data)
        if isinstance(styles_raw, dict):
            for key in ("heading1", "heading2", "heading3", "body", "table", "figure"):
                if key in styles_raw and isinstance(styles_raw[key], dict):
                    _merge_dataclass(getattr(base, key), styles_raw[key])

        if "custom_styles" in data and isinstance(data["custom_styles"], dict):
            parsed_custom: dict[str, CustomStyleSpec] = {}
            for key, spec_dict in data["custom_styles"].items():
                if not isinstance(spec_dict, dict):
                    continue
                cs = CustomStyleSpec(name=spec_dict.get("name", key), eng_name=spec_dict.get("eng_name", key))
                _merge_dataclass(cs, spec_dict)
                parsed_custom[key] = cs
            base.custom_styles = parsed_custom

        return base

    @classmethod
    def from_json(cls, path: str | Path) -> "StyleProfile":
        p = Path(path).resolve()
        raw = json.loads(p.read_text(encoding="utf-8"))
        return cls.from_dict(raw)

    @classmethod
    def from_hwpx(cls, path: str | Path) -> "StyleProfile":
        """Extract a StyleProfile (margins, fonts, 6 core styles, table colors) from a reference .hwpx."""
        from .template_extractor import extract_style_profile_from_hwpx

        return extract_style_profile_from_hwpx(path)

    # ------------------------------------------------------------------
    # Style lookup & resolution (headings, paragraphs, custom styles, captions)
    # ------------------------------------------------------------------

    def all_named_paragraph_styles(self) -> list[tuple[str, ParagraphStyleSpec]]:
        """Ordered list of (key, ParagraphStyleSpec) to register as HWP F6 styles."""
        out: list[tuple[str, ParagraphStyleSpec]] = [
            ("body", self.body),
            ("heading1", self.heading1),
            ("heading2", self.heading2),
            ("heading3", self.heading3),
            ("table_caption", self.table.caption_style),
            ("figure_caption", self.figure.caption_style),
        ]
        for key, cs in self.custom_styles.items():
            out.append((f"custom:{key}", cs))
        return out

    def find_style_by_name(self, name_or_key: str) -> tuple[str, ParagraphStyleSpec] | None:
        """Resolve an explicit ``<!-- style: ... -->`` tag by key, Korean name, or English name."""
        target = name_or_key.strip().lower()
        for key, spec in self.all_named_paragraph_styles():
            short_key = key.split(":", 1)[-1].lower()
            if target in (key.lower(), short_key, spec.name.lower(), spec.eng_name.lower()):
                return key, spec
        return None

    def _match_custom_style(
        self,
        text: str,
        *,
        is_heading: bool,
        heading_level: int | None = None,
        number_depth: int | None = None,
    ) -> tuple[str, CustomStyleSpec] | None:
        s = text.strip()
        for key, cs in self.custom_styles.items():
            m = cs.match
            if not isinstance(m, dict) or not m:
                continue
            if "number_depth" in m and number_depth is not None:
                if int(m["number_depth"]) == number_depth:
                    return f"custom:{key}", cs
            if "heading_level" in m and is_heading and heading_level is not None:
                if int(m["heading_level"]) == heading_level:
                    return f"custom:{key}", cs
            if "prefix" in m:
                prefixes = m["prefix"] if isinstance(m["prefix"], list) else [m["prefix"]]
                if any(isinstance(pf, str) and pf and s.startswith(pf) for pf in prefixes):
                    return f"custom:{key}", cs
            if "regex" in m and isinstance(m["regex"], str) and m["regex"]:
                try:
                    if re.search(m["regex"], s):
                        return f"custom:{key}", cs
                except re.error:
                    pass
        return None

    def resolve_heading(
        self,
        plain_text: str,
        md_level: int,
        explicit_style: str | None = None,
    ) -> tuple[str, ParagraphStyleSpec]:
        """Resolve (style_key, ParagraphStyleSpec) for a HeadingBlock."""
        if explicit_style:
            found = self.find_style_by_name(explicit_style)
            if found is not None:
                return found

        num_depth = classify_heading_number_depth(plain_text)

        custom = self._match_custom_style(
            plain_text,
            is_heading=True,
            heading_level=md_level,
            number_depth=num_depth,
        )
        if custom is not None:
            return custom

        if self.heading_rules.mode == "number_first" and num_depth is not None:
            lvl = num_depth
        else:
            lvl = md_level

        if lvl <= 1:
            return "heading1", self.heading1
        if lvl == 2:
            return "heading2", self.heading2
        return "heading3", self.heading3

    def resolve_paragraph(
        self,
        plain_text: str,
        explicit_style: str | None = None,
    ) -> tuple[str, ParagraphStyleSpec]:
        """Resolve (style_key, ParagraphStyleSpec) for a ParagraphBlock."""
        if explicit_style:
            found = self.find_style_by_name(explicit_style)
            if found is not None:
                return found

        num_depth = (
            classify_heading_number_depth(plain_text)
            if self.heading_rules.promote_plain_numbered_lines
            else None
        )

        custom = self._match_custom_style(
            plain_text,
            is_heading=False,
            heading_level=None,
            number_depth=num_depth,
        )
        if custom is not None:
            return custom

        if num_depth is not None:
            if num_depth <= 1:
                return "heading1", self.heading1
            if num_depth == 2:
                return "heading2", self.heading2
            return "heading3", self.heading3

        return "body", self.body

    def format_caption(
        self,
        kind: Literal["table", "figure"],
        raw_text: str,
        index: int,
    ) -> str | None:
        """Format table/figure caption according to profile position/auto_number rules."""
        spec = self.table if kind == "table" else self.figure
        if spec.caption_position == "none":
            return None

        cleaned = raw_text.strip()
        if not cleaned and not spec.caption_when_missing:
            return None

        if spec.caption_auto_number:
            strip_re = _STRIP_TABLE_PREFIX_RE if kind == "table" else _STRIP_FIGURE_PREFIX_RE
            stripped = strip_re.sub("", cleaned).strip() if cleaned else ""
            formatted = spec.caption_format.replace("{n}", str(index)).replace("{text}", stripped)
            return formatted.strip()

        return cleaned or spec.caption_format.replace("{n}", str(index)).replace("{text}", "").strip()
