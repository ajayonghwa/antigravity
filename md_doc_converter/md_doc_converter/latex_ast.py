"""Recursive-descent LaTeX Math AST parser (zero external dependencies)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Union


# ---------------------------------------------------------------------------
# AST Node definitions
# ---------------------------------------------------------------------------

@dataclass
class SeqNode:
    items: list["MathNode"] = field(default_factory=list)


@dataclass
class IdentNode:
    name: str  # variable or multi-letter identifier


@dataclass
class NumberNode:
    value: str


@dataclass
class OpNode:
    op: str  # raw operator like '+', '-', '=', '<', '>', ',', ';', ':', '!', '|', etc.


@dataclass
class SymbolNode:
    cmd: str  # LaTeX command name without backslash, e.g. 'alpha', 'le', 'infty', 'cdot'


@dataclass
class FuncNode:
    name: str  # upright math operator/function name, e.g. 'sin', 'ln', 'exp', 'Im'


@dataclass
class TextNode:
    text: str  # literal text inside \text{...} or \textrm{...}


@dataclass
class SpaceNode:
    kind: str  # 'neg', 'thin', 'med', 'thick', 'quad', 'qquad'


@dataclass
class FracNode:
    num: "MathNode"
    den: "MathNode"
    binom: bool = False  # True for \binom{n}{k}


@dataclass
class SqrtNode:
    body: "MathNode"
    degree: "MathNode | None" = None


@dataclass
class ScriptNode:
    base: "MathNode"
    sub: "MathNode | None" = None
    sup: "MathNode | None" = None


@dataclass
class NaryNode:
    cmd: str  # 'sum', 'int', 'iint', 'iiint', 'oint', 'prod', 'coprod', 'bigcup', 'bigcap', 'lim'
    sub: "MathNode | None" = None
    sup: "MathNode | None" = None


@dataclass
class AccentNode:
    cmd: str  # 'hat', 'bar', 'overline', 'underline', 'vec', 'dot', 'ddot', 'tilde', etc.
    body: "MathNode"


@dataclass
class StyleNode:
    style: str  # 'rm', 'bold', 'it', 'sf', 'tt', 'cal', 'bb', 'frak'
    body: "MathNode"


@dataclass
class DelimNode:
    left: str   # '(', '[', '{', '|', '||', '.', '<', 'lfloor', 'lceil', etc.
    right: str  # ')', ']', '}', '|', '||', '.', '>', 'rfloor', 'rceil', etc.
    body: "MathNode"


@dataclass
class MatrixNode:
    env: str  # 'matrix', 'pmatrix', 'bmatrix', 'Bmatrix', 'vmatrix', 'Vmatrix', 'cases', 'aligned', 'array'
    rows: list[list["MathNode"]] = field(default_factory=list)


MathNode = Union[
    SeqNode,
    IdentNode,
    NumberNode,
    OpNode,
    SymbolNode,
    FuncNode,
    TextNode,
    SpaceNode,
    FracNode,
    SqrtNode,
    ScriptNode,
    NaryNode,
    AccentNode,
    StyleNode,
    DelimNode,
    MatrixNode,
]


# ---------------------------------------------------------------------------
# Symbol / command tables
# ---------------------------------------------------------------------------

KNOWN_FUNCS = {
    "sin", "cos", "tan", "cot", "sec", "csc",
    "arcsin", "arccos", "arctan",
    "sinh", "cosh", "tanh", "coth",
    "ln", "log", "exp", "max", "min", "sup", "inf",
    "det", "dim", "ker", "arg", "deg", "gcd", "Pr",
    "limsup", "liminf", "hom", "lg",
}

NARY_CMDS = {
    "sum", "prod", "coprod",
    "int", "iint", "iiint", "oint",
    "bigcup", "bigcap", "bigvee", "bigwedge", "bigoplus", "bigotimes",
    "lim",
}

ACCENT_CMDS = {
    "hat", "widehat",
    "bar", "overline",
    "underline",
    "vec", "overrightarrow",
    "dot", "ddot", "dddot",
    "tilde", "widetilde",
    "acute", "grave", "breve", "check",
}

STYLE_CMDS = {
    "mathrm": "rm",
    "rm": "rm",
    "mathbf": "bold",
    "bf": "bold",
    "boldsymbol": "bold",
    "bm": "bold",
    "mathit": "it",
    "it": "it",
    "mathsf": "sf",
    "mathtt": "tt",
    "mathcal": "cal",
    "mathbb": "bb",
    "mathfrak": "frak",
}

TEXT_CMDS = {"text", "textrm", "textbf", "textit", "mbox", "hbox"}

SPACE_CMDS = {
    "!": "neg",
    ",": "thin",
    ":": "med",
    ";": "thick",
    " ": "med",
    "quad": "quad",
    "qquad": "qquad",
    "enspace": "med",
    "thinspace": "thin",
}

# Sizing prefixes to ignore cleanly (we emit normal delimiters)
DELIM_SIZE_CMDS = {
    "big", "Big", "bigg", "Bigg",
    "bigl", "Bigl", "biggl", "Biggl",
    "bigr", "Bigr", "biggr", "Biggr",
    "bigm", "Bigm", "biggm", "Biggm",
    "displaystyle", "textstyle", "scriptstyle", "scriptscriptstyle",
    "limits", "nolimits",
}


# ---------------------------------------------------------------------------
# Lexer
# ---------------------------------------------------------------------------

@dataclass
class _Tok:
    kind: str   # 'CMD', 'LBRACE', 'RBRACE', 'LBRACK', 'RBRACK', 'SUB', 'SUP', 'AMP', 'NEWLINE', 'NUM', 'ALPHA', 'OP', 'SPACE'
    val: str


def _tokenize(src: str) -> list[_Tok]:
    toks: list[_Tok] = []
    i = 0
    n = len(src)
    while i < n:
        ch = src[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "%":
            # LaTeX comment to end of line
            nl = src.find("\n", i)
            i = n if nl == -1 else nl + 1
            continue
        if ch == "\\":
            if i + 1 >= n:
                i += 1
                continue
            nxt = src[i + 1]
            if nxt == "\\":
                toks.append(_Tok("NEWLINE", "\\\\"))
                i += 2
                # Optional spacing argument like \\[4pt]
                if i < n and src[i] == "[":
                    end_b = src.find("]", i + 1)
                    if end_b != -1:
                        i = end_b + 1
                continue
            if nxt.isalpha():
                j = i + 1
                while j < n and src[j].isalpha():
                    j += 1
                toks.append(_Tok("CMD", src[i + 1 : j]))
                i = j
                continue
            # Single non-alpha control symbol: \, \; \: \! \{ \} \| \_ \% \& \# \ 
            toks.append(_Tok("CMD", nxt))
            i += 2
            continue
        if ch == "{":
            toks.append(_Tok("LBRACE", "{"))
            i += 1
        elif ch == "}":
            toks.append(_Tok("RBRACE", "}"))
            i += 1
        elif ch == "[":
            toks.append(_Tok("LBRACK", "["))
            i += 1
        elif ch == "]":
            toks.append(_Tok("RBRACK", "]"))
            i += 1
        elif ch == "_":
            toks.append(_Tok("SUB", "_"))
            i += 1
        elif ch == "^":
            toks.append(_Tok("SUP", "^"))
            i += 1
        elif ch == "&":
            toks.append(_Tok("AMP", "&"))
            i += 1
        elif ch.isdigit() or (ch == "." and i + 1 < n and src[i + 1].isdigit()):
            j = i + 1
            while j < n and (src[j].isdigit() or (src[j] == "." and j + 1 < n and src[j + 1].isdigit())):
                j += 1
            toks.append(_Tok("NUM", src[i:j]))
            i = j
        elif ch.isalpha():
            toks.append(_Tok("ALPHA", ch))
            i += 1
        else:
            toks.append(_Tok("OP", ch))
            i += 1
    return toks


# ---------------------------------------------------------------------------
# Recursive-Descent Parser
# ---------------------------------------------------------------------------

class _Parser:
    def __init__(self, src: str) -> None:
        self.src = src
        self.toks = _tokenize(src)
        self.pos = 0

    def peek(self, offset: int = 0) -> _Tok | None:
        idx = self.pos + offset
        if 0 <= idx < len(self.toks):
            return self.toks[idx]
        return None

    def pop(self) -> _Tok | None:
        if self.pos < len(self.toks):
            t = self.toks[self.pos]
            self.pos += 1
            return t
        return None

    def parse_seq(self, stop_kinds: set[str] | None = None, stop_cmds: set[str] | None = None) -> MathNode:
        items: list[MathNode] = []
        stop_kinds = stop_kinds or set()
        stop_cmds = stop_cmds or set()

        while self.pos < len(self.toks):
            t = self.peek()
            assert t is not None
            if t.kind in stop_kinds:
                break
            if t.kind == "CMD" and t.val in stop_cmds:
                break
            node = self.parse_term()
            if node is not None:
                items.append(node)

        if len(items) == 1:
            return items[0]
        return SeqNode(items=items)

    def parse_term(self) -> MathNode | None:
        base = self.parse_atom()
        if base is None:
            return None

        # Skip \limits / \nolimits immediately following an operator
        while self.peek() and self.peek().kind == "CMD" and self.peek().val in ("limits", "nolimits"):
            self.pop()

        # Attach subscripts / superscripts (in either order: _^ or ^_)
        sub: MathNode | None = None
        sup: MathNode | None = None
        while self.peek() and self.peek().kind in ("SUB", "SUP"):
            tok = self.pop()
            arg = self.parse_arg()
            if tok.kind == "SUB":
                sub = arg
            else:
                sup = arg

        # Handle trailing prime apostrophes (e.g. w'', f')
        primes = 0
        while self.peek() and self.peek().kind == "OP" and self.peek().val == "'":
            self.pop()
            primes += 1
        if primes > 0:
            prime_node = SymbolNode("prime") if primes == 1 else SeqNode([SymbolNode("prime")] * primes)
            if sup is None:
                sup = prime_node
            else:
                sup = SeqNode([prime_node, sup])

        if isinstance(base, NaryNode):
            base.sub = sub
            base.sup = sup
            return base
        if sub is not None or sup is not None:
            return ScriptNode(base=base, sub=sub, sup=sup)
        return base

    def parse_arg(self) -> MathNode:
        """Parse a single LaTeX argument: either { ... } or a single atom."""
        t = self.peek()
        if t is None:
            return SeqNode([])
        if t.kind == "LBRACE":
            self.pop()
            inner = self.parse_seq(stop_kinds={"RBRACE"})
            if self.peek() and self.peek().kind == "RBRACE":
                self.pop()
            return inner
        atom = self.parse_atom()
        return atom if atom is not None else SeqNode([])

    def _read_braced_raw_text(self) -> str:
        """Read the text content inside {...} preserving words and punctuation cleanly."""
        t = self.peek()
        if t is None:
            return ""
        if t.kind != "LBRACE":
            atom = self.pop()
            return atom.val if atom else ""
        self.pop()  # consume '{'
        depth = 1
        parts: list[str] = []
        while self.pos < len(self.toks) and depth > 0:
            cur = self.pop()
            assert cur is not None
            if cur.kind == "LBRACE":
                depth += 1
                parts.append("{")
            elif cur.kind == "RBRACE":
                depth -= 1
                if depth > 0:
                    parts.append("}")
            elif cur.kind == "CMD":
                if cur.val in (" ", ",", ";", ":", "quad"):
                    parts.append(" ")
                elif cur.val in ("_", "%", "&", "#", "$", "{", "}"):
                    parts.append(cur.val)
                else:
                    parts.append(cur.val)
            else:
                parts.append(cur.val)
        return "".join(parts)

    def _parse_delim_token(self) -> str:
        t = self.pop()
        if t is None:
            return "."
        if t.kind == "CMD":
            mapping = {
                "{": "{",
                "}": "}",
                "lbrace": "{",
                "rbrace": "}",
                "|": "||",
                "Vert": "||",
                "lVert": "||",
                "rVert": "||",
                "vert": "|",
                "lvert": "|",
                "rvert": "|",
                "langle": "<",
                "rangle": ">",
                "lfloor": "lfloor",
                "rfloor": "rfloor",
                "lceil": "lceil",
                "rceil": "rceil",
            }
            return mapping.get(t.val, t.val)
        return t.val

    def parse_atom(self) -> MathNode | None:
        t = self.peek()
        if t is None:
            return None

        if t.kind == "LBRACE":
            self.pop()
            inner = self.parse_seq(stop_kinds={"RBRACE"})
            if self.peek() and self.peek().kind == "RBRACE":
                self.pop()
            return inner

        if t.kind == "RBRACE":
            # Stray closing brace — consume to avoid infinite loop
            self.pop()
            return None

        if t.kind == "NUM":
            self.pop()
            return NumberNode(t.val)

        if t.kind == "ALPHA":
            self.pop()
            return IdentNode(t.val)

        if t.kind in ("LBRACK", "RBRACK", "OP"):
            self.pop()
            return OpNode(t.val)

        if t.kind == "CMD":
            self.pop()
            cmd = t.val

            # Ignore pure sizing directives
            if cmd in DELIM_SIZE_CMDS:
                return None

            # Spacing commands
            if cmd in SPACE_CMDS:
                return SpaceNode(SPACE_CMDS[cmd])

            # Fractions
            if cmd in ("frac", "dfrac", "tfrac", "cfrac"):
                num = self.parse_arg()
                den = self.parse_arg()
                return FracNode(num=num, den=den, binom=False)

            if cmd in ("binom", "dbinom", "tbinom"):
                num = self.parse_arg()
                den = self.parse_arg()
                return FracNode(num=num, den=den, binom=True)

            # Square / nth root
            if cmd == "sqrt":
                deg: MathNode | None = None
                if self.peek() and self.peek().kind == "LBRACK":
                    self.pop()
                    deg = self.parse_seq(stop_kinds={"RBRACK"})
                    if self.peek() and self.peek().kind == "RBRACK":
                        self.pop()
                body = self.parse_arg()
                return SqrtNode(body=body, degree=deg)

            # \left ... \right
            if cmd == "left":
                left_d = self._parse_delim_token()
                body = self.parse_seq(stop_cmds={"right"})
                right_d = "."
                if self.peek() and self.peek().kind == "CMD" and self.peek().val == "right":
                    self.pop()
                    right_d = self._parse_delim_token()
                return DelimNode(left=left_d, right=right_d, body=body)

            if cmd == "right":
                # Unmatched \right: consume delimiter and treat as OpNode
                d = self._parse_delim_token()
                return OpNode(d) if d != "." else None

            # Environments: \begin{...} ... \end{...}
            if cmd == "begin":
                env_name = self._read_braced_raw_text().strip()
                # Skip optional column spec for array: \begin{array}{cc}
                if env_name == "array" and self.peek() and self.peek().kind == "LBRACE":
                    self._read_braced_raw_text()
                return self._parse_environment(env_name)

            if cmd == "end":
                # Stray \end{...}
                if self.peek() and self.peek().kind == "LBRACE":
                    self._read_braced_raw_text()
                return None

            # Text commands
            if cmd in TEXT_CMDS:
                txt = self._read_braced_raw_text()
                return TextNode(txt)

            # \operatorname{Im}, \operatorname{argmax}
            if cmd == "operatorname":
                # Handle optional * (\operatorname*)
                if self.peek() and self.peek().kind == "OP" and self.peek().val == "*":
                    self.pop()
                op_name = self._read_braced_raw_text().strip()
                return FuncNode(op_name)

            # Accents
            if cmd in ACCENT_CMDS:
                body = self.parse_arg()
                return AccentNode(cmd=cmd, body=body)

            # Font styles
            if cmd in STYLE_CMDS:
                body = self.parse_arg()
                return StyleNode(style=STYLE_CMDS[cmd], body=body)

            # N-ary operators (\sum, \int, \prod, \lim, ...)
            if cmd in NARY_CMDS:
                return NaryNode(cmd=cmd)

            # Built-in functions (\sin, \cos, \ln, \exp, ...)
            if cmd in KNOWN_FUNCS:
                return FuncNode(cmd)

            # Escaped delimiters & literal punctuation
            if cmd in ("{", "}", "|", "%", "_", "&", "#", "$"):
                return SymbolNode(cmd)

            # Everything else: Greek letters, binary ops, relations, arrows, etc.
            return SymbolNode(cmd)

        # Fallback: consume unknown token
        self.pop()
        return None

    def _parse_environment(self, env_name: str) -> MatrixNode:
        rows: list[list[MathNode]] = []
        current_row: list[MathNode] = []

        while self.pos < len(self.toks):
            t = self.peek()
            assert t is not None
            if t.kind == "CMD" and t.val == "end":
                self.pop()
                if self.peek() and self.peek().kind == "LBRACE":
                    self._read_braced_raw_text()
                break

            cell = self.parse_seq(stop_kinds={"AMP", "NEWLINE"}, stop_cmds={"end"})
            current_row.append(cell)

            nxt = self.peek()
            if nxt is None:
                break
            if nxt.kind == "AMP":
                self.pop()
                continue
            if nxt.kind == "NEWLINE":
                self.pop()
                rows.append(current_row)
                current_row = []
                continue
            if nxt.kind == "CMD" and nxt.val == "end":
                continue
            # Safety guard
            break

        if current_row:
            # Avoid appending a trailing empty row after final \\
            if not (len(current_row) == 1 and isinstance(current_row[0], SeqNode) and not current_row[0].items):
                rows.append(current_row)

        return MatrixNode(env=env_name, rows=rows)


def parse_latex(latex: str) -> MathNode:
    """Parse a LaTeX math expression into a MathNode AST."""
    cleaned = latex.strip()
    return _Parser(cleaned).parse_seq()
