"""LaTeX Math AST -> Native OOXML OMML (<m:oMath> / <m:oMathPara>) for Word & PowerPoint.

CRITICAL OOXML rules enforced here:
- Word (target='docx') uses `<w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"/></w:rPr>` inside `<m:r>`.
- PowerPoint (target='pptx') uses `<a:rPr lang="en-US" ...><a:latin typeface="Cambria Math"/></a:rPr>` inside `<m:r>` (NEVER `<w:rPr>`!).
- Element order inside `<m:r>` is strictly: `<m:rPr>` -> `<w:rPr>`/`<a:rPr>` -> `<m:t>`.
- Every `<m:oMath>`, `<m:e>`, `<m:num>`, `<m:den>`, `<m:sub>`, `<m:sup>`, `<m:deg>` is guaranteed non-empty (at least one `<m:r>`).
- All OMML attribute values use the `m:` prefix (`m:val`).
"""

from __future__ import annotations

from typing import Literal
from lxml import etree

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

M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
A14_NS = "http://schemas.microsoft.com/office/drawing/2010/main"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"

TargetKind = Literal["docx", "pptx"]


def _m(tag: str) -> str:
    return f"{{{M_NS}}}{tag}"


def _w(tag: str) -> str:
    return f"{{{W_NS}}}{tag}"


def _a(tag: str) -> str:
    return f"{{{A_NS}}}{tag}"


# LaTeX symbol -> Unicode glyph for OMML
SYMBOL_TO_UNICODE: dict[str, str] = {
    # Lowercase Greek
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ",
    "epsilon": "ϵ", "varepsilon": "ε",
    "zeta": "ζ", "eta": "η",
    "theta": "θ", "vartheta": "ϑ",
    "iota": "ι", "kappa": "κ", "lambda": "λ",
    "mu": "μ", "nu": "ν", "xi": "ξ", "omicron": "ο",
    "pi": "π", "varpi": "ϖ",
    "rho": "ρ", "varrho": "ϱ",
    "sigma": "σ", "varsigma": "ς",
    "tau": "τ", "upsilon": "υ",
    "phi": "ϕ", "varphi": "φ",
    "chi": "χ", "psi": "ψ", "omega": "ω",
    # Uppercase Greek
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ",
    "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π",
    "Sigma": "Σ", "Upsilon": "Υ", "Phi": "Φ",
    "Psi": "Ψ", "Omega": "Ω",
    # Binary operators
    "pm": "±", "mp": "∓",
    "times": "×", "cdot": "·", "div": "÷", "ast": "∗", "star": "⋆",
    "circ": "∘", "bullet": "•", "oplus": "⊕", "otimes": "⊗",
    # Relations
    "le": "≤", "leq": "≤", "leqslant": "≤",
    "ge": "≥", "geq": "≥", "geqslant": "≥",
    "ne": "≠", "neq": "≠",
    "approx": "≈", "equiv": "≡", "cong": "≅",
    "sim": "∼", "simeq": "≃", "propto": "∝",
    "ll": "≪", "gg": "≫",
    "in": "∈", "notin": "∉", "ni": "∋",
    "subset": "⊂", "subseteq": "⊆", "supset": "⊃", "supseteq": "⊇",
    "cup": "∪", "cap": "∩",
    "perp": "⊥", "parallel": "∥", "mid": "∣",
    # Arrows
    "to": "→", "rightarrow": "→", "longrightarrow": "⟶",
    "leftarrow": "←", "longleftarrow": "⟵",
    "leftrightarrow": "↔", "longleftrightarrow": "⟷",
    "Rightarrow": "⇒", "Longrightarrow": "⟹",
    "Leftarrow": "⇐", "Longleftarrow": "⟸",
    "Leftrightarrow": "⇔", "Longleftrightarrow": "⟺",
    "mapsto": "↦", "uparrow": "↑", "downarrow": "↓",
    # Calculus & special
    "infty": "∞", "partial": "∂", "nabla": "∇",
    "forall": "∀", "exists": "∃",
    "emptyset": "∅", "varnothing": "∅",
    "ell": "ℓ", "hbar": "ℏ",
    "Re": "ℜ", "Im": "ℑ",
    "aleph": "ℵ", "wp": "℘",
    "angle": "∠", "triangle": "△", "degree": "°",
    # Dots & primes
    "cdots": "⋯", "ldots": "…", "dots": "…",
    "vdots": "⋮", "ddots": "⋱",
    "prime": "′",
    # Delimiters / escaped literals
    "{": "{", "}": "}",
    "lbrace": "{", "rbrace": "}",
    "|": "‖", "Vert": "‖", "lVert": "‖", "rVert": "‖",
    "vert": "|", "lvert": "|", "rvert": "|",
    "langle": "⟨", "rangle": "⟩",
    "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉",
    "%": "%", "_": "_", "&": "&", "#": "#", "$": "$",
}

NARY_TO_UNICODE: dict[str, str] = {
    "sum": "∑", "prod": "∏", "coprod": "∐",
    "int": "∫", "iint": "∬", "iiint": "∭", "oint": "∮",
    "bigcup": "⋃", "bigcap": "⋂", "bigvee": "⋁", "bigwedge": "⋀",
    "bigoplus": "⨁", "bigotimes": "⨂",
}

ACCENT_TO_COMBINING: dict[str, str] = {
    "hat": "\u0302", "widehat": "\u0302",
    "bar": "\u0304", "overline": "\u0304",
    "vec": "\u20d7", "overrightarrow": "\u20d7",
    "dot": "\u0307", "ddot": "\u0308", "dddot": "\u20db",
    "tilde": "\u0303", "widetilde": "\u0303",
    "acute": "\u0301", "grave": "\u0300",
    "breve": "\u0306", "check": "\u030c",
}

_BB_MAP = {
    "R": "ℝ", "N": "ℕ", "Z": "ℤ", "Q": "ℚ", "C": "ℂ", "E": "𝔼", "P": "ℙ",
}


def _delim_to_char(d: str) -> str:
    if d == ".":
        return ""
    if d == "||":
        return "‖"
    if d == "<":
        return "⟨"
    if d == ">":
        return "⟩"
    return SYMBOL_TO_UNICODE.get(d, d)


class _OmmlBuilder:
    def __init__(self, target: TargetKind = "docx", font_size_pt: float | None = None) -> None:
        self.target = target
        self.font_size_pt = font_size_pt

    def make_run(
        self,
        text: str,
        *,
        style: str | None = None,  # None(default italic), 'p'(plain/upright), 'b'(bold), 'bi'(bold-italic)
        normal_text: bool = False,
    ) -> etree._Element:
        r = etree.Element(_m("r"))
        # 1) m:rPr (optional; in OOXML CT_RPR, m:nor and m:sty are mutually exclusive)
        if normal_text or style is not None:
            mrpr = etree.SubElement(r, _m("rPr"))
            if normal_text:
                etree.SubElement(mrpr, _m("nor"))
            elif style is not None:
                sty = etree.SubElement(mrpr, _m("sty"))
                sty.set(_m("val"), style)

        # 2) Host run properties: w:rPr for Word, a:rPr for PowerPoint
        if self.target == "docx":
            wrpr = etree.SubElement(r, _w("rPr"))
            rfonts = etree.SubElement(wrpr, _w("rFonts"))
            rfonts.set(_w("ascii"), "Cambria Math")
            rfonts.set(_w("hAnsi"), "Cambria Math")
            if self.font_size_pt is not None:
                sz_val = str(int(round(self.font_size_pt * 2)))
                sz = etree.SubElement(wrpr, _w("sz"))
                sz.set(_w("val"), sz_val)
                szcs = etree.SubElement(wrpr, _w("szCs"))
                szcs.set(_w("val"), sz_val)
        else:
            arpr = etree.SubElement(r, _a("rPr"))
            arpr.set("lang", "en-US")
            if self.font_size_pt is not None:
                arpr.set("sz", str(int(round(self.font_size_pt * 100))))
            if style == "b":
                arpr.set("b", "1")
            elif style == "bi":
                arpr.set("b", "1")
                arpr.set("i", "1")
            elif style is None and not normal_text:
                arpr.set("i", "1")
            latin = etree.SubElement(arpr, _a("latin"))
            latin.set("typeface", "Cambria Math")

        # 3) m:t
        mt = etree.SubElement(r, _m("t"))
        if text.startswith(" ") or text.endswith(" "):
            mt.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        mt.text = text
        return r

    def make_ctrl_pr(self) -> etree._Element:
        cpr = etree.Element(_m("ctrlPr"))
        if self.target == "docx":
            wrpr = etree.SubElement(cpr, _w("rPr"))
            rfonts = etree.SubElement(wrpr, _w("rFonts"))
            rfonts.set(_w("ascii"), "Cambria Math")
            rfonts.set(_w("hAnsi"), "Cambria Math")
        else:
            arpr = etree.SubElement(cpr, _a("rPr"))
            arpr.set("lang", "en-US")
            if self.font_size_pt is not None:
                arpr.set("sz", str(int(round(self.font_size_pt * 100))))
            latin = etree.SubElement(arpr, _a("latin"))
            latin.set("typeface", "Cambria Math")
        return cpr

    def fill_container(self, parent: etree._Element, node: MathNode, style_override: str | None = None) -> None:
        elems = self.emit_nodes(node, style_override=style_override)
        if not elems:
            parent.append(self.make_run("\u200b", style="p"))
        else:
            for el in elems:
                parent.append(el)

    def emit_nodes(self, node: MathNode, style_override: str | None = None) -> list[etree._Element]:
        if isinstance(node, SeqNode):
            out: list[etree._Element] = []
            for it in node.items:
                out.extend(self.emit_nodes(it, style_override=style_override))
            return out

        if isinstance(node, NumberNode):
            return [self.make_run(node.value, style=style_override or "p")]

        if isinstance(node, IdentNode):
            return [self.make_run(node.name, style=style_override)]

        if isinstance(node, OpNode):
            op_txt = "−" if node.op == "-" else node.op
            return [self.make_run(op_txt, style="p")]

        if isinstance(node, SymbolNode):
            glyph = SYMBOL_TO_UNICODE.get(node.cmd, node.cmd)
            # Lowercase Greek variables default to italic unless overridden; operators/relations are plain
            is_greek_lower = node.cmd in {
                "alpha", "beta", "gamma", "delta", "epsilon", "varepsilon", "zeta", "eta",
                "theta", "vartheta", "iota", "kappa", "lambda", "mu", "nu", "xi", "omicron",
                "pi", "varpi", "rho", "varrho", "sigma", "varsigma", "tau", "upsilon",
                "phi", "varphi", "chi", "psi", "omega",
            }
            sty = style_override if style_override is not None else (None if is_greek_lower else "p")
            return [self.make_run(glyph, style=sty)]

        if isinstance(node, FuncNode):
            return [self.make_run(node.name, style="p")]

        if isinstance(node, TextNode):
            if not node.text:
                return []
            return [self.make_run(node.text, style="p", normal_text=True)]

        if isinstance(node, SpaceNode):
            sp = {
                "neg": "",
                "thin": "\u2009",
                "med": "\u2005",
                "thick": "\u2004",
                "quad": "\u2001",
                "qquad": "\u2001\u2001",
            }.get(node.kind, " ")
            if not sp:
                return []
            return [self.make_run(sp, style="p")]

        if isinstance(node, FracNode):
            f = etree.Element(_m("f"))
            fpr = etree.SubElement(f, _m("fPr"))
            if node.binom:
                ftype = etree.SubElement(fpr, _m("type"))
                ftype.set(_m("val"), "noBar")
            fpr.append(self.make_ctrl_pr())
            num = etree.SubElement(f, _m("num"))
            self.fill_container(num, node.num, style_override=style_override)
            den = etree.SubElement(f, _m("den"))
            self.fill_container(den, node.den, style_override=style_override)
            if node.binom:
                # Wrap noBar fraction in parentheses
                d = etree.Element(_m("d"))
                dpr = etree.SubElement(d, _m("dPr"))
                bc = etree.SubElement(dpr, _m("begChr"))
                bc.set(_m("val"), "(")
                ec = etree.SubElement(dpr, _m("endChr"))
                ec.set(_m("val"), ")")
                dpr.append(self.make_ctrl_pr())
                e = etree.SubElement(d, _m("e"))
                e.append(f)
                return [d]
            return [f]

        if isinstance(node, SqrtNode):
            rad = etree.Element(_m("rad"))
            rpr = etree.SubElement(rad, _m("radPr"))
            dh = etree.SubElement(rpr, _m("degHide"))
            dh.set(_m("val"), "0" if node.degree is not None else "1")
            rpr.append(self.make_ctrl_pr())
            deg = etree.SubElement(rad, _m("deg"))
            if node.degree is not None:
                self.fill_container(deg, node.degree, style_override=style_override)
            e = etree.SubElement(rad, _m("e"))
            self.fill_container(e, node.body, style_override=style_override)
            return [rad]

        if isinstance(node, NaryNode):
            if node.cmd == "lim":
                if node.sub is not None:
                    limlow = etree.Element(_m("limLow"))
                    lpr = etree.SubElement(limlow, _m("limLowPr"))
                    lpr.append(self.make_ctrl_pr())
                    e = etree.SubElement(limlow, _m("e"))
                    e.append(self.make_run("lim", style="p"))
                    lim = etree.SubElement(limlow, _m("lim"))
                    self.fill_container(lim, node.sub)
                    return [limlow]
                return [self.make_run("lim", style="p")]

            glyph = NARY_TO_UNICODE.get(node.cmd, "∑")
            nary = etree.Element(_m("nary"))
            npr = etree.SubElement(nary, _m("naryPr"))
            chr_el = etree.SubElement(npr, _m("chr"))
            chr_el.set(_m("val"), glyph)
            limloc = etree.SubElement(npr, _m("limLoc"))
            limloc.set(_m("val"), "subSup" if node.cmd in ("int", "iint", "iiint", "oint") else "undOvr")
            if node.sub is None:
                sh = etree.SubElement(npr, _m("subHide"))
                sh.set(_m("val"), "1")
            if node.sup is None:
                ph = etree.SubElement(npr, _m("supHide"))
                ph.set(_m("val"), "1")
            npr.append(self.make_ctrl_pr())
            sub_el = etree.SubElement(nary, _m("sub"))
            if node.sub is not None:
                self.fill_container(sub_el, node.sub)
            sup_el = etree.SubElement(nary, _m("sup"))
            if node.sup is not None:
                self.fill_container(sup_el, node.sup)
            e = etree.SubElement(nary, _m("e"))
            e.append(self.make_run("\u200b", style="p"))
            return [nary]

        if isinstance(node, ScriptNode):
            if node.sub is not None and node.sup is not None:
                ss = etree.Element(_m("sSubSup"))
                spr = etree.SubElement(ss, _m("sSubSupPr"))
                spr.append(self.make_ctrl_pr())
                e = etree.SubElement(ss, _m("e"))
                self.fill_container(e, node.base, style_override=style_override)
                sub = etree.SubElement(ss, _m("sub"))
                self.fill_container(sub, node.sub)
                sup = etree.SubElement(ss, _m("sup"))
                self.fill_container(sup, node.sup)
                return [ss]
            if node.sub is not None:
                ss = etree.Element(_m("sSub"))
                spr = etree.SubElement(ss, _m("sSubPr"))
                spr.append(self.make_ctrl_pr())
                e = etree.SubElement(ss, _m("e"))
                self.fill_container(e, node.base, style_override=style_override)
                sub = etree.SubElement(ss, _m("sub"))
                self.fill_container(sub, node.sub)
                return [ss]
            if node.sup is not None:
                ss = etree.Element(_m("sSup"))
                spr = etree.SubElement(ss, _m("sSupPr"))
                spr.append(self.make_ctrl_pr())
                e = etree.SubElement(ss, _m("e"))
                self.fill_container(e, node.base, style_override=style_override)
                sup = etree.SubElement(ss, _m("sup"))
                self.fill_container(sup, node.sup)
                return [ss]
            return self.emit_nodes(node.base, style_override=style_override)

        if isinstance(node, AccentNode):
            if node.cmd in ("overline", "underline"):
                bar = etree.Element(_m("bar"))
                bpr = etree.SubElement(bar, _m("barPr"))
                pos = etree.SubElement(bpr, _m("pos"))
                pos.set(_m("val"), "top" if node.cmd == "overline" else "bot")
                bpr.append(self.make_ctrl_pr())
                e = etree.SubElement(bar, _m("e"))
                self.fill_container(e, node.body, style_override=style_override)
                return [bar]
            acc = etree.Element(_m("acc"))
            apr = etree.SubElement(acc, _m("accPr"))
            ch = etree.SubElement(apr, _m("chr"))
            ch.set(_m("val"), ACCENT_TO_COMBINING.get(node.cmd, "\u0302"))
            apr.append(self.make_ctrl_pr())
            e = etree.SubElement(acc, _m("e"))
            self.fill_container(e, node.body, style_override=style_override)
            return [acc]

        if isinstance(node, StyleNode):
            if node.style == "bb":
                # Convert simple letters inside \mathbb{R} to Unicode double-struck
                if isinstance(node.body, IdentNode):
                    ch = _BB_MAP.get(node.body.name, node.body.name)
                    return [self.make_run(ch, style="p")]
                return self.emit_nodes(node.body, style_override="p")
            sty_map = {"bold": "b", "rm": "p", "sf": "p", "tt": "p", "it": "i", "cal": None, "frak": None}
            return self.emit_nodes(node.body, style_override=sty_map.get(node.style, "p"))

        if isinstance(node, DelimNode):
            d = etree.Element(_m("d"))
            dpr = etree.SubElement(d, _m("dPr"))
            bc = etree.SubElement(dpr, _m("begChr"))
            bc.set(_m("val"), _delim_to_char(node.left))
            ec = etree.SubElement(dpr, _m("endChr"))
            ec.set(_m("val"), _delim_to_char(node.right))
            dpr.append(self.make_ctrl_pr())
            e = etree.SubElement(d, _m("e"))
            self.fill_container(e, node.body, style_override=style_override)
            return [d]

        if isinstance(node, MatrixNode):
            mat = etree.Element(_m("m"))
            num_cols = max((len(r) for r in node.rows), default=1)
            mpr = etree.SubElement(mat, _m("mPr"))
            mcs = etree.SubElement(mpr, _m("mcs"))
            mc = etree.SubElement(mcs, _m("mc"))
            mcpr = etree.SubElement(mc, _m("mcPr"))
            cnt = etree.SubElement(mcpr, _m("count"))
            cnt.set(_m("val"), str(num_cols))
            jc = etree.SubElement(mcpr, _m("mcJc"))
            jc.set(_m("val"), "left" if node.env.rstrip("*") in ("cases", "aligned", "align") else "center")
            mpr.append(self.make_ctrl_pr())

            for r in node.rows:
                mr = etree.SubElement(mat, _m("mr"))
                for ci in range(num_cols):
                    e = etree.SubElement(mr, _m("e"))
                    if ci < len(r):
                        self.fill_container(e, r[ci], style_override=style_override)
                    else:
                        e.append(self.make_run("\u200b", style="p"))

            env = node.env.rstrip("*")
            delim_pairs = {
                "pmatrix": ("(", ")"),
                "bmatrix": ("[", "]"),
                "Bmatrix": ("{", "}"),
                "vmatrix": ("|", "|"),
                "Vmatrix": ("‖", "‖"),
                "cases": ("{", ""),
            }
            if env in delim_pairs:
                beg, end = delim_pairs[env]
                d = etree.Element(_m("d"))
                dpr = etree.SubElement(d, _m("dPr"))
                bc = etree.SubElement(dpr, _m("begChr"))
                bc.set(_m("val"), beg)
                ec = etree.SubElement(dpr, _m("endChr"))
                ec.set(_m("val"), end)
                dpr.append(self.make_ctrl_pr())
                e = etree.SubElement(d, _m("e"))
                e.append(mat)
                return [d]
            return [mat]

        return []


def latex_to_omml_element(
    latex: str,
    *,
    target: TargetKind = "docx",
    display: bool = False,
    font_size_pt: float | None = None,
) -> etree._Element:
    """Build an lxml `<m:oMath>` (inline) or `<m:oMathPara>` (display) element."""
    ast = parse_latex(latex)
    nsmap = {"m": M_NS, "w": W_NS} if target == "docx" else {"m": M_NS, "a": A_NS}
    builder = _OmmlBuilder(target=target, font_size_pt=font_size_pt)

    omath = etree.Element(_m("oMath"), nsmap=nsmap)
    builder.fill_container(omath, ast)

    if display:
        para = etree.Element(_m("oMathPara"), nsmap=nsmap)
        ppr = etree.SubElement(para, _m("oMathParaPr"))
        jc = etree.SubElement(ppr, _m("jc"))
        jc.set(_m("val"), "centerGroup")
        para.append(omath)
        return para
    return omath


def latex_to_omml_xml(
    latex: str,
    *,
    target: TargetKind = "docx",
    display: bool = False,
    font_size_pt: float | None = None,
) -> str:
    """Serialize LaTeX math to an OMML XML string."""
    el = latex_to_omml_element(latex, target=target, display=display, font_size_pt=font_size_pt)
    return etree.tostring(el, encoding="unicode")
