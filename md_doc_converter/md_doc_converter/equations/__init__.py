"""Unified LaTeX math engine: AST -> Hancom eqedit, OOXML OMML, Unicode, and PNG."""

from .latex_ast import parse_latex
from .hwp import estimate_hwp_equation_box, latex_to_hwp_script
from .omml import A14_NS, A_NS, M_NS, MC_NS, W_NS, latex_to_omml_element, latex_to_omml_xml
from .fallback import latex_to_unicode, render_latex_to_png

__all__ = [
    "parse_latex",
    "latex_to_hwp_script",
    "estimate_hwp_equation_box",
    "latex_to_omml_element",
    "latex_to_omml_xml",
    "latex_to_unicode",
    "render_latex_to_png",
    "A14_NS",
    "A_NS",
    "M_NS",
    "MC_NS",
    "W_NS",
]
