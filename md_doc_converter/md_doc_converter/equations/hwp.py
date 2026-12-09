"""LaTeX Math AST -> Hancom Equation Script (eqedit) + HWPUNIT size estimator.

Implements all Hancom Office Hangul (아래한글) eqedit syntax rules and edge cases:
- Braced `{A} over {B}` fractions and `root {n} of {x}` nth roots
- ALL-CAPS uppercase Greek (`GAMMA`, `DELTA`, `OMEGA`, etc.)
- Reserved-word quoting (`in`, `over`, `of`, `to`, `from`, `sub`, `sup`, ...)
- Multi-letter text/operators wrapped safely (`"..."` or `rm {...}`)
- Balanced `left ... right ...` with `left none` / `right none` and `lbrace`/`rbrace`/`ldline`/`rdline`
- Matrices (`left ( matrix{...} right )`), `cases{...}`, `eqalign{...}`
- Non-zero HWPUNIT (width, height, baseline) estimation so Hancom HWP Viewer never collapses equations
"""

from __future__ import annotations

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

# Hancom eqedit reserved words that must be quoted if used as plain identifiers/text
_HWP_RESERVED = {
    "in", "over", "of", "to", "from", "sub", "sup", "atop",
    "bar", "hat", "vec", "dot", "ddot", "tilde", "under", "acute", "grave", "check", "breve",
    "times", "cdot", "rm", "it", "bold", "matrix", "pmatrix", "bmatrix", "dmatrix",
    "cases", "pile", "lpile", "rpile", "eqalign", "left", "right", "none",
    "and", "or", "not", "int", "sum", "prod", "lim", "sqrt", "root",
    "inf", "infty", "partial", "nabla", "deg", "scale", "color", "font",
    "lbrace", "rbrace", "ldline", "rdline", "small", "big", "rel", "vert",
}

# LaTeX symbol -> Hancom eqedit keyword
_SYMBOL_TO_HWP: dict[str, str] = {
    # Lowercase Greek
    "alpha": "alpha", "beta": "beta", "gamma": "gamma", "delta": "delta",
    "epsilon": "epsilon", "varepsilon": "varepsilon",
    "zeta": "zeta", "eta": "eta",
    "theta": "theta", "vartheta": "vartheta",
    "iota": "iota", "kappa": "kappa", "lambda": "lambda",
    "mu": "mu", "nu": "nu", "xi": "xi", "omicron": "omicron",
    "pi": "pi", "varpi": "varpi",
    "rho": "rho", "varrho": "varrho",
    "sigma": "sigma", "varsigma": "varsigma",
    "tau": "tau", "upsilon": "upsilon",
    "phi": "phi", "varphi": "varphi",
    "chi": "chi", "psi": "psi", "omega": "omega",
    # Uppercase Greek (Hancom eqedit uses ALL CAPS!)
    "Gamma": "GAMMA", "Delta": "DELTA", "Theta": "THETA",
    "Lambda": "LAMBDA", "Xi": "XI", "Pi": "PI",
    "Sigma": "SIGMA", "Upsilon": "UPSILON", "Phi": "PHI",
    "Psi": "PSI", "Omega": "OMEGA",
    # Operators & binary symbols
    "pm": "+-", "mp": "-+",
    "times": "times", "cdot": "cdot", "div": "div", "ast": "*", "star": "*",
    "circ": "circ", "bullet": "bullet", "oplus": "oplus", "otimes": "otimes",
    # Relations
    "le": "<=", "leq": "<=", "leqslant": "<=",
    "ge": ">=", "geq": ">=", "geqslant": ">=",
    "ne": "!=", "neq": "!=",
    "approx": "approx", "equiv": "equiv", "cong": "cong",
    "sim": "sim", "simeq": "simeq", "propto": "propto",
    "ll": "<<", "gg": ">>",
    "in": "in", "notin": "notin", "ni": "owns",
    "subset": "subset", "subseteq": "subseteq",
    "supset": "supset", "supseteq": "supseteq",
    "cup": "cup", "cap": "cap",
    "perp": "bot", "parallel": "||",
    "mid": "|",
    # Arrows
    "to": "->", "rightarrow": "->", "longrightarrow": "->",
    "leftarrow": "<-", "longleftarrow": "<-",
    "leftrightarrow": "<->", "longleftrightarrow": "<->",
    "Rightarrow": "=>", "Longrightarrow": "=>",
    "Leftarrow": "<=", "Longleftarrow": "<=",
    "Leftrightarrow": "<=>", "Longleftrightarrow": "<=>",
    "mapsto": "->", "uparrow": "uarrow", "downarrow": "darrow",
    # Calculus & special letters
    "infty": "inf", "partial": "partial", "nabla": "nabla",
    "forall": "forall", "exists": "exists",
    "emptyset": "emptyset", "varnothing": "emptyset",
    "ell": "ell", "hbar": "hbar",
    "Re": "Re", "Im": "Im",
    "aleph": "aleph", "wp": "wp",
    "angle": "angle", "triangle": "triangle", "degree": "deg",
    # Dots & primes
    "cdots": "cdots", "ldots": "ldots", "dots": "ldots",
    "vdots": "vdots", "ddots": "ddots",
    "prime": "'",
    # Escaped delimiters & punctuation
    "{": "lbrace", "}": "rbrace",
    "lbrace": "lbrace", "rbrace": "rbrace",
    "|": "ldline", "Vert": "ldline", "lVert": "ldline", "rVert": "rdline",
    "vert": "|", "lvert": "|", "rvert": "|",
    "langle": "<", "rangle": ">",
    "%": '"%"', "_": '"_"', "&": '"&"', "#": '"#"', "$": '"$"',
}

_NARY_TO_HWP: dict[str, str] = {
    "sum": "sum",
    "prod": "prod",
    "coprod": "coprod",
    "int": "int",
    "iint": "dint",
    "iiint": "tint",
    "oint": "oint",
    "bigcup": "bigcup",
    "bigcap": "bigcap",
    "bigvee": "bigvee",
    "bigwedge": "bigwedge",
    "bigoplus": "bigoplus",
    "bigotimes": "bigotimes",
    "lim": "lim",
}

_ACCENT_TO_HWP: dict[str, str] = {
    "hat": "hat", "widehat": "hat",
    "bar": "bar", "overline": "bar",
    "underline": "under",
    "vec": "vec", "overrightarrow": "vec",
    "dot": "dot", "ddot": "ddot", "dddot": "ddot",
    "tilde": "tilde", "widetilde": "tilde",
    "acute": "acute", "grave": "grave",
    "breve": "breve", "check": "check",
}

_BB_MAP = {
    "R": "ℝ", "N": "ℕ", "Z": "ℤ", "Q": "ℚ", "C": "ℂ", "E": "𝔼", "P": "ℙ",
}


def _quote_hwp_text(text: str) -> str:
    safe = text.replace('"', "'")
    return f'"{safe}"'


def _delim_to_hwp(d: str, is_left: bool) -> str:
    if d == ".":
        return "none"
    if d == "{":
        return "lbrace"
    if d == "}":
        return "rbrace"
    if d == "||":
        return "ldline" if is_left else "rdline"
    if d == "<":
        return "langle" if is_left else "<"
    if d == ">":
        return "rangle" if not is_left else ">"
    if d in ("(", ")", "[", "]", "|"):
        return d
    return d


def _is_simple_token(node: MathNode) -> bool:
    return isinstance(node, (IdentNode, NumberNode))


def _emit(node: MathNode) -> str:
    if isinstance(node, SeqNode):
        parts = [_emit(it) for it in node.items]
        parts = [p for p in parts if p]
        return " ".join(parts)

    if isinstance(node, NumberNode):
        return node.value

    if isinstance(node, IdentNode):
        if node.name.lower() in _HWP_RESERVED and len(node.name) > 1:
            return _quote_hwp_text(node.name)
        return node.name

    if isinstance(node, OpNode):
        if node.op in ("#", "&", '"', "~", "`"):
            return _quote_hwp_text(node.op)
        return node.op

    if isinstance(node, SymbolNode):
        if node.cmd in _SYMBOL_TO_HWP:
            return _SYMBOL_TO_HWP[node.cmd]
        return _quote_hwp_text(node.cmd)

    if isinstance(node, FuncNode):
        builtin = {
            "sin", "cos", "tan", "cot", "sec", "csc",
            "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh", "coth",
            "ln", "log", "exp", "lim", "max", "min", "det", "dim", "ker", "gcd", "deg",
        }
        if node.name in builtin:
            return node.name
        return f"rm {{{_quote_hwp_text(node.name)}}}"

    if isinstance(node, TextNode):
        if not node.text:
            return ""
        return _quote_hwp_text(node.text)

    if isinstance(node, SpaceNode):
        if node.kind == "neg":
            return ""
        if node.kind in ("thin", "med", "thick"):
            return "`"
        if node.kind == "quad":
            return "~"
        if node.kind == "qquad":
            return "~~"
        return "`"

    if isinstance(node, FracNode):
        num_s = _emit(node.num) or "{}"
        den_s = _emit(node.den) or "{}"
        if node.binom:
            return f"left ( {{{num_s}}} atop {{{den_s}}} right )"
        return f"{{{num_s}}} over {{{den_s}}}"

    if isinstance(node, SqrtNode):
        body_s = _emit(node.body) or "{}"
        if node.degree is not None:
            deg_s = _emit(node.degree) or "2"
            return f"root {{{deg_s}}} of {{{body_s}}}"
        return f"sqrt {{{body_s}}}"

    if isinstance(node, NaryNode):
        head = _NARY_TO_HWP.get(node.cmd, node.cmd)
        out = head
        if node.sub is not None:
            out += f" _{{{_emit(node.sub)}}}"
        if node.sup is not None:
            out += f" ^{{{_emit(node.sup)}}}"
        return out

    if isinstance(node, ScriptNode):
        base_s = _emit(node.base)
        if not _is_simple_token(node.base) and not isinstance(node.base, (SymbolNode, FuncNode)):
            base_s = f"{{{base_s}}}"
        out = base_s
        if node.sub is not None:
            out += f" _{{{_emit(node.sub)}}}"
        if node.sup is not None:
            out += f" ^{{{_emit(node.sup)}}}"
        return out

    if isinstance(node, AccentNode):
        acc = _ACCENT_TO_HWP.get(node.cmd, "hat")
        body_s = _emit(node.body)
        return f"{acc} {{{body_s}}}"

    if isinstance(node, StyleNode):
        if node.style == "bb":
            raw = _emit(node.body).strip()
            mapped = "".join(_BB_MAP.get(ch, ch) for ch in raw)
            return _quote_hwp_text(mapped)
        body_s = _emit(node.body)
        if node.style == "bold":
            return f"bold {{{body_s}}}"
        if node.style in ("rm", "sf", "tt"):
            return f"rm {{{body_s}}}"
        if node.style == "it":
            return f"it {{{body_s}}}"
        return f"{{{body_s}}}"

    if isinstance(node, DelimNode):
        ld = _delim_to_hwp(node.left, is_left=True)
        rd = _delim_to_hwp(node.right, is_left=False)
        body_s = _emit(node.body)
        return f"left {ld} {body_s} right {rd}"

    if isinstance(node, MatrixNode):
        row_strs = []
        for row in node.rows:
            cell_strs = [_emit(c) for c in row]
            row_strs.append(" & ".join(cell_strs))
        inner = " # ".join(row_strs)
        env = node.env.rstrip("*")
        if env == "cases":
            return f"cases {{{inner}}}"
        if env in ("aligned", "align", "eqnarray"):
            return f"eqalign {{{inner}}}"
        if env == "pmatrix":
            return f"left ( matrix {{{inner}}} right )"
        if env == "bmatrix":
            return f"left [ matrix {{{inner}}} right ]"
        if env == "Bmatrix":
            return f"left lbrace matrix {{{inner}}} right rbrace"
        if env == "vmatrix":
            return f"left | matrix {{{inner}}} right |"
        if env == "Vmatrix":
            return f"left ldline matrix {{{inner}}} right rdline"
        return f"matrix {{{inner}}}"

    return ""


def latex_to_hwp_script(latex: str) -> str:
    """Convert a LaTeX math expression string to Hancom Office eqedit script."""
    ast = parse_latex(latex)
    script = _emit(ast).strip()
    return script if script else '""'


# ---------------------------------------------------------------------------
# HWPUNIT Bounding-Box Estimator (prevents 0x0 collapse in HWP Viewer)
# ---------------------------------------------------------------------------

def _measure_units(node: MathNode) -> tuple[float, float]:
    """Return approximate (width_em, height_em) in units of font em (baseUnit=1000)."""
    if isinstance(node, SeqNode):
        if not node.items:
            return (0.5, 1.1)
        w = 0.0
        h = 1.1
        for it in node.items:
            cw, ch = _measure_units(it)
            w += cw + 0.12
            h = max(h, ch)
        return (w, h)

    if isinstance(node, NumberNode):
        return (0.55 * len(node.value), 1.1)

    if isinstance(node, IdentNode):
        return (0.62 * len(node.name), 1.1)

    if isinstance(node, OpNode):
        return (0.75 if node.op in ("=", "+", "-", "<", ">") else 0.45, 1.1)

    if isinstance(node, SymbolNode):
        wide = {"approx", "equiv", "propto", "Leftrightarrow", "Longleftrightarrow", "cdots", "ldots"}
        return (1.05 if node.cmd in wide else 0.72, 1.15)

    if isinstance(node, FuncNode):
        return (0.58 * len(node.name) + 0.2, 1.1)

    if isinstance(node, TextNode):
        # Korean characters are slightly wider than Latin
        w = sum(0.95 if ord(c) > 127 else 0.52 for c in node.text)
        return (max(0.5, w), 1.15)

    if isinstance(node, SpaceNode):
        return ({"neg": 0.0, "thin": 0.25, "med": 0.4, "thick": 0.5, "quad": 1.0, "qquad": 2.0}.get(node.kind, 0.3), 1.0)

    if isinstance(node, FracNode):
        nw, nh = _measure_units(node.num)
        dw, dh = _measure_units(node.den)
        return (max(nw, dw) + 0.6, nh + dh + 0.45)

    if isinstance(node, SqrtNode):
        bw, bh = _measure_units(node.body)
        return (bw + 0.9, bh + 0.35)

    if isinstance(node, NaryNode):
        w = 1.35
        h = 1.85
        if node.sub is not None:
            sw, _ = _measure_units(node.sub)
            w = max(w, 0.7 * sw + 0.5)
            h += 0.45
        if node.sup is not None:
            pw, _ = _measure_units(node.sup)
            w = max(w, 0.7 * pw + 0.5)
            h += 0.45
        return (w, h)

    if isinstance(node, ScriptNode):
        bw, bh = _measure_units(node.base)
        extra_w = 0.0
        extra_h = 0.0
        if node.sub is not None:
            sw, _ = _measure_units(node.sub)
            extra_w = max(extra_w, 0.65 * sw)
            extra_h += 0.25
        if node.sup is not None:
            pw, _ = _measure_units(node.sup)
            extra_w = max(extra_w, 0.65 * pw)
            extra_h += 0.3
        return (bw + extra_w + 0.1, bh + extra_h)

    if isinstance(node, AccentNode):
        bw, bh = _measure_units(node.body)
        return (bw + 0.15, bh + 0.25)

    if isinstance(node, StyleNode):
        return _measure_units(node.body)

    if isinstance(node, DelimNode):
        bw, bh = _measure_units(node.body)
        return (bw + 0.95, bh + 0.15)

    if isinstance(node, MatrixNode):
        if not node.rows:
            return (2.0, 2.0)
        num_cols = max(len(r) for r in node.rows)
        col_widths = [0.0] * num_cols
        total_h = 0.0
        for r in node.rows:
            rh = 1.15
            for ci, cell in enumerate(r):
                cw, ch = _measure_units(cell)
                col_widths[ci] = max(col_widths[ci], cw)
                rh = max(rh, ch)
            total_h += rh + 0.3
        total_w = sum(col_widths) + 0.8 * max(0, num_cols - 1) + 1.2
        return (total_w, total_h)

    return (1.0, 1.1)


def estimate_hwp_equation_box(
    latex: str,
    *,
    base_unit: int = 1000,
    max_width: int = 42000,
) -> tuple[int, int, int]:
    """Estimate (width_hwpunit, height_hwpunit, baseline_pct) for <hp:equation>."""
    ast = parse_latex(latex)
    w_em, h_em = _measure_units(ast)
    # Slight generous padding because Hancom left-aligns inside the box
    width = int(max(900, min(max_width, (w_em * 1.08 + 0.45) * base_unit)))
    height = int(max(1125, (h_em * 1.05) * base_unit))
    # Baseline percentage (85 for single-line, ~55-68 for tall fractions/matrices)
    if h_em <= 1.45:
        baseline = 85
    elif h_em <= 2.3:
        baseline = 65
    else:
        baseline = 55
    return width, height, baseline
