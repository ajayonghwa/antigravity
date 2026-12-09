"""Fallback equation renderers: readable Unicode text & high-DPI transparent PNG."""

from __future__ import annotations

import io
import os
import re
import tempfile

from .latex_ast import (
    AccentNode,
    DelimNode,
    FracNode,
    FuncNode,
    IdentNode,
    MathNode,
    MatrixNode,
    NaryNode,
    NumberNode,
    OpNode,
    ScriptNode,
    SeqNode,
    SpaceNode,
    SqrtNode,
    StyleNode,
    SymbolNode,
    TextNode,
    parse_latex,
)
from .omml import ACCENT_TO_COMBINING, NARY_TO_UNICODE, SYMBOL_TO_UNICODE

if "MPLCONFIGDIR" not in os.environ:
    os.environ["MPLCONFIGDIR"] = os.path.join(tempfile.gettempdir(), "md_doc_converter_mpl")

_SUP_MAP = str.maketrans("0123456789+-=()in", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁱⁿ")
_SUB_MAP = str.maketrans("0123456789+-=()aeoxhklmnpst", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₒₓₕₖₗₘₙₚₛₜ")


def _try_script(text: str, table: dict[int, int]) -> str | None:
    if not text:
        return ""
    if all(ord(c) in table for c in text):
        return text.translate(table)
    return None


def _emit_unicode(node: MathNode) -> str:
    if isinstance(node, SeqNode):
        return "".join(_emit_unicode(it) for it in node.items)
    if isinstance(node, NumberNode):
        return node.value
    if isinstance(node, IdentNode):
        return node.name
    if isinstance(node, OpNode):
        if node.op in ("=", "+", "<", ">"):
            return f" {node.op} "
        if node.op == "-":
            return " − "
        if node.op == ",":
            return ", "
        return node.op
    if isinstance(node, SymbolNode):
        g = SYMBOL_TO_UNICODE.get(node.cmd, node.cmd)
        if node.cmd in ("le", "leq", "ge", "geq", "ne", "neq", "approx", "equiv", "propto", "to", "rightarrow", "Rightarrow", "ll", "gg", "in"):
            return f" {g} "
        return g
    if isinstance(node, FuncNode):
        return node.name
    if isinstance(node, TextNode):
        return node.text
    if isinstance(node, SpaceNode):
        return "" if node.kind == "neg" else ("  " if node.kind in ("quad", "qquad") else " ")
    if isinstance(node, FracNode):
        n = _emit_unicode(node.num).strip()
        d = _emit_unicode(node.den).strip()
        if node.binom:
            return f"C({n}, {d})"
        ns = f"({n})" if (" " in n and not (n.startswith("(") and n.endswith(")"))) else n
        ds = f"({d})" if (" " in d and not (d.startswith("(") and d.endswith(")"))) else d
        return f"{ns}/{ds}"
    if isinstance(node, SqrtNode):
        b = _emit_unicode(node.body).strip()
        if node.degree is not None:
            deg = _emit_unicode(node.degree).strip()
            return f"({b})^(1/{deg})"
        return f"√({b})"
    if isinstance(node, NaryNode):
        head = "lim" if node.cmd == "lim" else NARY_TO_UNICODE.get(node.cmd, node.cmd)
        out = head
        if node.sub is not None:
            out += f"_{{{_emit_unicode(node.sub).strip()}}}"
        if node.sup is not None:
            out += f"^{{{_emit_unicode(node.sup).strip()}}}"
        return out + " "
    if isinstance(node, ScriptNode):
        out = _emit_unicode(node.base)
        if node.sub is not None:
            s = _emit_unicode(node.sub).strip()
            sub_u = _try_script(s, _SUB_MAP)
            out += sub_u if sub_u is not None else f"_{s}"
        if node.sup is not None:
            p = _emit_unicode(node.sup).strip()
            sup_u = _try_script(p, _SUP_MAP)
            out += sup_u if sup_u is not None else f"^{p}"
        return out
    if isinstance(node, AccentNode):
        b = _emit_unicode(node.body).strip()
        comb = ACCENT_TO_COMBINING.get(node.cmd, "")
        if comb and len(b) == 1:
            return b + comb
        return b
    if isinstance(node, StyleNode):
        return _emit_unicode(node.body)
    if isinstance(node, DelimNode):
        ld = "" if node.left == "." else ("‖" if node.left == "||" else node.left)
        rd = "" if node.right == "." else ("‖" if node.right == "||" else node.right)
        return f"{ld}{_emit_unicode(node.body).strip()}{rd}"
    if isinstance(node, MatrixNode):
        rows = [", ".join(_emit_unicode(c).strip() for c in r) for r in node.rows]
        return "[" + "; ".join(rows) + "]"
    return ""


def latex_to_unicode(latex: str) -> str:
    """Convert LaTeX math expression into readable Unicode plain text."""
    return " ".join(_emit_unicode(parse_latex(latex)).split())


def _sanitize_for_mathtext(latex: str) -> str:
    s = latex.strip()
    s = re.sub(r"\\text\{([^}]*)\}", r"\\mathrm{\1}", s)
    s = re.sub(r"\\operatorname\*?\{([^}]*)\}", r"\\mathrm{\1}", s)
    s = s.replace(r"\qquad", r"\quad\quad")
    s = s.replace(r"\!", "")
    s = s.replace(r"\;", r"\ ")
    s = s.replace(r"\:", r"\ ")
    s = s.replace(r"\,", r"\ ")
    s = s.replace(r"\|", r"\Vert ")
    return s


def render_latex_to_png(
    latex: str,
    *,
    fontsize: int = 16,
    dpi: int = 300,
    color: str = "#111827",
) -> tuple[bytes, int, int] | None:
    """Render LaTeX math into transparent PNG bytes + (width_px, height_px)."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from PIL import Image
    except Exception:
        return None

    sanitized = _sanitize_for_mathtext(latex)
    try:
        fig = plt.figure(figsize=(0.01, 0.01), dpi=dpi)
        fig.patch.set_alpha(0.0)
        fig.text(0.0, 0.0, f"${sanitized}$", fontsize=fontsize, color=color, usetex=False)
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=dpi, transparent=True, bbox_inches="tight", pad_inches=0.06)
        plt.close(fig)
        png_bytes = buf.getvalue()
        with Image.open(io.BytesIO(png_bytes)) as im:
            w, h = im.size
        return png_bytes, w, h
    except Exception:
        try:
            plt.close("all")
        except Exception:
            pass
        return None
