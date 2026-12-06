"""LaTeX Math AST -> clean readable Unicode text (for PPTX fallback, previews, titles)."""

from __future__ import annotations

from .equation_omml import ACCENT_TO_COMBINING, NARY_TO_UNICODE, SYMBOL_TO_UNICODE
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

_SUP_MAP = str.maketrans("0123456789+-=()in", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁱⁿ")
_SUB_MAP = str.maketrans("0123456789+-=()aeoxhklmnpst", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₒₓₕₖₗₘₙₚₛₜ")


def _try_script(text: str, table: dict[int, int]) -> str | None:
    if not text:
        return ""
    if all(ord(c) in table for c in text):
        return text.translate(table)
    return None


def _emit(node: MathNode) -> str:
    if isinstance(node, SeqNode):
        return "".join(_emit(it) for it in node.items)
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
        n = _emit(node.num).strip()
        d = _emit(node.den).strip()
        if node.binom:
            return f"C({n}, {d})"
        ns = f"({n})" if (" " in n and not (n.startswith("(") and n.endswith(")"))) else n
        ds = f"({d})" if (" " in d and not (d.startswith("(") and d.endswith(")"))) else d
        return f"{ns}/{ds}"
    if isinstance(node, SqrtNode):
        b = _emit(node.body).strip()
        if node.degree is not None:
            deg = _emit(node.degree).strip()
            return f"({b})^(1/{deg})"
        return f"√({b})"
    if isinstance(node, NaryNode):
        head = "lim" if node.cmd == "lim" else NARY_TO_UNICODE.get(node.cmd, node.cmd)
        out = head
        if node.sub is not None:
            out += f"_{{{_emit(node.sub).strip()}}}"
        if node.sup is not None:
            out += f"^{{{_emit(node.sup).strip()}}}"
        return out + " "
    if isinstance(node, ScriptNode):
        out = _emit(node.base)
        if node.sub is not None:
            s = _emit(node.sub).strip()
            sub_u = _try_script(s, _SUB_MAP)
            out += sub_u if sub_u is not None else f"_{s}"
        if node.sup is not None:
            p = _emit(node.sup).strip()
            sup_u = _try_script(p, _SUP_MAP)
            out += sup_u if sup_u is not None else f"^{p}"
        return out
    if isinstance(node, AccentNode):
        b = _emit(node.body).strip()
        comb = ACCENT_TO_COMBINING.get(node.cmd, "")
        if comb and len(b) == 1:
            return b + comb
        return b
    if isinstance(node, StyleNode):
        return _emit(node.body)
    if isinstance(node, DelimNode):
        ld = "" if node.left == "." else ("‖" if node.left == "||" else node.left)
        rd = "" if node.right == "." else ("‖" if node.right == "||" else node.right)
        return f"{ld}{_emit(node.body).strip()}{rd}"
    if isinstance(node, MatrixNode):
        rows = [", ".join(_emit(c).strip() for c in r) for r in node.rows]
        return "[" + "; ".join(rows) + "]"
    return ""


def latex_to_unicode(latex: str) -> str:
    """Convert LaTeX math expression into readable Unicode plain text."""
    return " ".join(_emit(parse_latex(latex)).split())
