"""md_doc_converter: Markdown (LaTeX math, tables, images) -> HWPX / DOCX / PPTX."""

from .ir import DocumentIR
from .md_parser import parse_markdown, parse_markdown_file
from .html_parser import parse_html, parse_html_file
from .style_profile import StyleProfile
from .equations import (
    estimate_hwp_equation_box,
    latex_to_hwp_script,
    latex_to_omml_element,
    latex_to_omml_xml,
    latex_to_unicode,
)

__all__ = [
    "DocumentIR",
    "StyleProfile",
    "parse_markdown",
    "parse_markdown_file",
    "parse_html",
    "parse_html_file",
    "latex_to_hwp_script",
    "estimate_hwp_equation_box",
    "latex_to_omml_element",
    "latex_to_omml_xml",
    "latex_to_unicode",
]
