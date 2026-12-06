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
from .md_parser import parse_markdown_file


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
    validate_hwpx: bool = True,
) -> dict[str, Path]:
    """Convert a single Markdown file to requested formats (hwpx, docx, pptx)."""
    _ensure_venv_paths()
    output_dir.mkdir(parents=True, exist_ok=True)
    doc_ir: DocumentIR = parse_markdown_file(input_md)
    disp_cnt, inl_cnt = _count_equations(doc_ir.blocks)

    stem = input_md.stem
    outputs: dict[str, Path] = {}

    if "hwpx" in formats:
        from .exporters.hwpx_exporter import export_hwpx
        out_hwpx = output_dir / f"{stem}.hwpx"
        export_hwpx(doc_ir, out_hwpx, eq_mode=hwpx_eq_mode)  # type: ignore[arg-type]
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
        nargs="+",
        help="Input .md file(s) or directory containing .md files.",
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
    formats = _parse_formats(args.to)

    md_files: list[Path] = []
    for inp in args.inputs:
        p = Path(inp).expanduser().resolve()
        if p.is_file():
            md_files.append(p)
        elif p.is_dir():
            pattern = "**/*.md" if args.recursive else "*.md"
            md_files.extend(sorted(p.glob(pattern)))
        else:
            print(f"[WARN] Path not found: {inp}", file=sys.stderr)

    if not md_files:
        print("[ERROR] No Markdown (.md) files found.", file=sys.stderr)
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
            validate_hwpx=not args.no_validate_hwpx,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
