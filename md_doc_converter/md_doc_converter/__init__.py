"""md_doc_converter: Markdown (LaTeX math, tables, images) -> HWPX / DOCX / PPTX."""

from .ir import DocumentIR
from .md_parser import parse_markdown, parse_markdown_file
from .equation_hwp import latex_to_hwp_script, estimate_hwp_equation_box
from .equation_omml import latex_to_omml_element, latex_to_omml_xml
from .equation_unicode import latex_to_unicode
from .style_profile import StyleProfile

__all__ = [
    "DocumentIR",
    "StyleProfile",
    "parse_markdown",
    "parse_markdown_file",
    "latex_to_hwp_script",
    "estimate_hwp_equation_box",
    "latex_to_omml_element",
    "latex_to_omml_xml",
    "latex_to_unicode",
]
