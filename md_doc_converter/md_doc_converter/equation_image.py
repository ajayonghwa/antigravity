"""Optional high-DPI transparent PNG equation renderer using matplotlib.mathtext.

Useful for PowerPoint `--pptx-eq-mode image` or `<mc:Fallback>` snapshots when
pixel-identical LaTeX rendering is preferred over editable OMML.
"""

from __future__ import annotations

import io
import os
import re
import tempfile

# Ensure matplotlib uses a writable config/cache dir in sandboxed environments
if "MPLCONFIGDIR" not in os.environ:
    os.environ["MPLCONFIGDIR"] = os.path.join(tempfile.gettempdir(), "md_doc_converter_mpl")


def _sanitize_for_mathtext(latex: str) -> str:
    """Normalize LaTeX constructs that matplotlib mathtext doesn't natively support."""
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
    """Render LaTeX math into transparent PNG bytes + (width_px, height_px).

    Returns None if matplotlib cannot parse an unsupported LaTeX environment
    (e.g., complex multiline matrices/cases), allowing callers to fall back cleanly.
    """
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
        fig.text(
            0.0,
            0.0,
            f"${sanitized}$",
            fontsize=fontsize,
            color=color,
            usetex=False,
        )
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
