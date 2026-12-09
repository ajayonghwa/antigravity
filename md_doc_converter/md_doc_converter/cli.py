"""CLI entrypoint for md_doc_converter (Markdown -> HWPX / DOCX / PPTX)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

from .ir import (
    BlockNode,
    BlockQuoteBlock,
    DisplayMathBlock,
    DocumentIR,
    HeadingBlock,
    InlineMath,
    ListBlock,
    ParagraphBlock,
    TableBlock,
)
from .html_parser import parse_html_file
from .md_parser import parse_markdown_file
from .style_profile import StyleProfile

_HTML_EXTS = {".html", ".htm"}
_MD_EXTS = {".md", ".markdown"}


def _ensure_venv_paths() -> None:
    """If python-docx is only installed in sibling .unified_venv, append it AFTER stdlib."""
    try:
        import docx  # noqa: F401
        return
    except ImportError:
        pass
    workspace_venv = Path(__file__).resolve().parents[2] / ".unified_venv"
    for sp in workspace_venv.glob("lib/python*/site-packages"):
        if sp.is_dir() and str(sp) not in sys.path:
            sys.path.append(str(sp))


def _count_equations(blocks: list[BlockNode]) -> tuple[int, int]:
    """Return (display_count, inline_count) across all blocks recursively."""
    disp = 0
    inl = 0

    def walk_inlines(nodes) -> None:
        nonlocal inl
        for n in nodes:
            if isinstance(n, InlineMath):
                inl += 1

    def walk_blocks(blks: list[BlockNode]) -> None:
        nonlocal disp
        for b in blks:
            if isinstance(b, DisplayMathBlock):
                disp += 1
            elif isinstance(b, (HeadingBlock, ParagraphBlock)):
                walk_inlines(b.inlines)
            elif isinstance(b, TableBlock):
                for c in b.headers:
                    walk_inlines(c.inlines)
                for r in b.rows:
                    for c in r:
                        walk_inlines(c.inlines)
            elif isinstance(b, ListBlock):
                for item in b.items:
                    walk_inlines(item.inlines)
                    walk_blocks(item.children)
            elif isinstance(b, BlockQuoteBlock):
                walk_blocks(b.blocks)

    walk_blocks(blocks)
    return disp, inl


def convert_file(
    input_md: Path,
    output_dir: Path,
    formats: list[str],
    *,
    hwpx_eq_mode: str = "native",
    pptx_eq_mode: str = "omml",
    slide_split_level: int = 2,
    style_profile: StyleProfile | None = None,
    template_path: Path | None = None,
    validate_hwpx: bool = True,
) -> dict[str, Path]:
    """Convert a single Markdown or HTML file to requested formats (hwpx, docx, pptx)."""
    _ensure_venv_paths()
    output_dir.mkdir(parents=True, exist_ok=True)
    if input_md.suffix.lower() in _HTML_EXTS:
        doc_ir: DocumentIR = parse_html_file(input_md)
    else:
        doc_ir = parse_markdown_file(input_md)
    disp_cnt, inl_cnt = _count_equations(doc_ir.blocks)

    stem = input_md.stem
    outputs: dict[str, Path] = {}

    if "hwpx" in formats:
        from .exporters.hwpx_exporter import export_hwpx
        out_hwpx = output_dir / f"{stem}.hwpx"
        export_hwpx(
            doc_ir,
            out_hwpx,
            eq_mode=hwpx_eq_mode,  # type: ignore[arg-type]
            style_profile=style_profile,
            template_path=template_path,
        )
        if validate_hwpx:
            from hwpx.tools.package_validator import validate_package
            rep = validate_package(str(out_hwpx))
            errors = [i for i in rep.issues if getattr(i, "level", "") == "ERROR"]
            if errors:
                raise RuntimeError(f"HWPX validation errors in {out_hwpx}: {errors}")
        outputs["hwpx"] = out_hwpx

    if "docx" in formats:
        from .exporters.docx_exporter import export_docx
        out_docx = output_dir / f"{stem}.docx"
        export_docx(doc_ir, out_docx)
        outputs["docx"] = out_docx

    if "pptx" in formats:
        from .exporters.pptx_exporter import export_pptx
        out_pptx = output_dir / f"{stem}.pptx"
        export_pptx(
            doc_ir,
            out_pptx,
            eq_mode=pptx_eq_mode,  # type: ignore[arg-type]
            slide_split_level=slide_split_level,
        )
        outputs["pptx"] = out_pptx

    print(
        f"[OK] {input_md.name} (display_eq={disp_cnt}, inline_eq={inl_cnt}) -> "
        + ", ".join(f"{k.upper()}:{v.name} ({v.stat().st_size:,} B)" for k, v in outputs.items())
    )
    return outputs


def _parse_formats(raw: str) -> list[str]:
    raw_l = raw.strip().lower()
    if raw_l == "all":
        return ["hwpx", "docx", "pptx"]
    fmts = [f.strip() for f in raw_l.split(",") if f.strip()]
    valid = {"hwpx", "docx", "pptx"}
    bad = [f for f in fmts if f not in valid]
    if bad:
        raise argparse.ArgumentTypeError(f"Unsupported format(s): {bad}. Choose from hwpx, docx, pptx, all.")
    return fmts


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="md2doc",
        description="Convert Markdown (.md) with LaTeX equations, tables, and images into native HWPX, DOCX, and PPTX.",
    )
    p.add_argument(
        "inputs",
        nargs="*",
        help="Input .md/.html file(s) or directory containing .md/.html files.",
    )
    p.add_argument(
        "--to",
        default="all",
        help="Output format(s): all, or comma-separated subset of hwpx,docx,pptx (default: all).",
    )
    p.add_argument(
        "-o",
        "--output-dir",
        default=None,
        help="Output directory (default: <input_parent>/converted_docs).",
    )
    p.add_argument(
        "-r",
        "--recursive",
        action="store_true",
        help="When an input is a directory, search recursively for .md files.",
    )
    p.add_argument(
        "--style",
        default=None,
        help="Path to a customizable JSON style profile (6 core styles + custom_styles).",
    )
    p.add_argument(
        "--preset",
        choices=["tech_report", "official_kr"],
        default="tech_report",
        help="Built-in style preset when --style is omitted or with --init-style (default: tech_report).",
    )
    p.add_argument(
        "--init-style",
        default=None,
        help="Generate an editable JSON style profile template at the given path and exit.",
    )
    p.add_argument(
        "--template",
        default=None,
        help="Reference .hwpx template file (inherits margins, header/footer, page numbers, and styles).",
    )
    p.add_argument(
        "--extract-style",
        default=None,
        help="Extract a StyleProfile JSON from a reference .hwpx file (use -o for output JSON path) and exit.",
    )
    p.add_argument(
        "--hwpx-eq-mode",
        choices=["native", "image"],
        default="native",
        help="HWPX equation mode: native (<hp:equation> editable Hangul script) or image (300-DPI PNG).",
    )
    p.add_argument(
        "--pptx-eq-mode",
        choices=["omml", "image", "unicode"],
        default="omml",
        help="PPTX equation mode: omml (editable native PowerPoint equation), image (300-DPI PNG), or unicode.",
    )
    p.add_argument(
        "--slide-split-level",
        type=int,
        choices=[1, 2, 3],
        default=2,
        help="Heading level that starts a new PowerPoint slide (default: 2 -> ##).",
    )
    p.add_argument(
        "--no-validate-hwpx",
        action="store_true",
        help="Skip HWPX package validation after export.",
    )
    return p


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.init_style:
        prof = StyleProfile.preset(args.preset)
        out_path = prof.to_json(args.init_style)
        print(f"[OK] Generated editable style profile ({args.preset}) -> {out_path}")
        return 0

    if args.extract_style:
        ref_hwpx = Path(args.extract_style).expanduser().resolve()
        if not ref_hwpx.is_file():
            print(f"[ERROR] Reference .hwpx not found: {ref_hwpx}", file=sys.stderr)
            return 1
        prof = StyleProfile.from_hwpx(ref_hwpx)
        out_json = (
            Path(args.output_dir).expanduser().resolve()
            if args.output_dir
            else ref_hwpx.with_name(f"{ref_hwpx.stem}_style.json")
        )
        if out_json.is_dir():
            out_json = out_json / f"{ref_hwpx.stem}_style.json"
        saved = prof.to_json(out_json)
        print(f"[OK] Extracted style profile from {ref_hwpx.name} -> {saved}")
        return 0

    if not args.inputs:
        parser.error("Input .md file(s) required (or use --init-style / --extract-style).")

    formats = _parse_formats(args.to)
    tpl_path = Path(args.template).expanduser().resolve() if args.template else None
    if tpl_path is not None and not tpl_path.is_file():
        print(f"[ERROR] Template .hwpx not found: {tpl_path}", file=sys.stderr)
        return 1

    if args.style:
        profile: StyleProfile | None = StyleProfile.from_json(args.style)
    elif tpl_path is not None:
        # Let hwpx_exporter inherit styles directly from the reference template
        profile = None
    else:
        profile = StyleProfile.preset(args.preset)

    md_files: list[Path] = []
    for inp in args.inputs:
        p = Path(inp).expanduser().resolve()
        if p.is_file():
            md_files.append(p)
        elif p.is_dir():
            glob_iter = p.rglob("*") if args.recursive else p.iterdir()
            md_files.extend(
                sorted(
                    f for f in glob_iter
                    if f.is_file() and f.suffix.lower() in (_MD_EXTS | _HTML_EXTS)
                )
            )
        else:
            print(f"[WARN] Path not found: {inp}", file=sys.stderr)

    if not md_files:
        print("[ERROR] No Markdown (.md) or HTML (.html/.htm) files found.", file=sys.stderr)
        return 1

    for md_path in md_files:
        out_dir = (
            Path(args.output_dir).expanduser().resolve()
            if args.output_dir
            else md_path.parent / "converted_docs"
        )
        convert_file(
            md_path,
            out_dir,
            formats,
            hwpx_eq_mode=args.hwpx_eq_mode,
            pptx_eq_mode=args.pptx_eq_mode,
            slide_split_level=args.slide_split_level,
            style_profile=profile,
            template_path=tpl_path,
            validate_hwpx=not args.no_validate_hwpx,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
