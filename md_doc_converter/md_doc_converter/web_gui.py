"""100% Offline Local Browser GUI for md_doc_converter (Python stdlib http.server only).

Zero external web dependencies, zero CDN links, works identically on macOS and Windows 11.
Launch via:
    python -m md_doc_converter.web_gui
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import uuid
import webbrowser
import zipfile
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .cli import _ensure_venv_paths, convert_file
from .html_parser import parse_html_file
from .ir import BlockQuoteBlock, HeadingBlock, ImageBlock, InlineImage, ListBlock, ParagraphBlock, TableBlock
from .md_parser import parse_markdown_file
from .style_profile import StyleProfile

PROJECT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_STYLE_JSON = PROJECT_DIR / "style_profile.json"

# In-memory store of generated artifacts for download during the local session
_JOBS_LOCK = threading.Lock()
_JOBS: dict[str, dict[str, Any]] = {}


def _find_free_port(host: str, preferred: int) -> int:
    for port in range(preferred, preferred + 25):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
                return port
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return int(s.getsockname()[1])


def _safe_filename(name: str, fallback: str = "document.md") -> str:
    base = Path(name).name.strip()
    if not base or base in (".", ".."):
        return fallback
    return base


def _cleanup_old_jobs(max_keep: int = 20) -> None:
    with _JOBS_LOCK:
        if len(_JOBS) <= max_keep:
            return
        ordered = sorted(_JOBS.items(), key=lambda kv: kv[1].get("created", 0.0))
        for jid, info in ordered[:-max_keep]:
            tmp_dir = info.get("tmp_dir")
            if tmp_dir and Path(tmp_dir).exists():
                shutil.rmtree(tmp_dir, ignore_errors=True)
            _JOBS.pop(jid, None)


def _apply_quick_overrides(profile: StyleProfile, opts: dict[str, Any]) -> StyleProfile:
    """Apply optional quick-control overrides from the GUI (table color, caption positions)."""
    tbl_theme = opts.get("table_theme")
    if tbl_theme == "plain":
        profile.table.header_bg = "none"
        profile.table.header_color = "#000000"
        profile.table.body_color = "#000000"
        profile.table.stripe_bg = "none"
        profile.table.border_color = "#000000"
    elif tbl_theme == "navy":
        profile.table.header_bg = "#1B365D"
        profile.table.header_color = "#FFFFFF"
        profile.table.body_color = "#000000"
        profile.table.stripe_bg = "#F8FAFC"
        profile.table.border_color = "#CBD5E1"
    elif tbl_theme == "gray":
        profile.table.header_bg = "#E2E8F0"
        profile.table.header_color = "#000000"
        profile.table.body_color = "#000000"
        profile.table.stripe_bg = "#FFFFFF"
        profile.table.border_color = "#64748B"

    t_cap = opts.get("table_caption_pos")
    if t_cap in ("top", "bottom", "none"):
        profile.table.caption_position = t_cap
    f_cap = opts.get("figure_caption_pos")
    if f_cap in ("top", "bottom", "none"):
        profile.figure.caption_position = f_cap
    return profile


def handle_convert_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Run conversion from JSON API payload; returns job metadata & downloadable file descriptors."""
    _ensure_venv_paths()
    _cleanup_old_jobs()

    job_id = uuid.uuid4().hex[:12]
    tmp_dir = Path(tempfile.mkdtemp(prefix=f"md2doc_gui_{job_id}_"))
    in_dir = tmp_dir / "input"
    in_dir.mkdir(parents=True, exist_ok=True)
    out_dir = tmp_dir / "output"
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1) Gather input documents (either uploaded files or local filesystem path)
    input_docs: list[Path] = []
    local_path_str = (payload.get("local_input_path") or "").strip()
    if local_path_str:
        lp = Path(local_path_str).expanduser().resolve()
        if not lp.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)
            raise ValueError(f"지정한 로컬 경로를 찾을 수 없습니다: {lp}")
        if lp.is_file():
            input_docs.append(lp)
        elif lp.is_dir():
            for f in sorted(lp.rglob("*")):
                if f.is_file() and f.suffix.lower() in (".md", ".markdown", ".html", ".htm"):
                    input_docs.append(f)

    # Write uploaded extra images first (preserve relative paths like figures/a.png if provided)
    for asset in payload.get("assets") or []:
        rel = (asset.get("path") or asset.get("name") or "").replace("\\", "/").lstrip("/")
        if not rel or ".." in Path(rel).parts:
            rel = _safe_filename(asset.get("name", "image.png"), "image.png")
        dest = in_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(base64.b64decode(asset["data_b64"]))
        # Also place a flat copy at in_dir/<basename> so simple relative refs match
        flat = in_dir / Path(rel).name
        if not flat.exists():
            flat.write_bytes(dest.read_bytes())

    for doc_item in payload.get("documents") or []:
        fname = _safe_filename(doc_item.get("name", "document.md"))
        dest = in_dir / fname
        dest.write_bytes(base64.b64decode(doc_item["data_b64"]))
        input_docs.append(dest)

    if not input_docs:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise ValueError("변환할 .md 또는 .html 파일을 선택해 주세요.")

    # 2) Formats & options
    formats = [f for f in (payload.get("formats") or ["hwpx"]) if f in ("hwpx", "docx", "pptx")]
    if not formats:
        formats = ["hwpx"]

    hwpx_eq_mode = payload.get("hwpx_eq_mode", "native")
    if hwpx_eq_mode not in ("native", "image"):
        hwpx_eq_mode = "native"
    pptx_eq_mode = payload.get("pptx_eq_mode", "omml")
    if pptx_eq_mode not in ("omml", "image", "unicode"):
        pptx_eq_mode = "omml"

    # 3) Style / template resolution
    style_mode = payload.get("style_mode", "default")  # default | preset | template | custom_json
    template_path: Path | None = None
    profile: StyleProfile | None = None

    tpl_upload = payload.get("template_hwpx")
    if tpl_upload and tpl_upload.get("data_b64"):
        tpl_name = _safe_filename(tpl_upload.get("name", "template.hwpx"), "template.hwpx")
        template_path = tmp_dir / tpl_name
        template_path.write_bytes(base64.b64decode(tpl_upload["data_b64"]))

    if style_mode == "template":
        if template_path is None:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            raise ValueError("참고할 기준 한글파일(.hwpx)을 선택해 주세요.")
        # Inherit directly from template; apply optional quick overrides if requested
        profile = StyleProfile.from_hwpx(template_path)
        if payload.get("apply_quick_overrides"):
            _apply_quick_overrides(profile, payload)
    elif style_mode == "custom_json":
        cjs = payload.get("custom_style_json")
        if not cjs or not cjs.get("data_b64"):
            shutil.rmtree(tmp_dir, ignore_errors=True)
            raise ValueError("적용할 스타일 JSON 파일을 선택해 주세요.")
        json_path = tmp_dir / "custom_style.json"
        json_path.write_bytes(base64.b64decode(cjs["data_b64"]))
        profile = StyleProfile.from_json(json_path)
    elif style_mode == "preset":
        preset_name = payload.get("preset", "tech_report")
        profile = StyleProfile.preset("official_kr" if preset_name == "official_kr" else "tech_report")
        _apply_quick_overrides(profile, payload)
    else:
        if DEFAULT_STYLE_JSON.is_file():
            profile = StyleProfile.from_json(DEFAULT_STYLE_JSON)
        else:
            profile = StyleProfile.preset("tech_report")
        _apply_quick_overrides(profile, payload)

    # Optional local save directory (if user wants files written directly to disk)
    save_dir_str = (payload.get("local_output_dir") or "").strip()
    target_out_dir = Path(save_dir_str).expanduser().resolve() if save_dir_str else out_dir
    target_out_dir.mkdir(parents=True, exist_ok=True)

    # 4) Convert every document
    generated_files: list[dict[str, Any]] = []
    file_map: dict[str, Path] = {}
    logs: list[str] = []
    warnings: list[str] = []

    def collect_missing_images(path: Path) -> list[str]:
        ir = parse_html_file(path) if path.suffix.lower() in (".html", ".htm") else parse_markdown_file(path)
        missing: list[str] = []

        def walk_inlines(nodes) -> None:
            for n in nodes:
                if isinstance(n, InlineImage) and n.resolved_path is None:
                    missing.append(n.src)

        def walk_blocks(blks) -> None:
            for b in blks:
                if isinstance(b, ImageBlock) and b.resolved_path is None:
                    missing.append(b.src)
                elif isinstance(b, (HeadingBlock, ParagraphBlock)):
                    walk_inlines(b.inlines)
                elif isinstance(b, TableBlock):
                    for c in b.headers:
                        walk_inlines(c.inlines)
                    for r in b.rows:
                        for c in r:
                            walk_inlines(c.inlines)
                elif isinstance(b, ListBlock):
                    for it in b.items:
                        walk_inlines(it.inlines)
                        walk_blocks(it.children)
                elif isinstance(b, BlockQuoteBlock):
                    walk_blocks(b.blocks)

        walk_blocks(ir.blocks)
        return missing

    for doc_path in input_docs:
        missing_imgs = collect_missing_images(doc_path)
        for msrc in missing_imgs:
            warnings.append(
                f"{doc_path.name}: 그림 파일을 찾지 못함 ({msrc}) — 해당 그림 파일(또는 폴더 전체)을 함께 끌어다 놓거나 고급 옵션에 로컬 경로를 입력해 주세요."
            )
        t0 = time.perf_counter()
        outs = convert_file(
            doc_path,
            target_out_dir,
            formats,
            hwpx_eq_mode=hwpx_eq_mode,
            pptx_eq_mode=pptx_eq_mode,
            style_profile=profile,
            template_path=template_path,
            validate_hwpx=True,
        )
        dt = time.perf_counter() - t0
        for fmt, out_p in outs.items():
            fid = f"{len(generated_files)}_{out_p.name}"
            file_map[fid] = out_p
            generated_files.append(
                {
                    "id": fid,
                    "name": out_p.name,
                    "format": fmt.upper(),
                    "size_bytes": out_p.stat().st_size,
                    "path": str(out_p),
                    "download_url": f"/api/download/{job_id}/{fid}",
                }
            )
        logs.append(
            f"[OK] {doc_path.name} ({dt:.2f}s) → "
            + ", ".join(f"{k.upper()} ({v.stat().st_size:,} B)" for k, v in outs.items())
        )

    # Build ZIP bundle if 2+ files generated
    zip_url = None
    if len(generated_files) > 1:
        zip_path = tmp_dir / "converted_docs.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for item in generated_files:
                zf.write(file_map[item["id"]], arcname=item["name"])
        file_map["__all__.zip"] = zip_path
        zip_url = f"/api/download/{job_id}/__all__.zip"

    with _JOBS_LOCK:
        _JOBS[job_id] = {
            "created": time.time(),
            "tmp_dir": str(tmp_dir),
            "files": file_map,
        }

    return {
        "ok": True,
        "job_id": job_id,
        "output_dir": str(target_out_dir) if save_dir_str else "",
        "files": generated_files,
        "zip_url": zip_url,
        "logs": logs,
        "warnings": warnings,
    }


def handle_extract_style_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Extract editable StyleProfile JSON from an uploaded reference .hwpx file."""
    tpl = payload.get("template_hwpx")
    if not tpl or not tpl.get("data_b64"):
        raise ValueError("스타일을 추출할 기준 .hwpx 파일을 선택해 주세요.")

    with tempfile.TemporaryDirectory(prefix="md2doc_extract_") as td:
        fname = _safe_filename(tpl.get("name", "template.hwpx"), "template.hwpx")
        p = Path(td) / fname
        p.write_bytes(base64.b64decode(tpl["data_b64"]))
        prof = StyleProfile.from_hwpx(p)
        json_text = json.dumps(prof.to_dict(), ensure_ascii=False, indent=2) + "\n"
        return {
            "ok": True,
            "filename": f"{p.stem}_style.json",
            "json_text": json_text,
            "summary": {
                "margin_left_mm": prof.page.margin_left_mm,
                "margin_right_mm": prof.page.margin_right_mm,
                "heading1_font": prof.heading1.font,
                "heading1_size_pt": prof.heading1.size_pt,
                "body_font": prof.body.font,
                "body_size_pt": prof.body.size_pt,
                "table_header_bg": prof.table.header_bg,
                "table_border_color": prof.table.border_color,
            },
        }


# ---------------------------------------------------------------------------
# 100% Offline Single-Page HTML UI (Zero CDN / External Assets)
# ---------------------------------------------------------------------------

INDEX_HTML = r"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>MD / HTML → HWPX · DOCX · PPTX 변환기</title>
<style>
  :root {
    --bg: #f1f5f9;
    --card: #ffffff;
    --navy: #0f172a;
    --navy-mid: #1e3a5f;
    --blue: #2563eb;
    --blue-hover: #1d4ed8;
    --border: #cbd5e1;
    --text: #1e293b;
    --muted: #64748b;
    --ok-bg: #ecfdf5;
    --ok-fg: #047857;
    --err-bg: #fef2f2;
    --err-fg: #b91c1c;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    font-family: "Malgun Gothic", "Apple SD Gothic Neo", "Segoe UI", sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.5;
  }
  header {
    background: var(--navy);
    color: #fff;
    padding: 16px 24px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
  }
  header h1 { margin: 0; font-size: 18px; font-weight: 700; }
  header p { margin: 2px 0 0; font-size: 12px; color: #cbd5e1; }
  .btn-shutdown {
    background: transparent;
    color: #cbd5e1;
    border: 1px solid #475569;
    border-radius: 6px;
    padding: 6px 12px;
    font-size: 12px;
    cursor: pointer;
  }
  .btn-shutdown:hover { background: #dc2626; border-color: #dc2626; color: #fff; }
  main {
    max-width: 920px;
    margin: 22px auto 48px;
    padding: 0 16px;
    display: grid;
    gap: 16px;
  }
  .card {
    background: var(--card);
    border: 1px solid #e2e8f0;
    border-radius: 12px;
    padding: 18px 20px;
    box-shadow: 0 1px 3px rgba(15, 23, 42, 0.05);
  }
  .card-title {
    margin: 0 0 12px;
    font-size: 15px;
    font-weight: 700;
    color: var(--navy);
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .badge {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 22px; height: 22px;
    border-radius: 50%;
    background: var(--navy-mid);
    color: #fff;
    font-size: 12px;
    font-weight: 700;
  }
  .dropzone {
    border: 2px dashed var(--border);
    border-radius: 10px;
    padding: 24px 16px;
    text-align: center;
    background: #f8fafc;
    cursor: pointer;
    transition: all 0.15s ease;
  }
  .dropzone.dragover {
    border-color: var(--blue);
    background: #eff6ff;
  }
  .dropzone strong { color: var(--navy-mid); }
  .dropzone .hint { font-size: 12px; color: var(--muted); margin-top: 4px; }
  .file-list {
    margin-top: 10px;
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }
  .chip {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    background: #e2e8f0;
    color: var(--navy);
    border-radius: 999px;
    padding: 4px 10px;
    font-size: 12px;
  }
  .chip.img { background: #e0f2fe; color: #0369a1; }
  .chip button {
    border: none;
    background: none;
    color: #475569;
    cursor: pointer;
    font-weight: 700;
    padding: 0 2px;
  }
  .row { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; }
  .grid2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 12px; }
  label.opt-check {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 8px 14px;
    border: 1px solid var(--border);
    border-radius: 8px;
    cursor: pointer;
    font-size: 13px;
    background: #fff;
  }
  label.opt-check:has(input:checked) {
    border-color: var(--blue);
    background: #eff6ff;
    color: var(--navy);
    font-weight: 600;
  }
  .radio-card {
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 12px 14px;
    cursor: pointer;
    display: block;
    background: #fff;
  }
  .radio-card:has(input:checked) {
    border-color: var(--blue);
    background: #eff6ff;
  }
  .radio-card .r-head { font-weight: 700; font-size: 13.5px; display: flex; align-items: center; gap: 6px; }
  .radio-card .r-desc { font-size: 12px; color: var(--muted); margin-top: 4px; padding-left: 20px; }
  .sub-panel {
    margin-top: 12px;
    padding: 12px 14px;
    border-radius: 8px;
    background: #f8fafc;
    border: 1px solid #e2e8f0;
  }
  .field { display: flex; flex-direction: column; gap: 4px; font-size: 12.5px; }
  .field span { color: var(--muted); font-weight: 600; }
  input[type="text"], select {
    padding: 7px 10px;
    border: 1px solid var(--border);
    border-radius: 6px;
    font-size: 13px;
    font-family: inherit;
    background: #fff;
  }
  .btn-primary {
    background: var(--blue);
    color: #fff;
    border: none;
    border-radius: 8px;
    padding: 12px 24px;
    font-size: 15px;
    font-weight: 700;
    cursor: pointer;
    width: 100%;
  }
  .btn-primary:hover { background: var(--blue-hover); }
  .btn-primary:disabled { background: #94a3b8; cursor: not-allowed; }
  .btn-secondary {
    background: #fff;
    color: var(--navy);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 6px 12px;
    font-size: 12.5px;
    font-weight: 600;
    cursor: pointer;
    text-decoration: none;
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  .btn-secondary:hover { background: #f1f5f9; }
  .status-box {
    margin-top: 12px;
    padding: 12px 14px;
    border-radius: 8px;
    font-size: 13px;
    display: none;
  }
  .status-box.ok { display: block; background: var(--ok-bg); color: var(--ok-fg); border: 1px solid #a7f3d0; }
  .status-box.err { display: block; background: var(--err-bg); color: var(--err-fg); border: 1px solid #fecaca; }
  .dl-list { margin-top: 10px; display: flex; flex-wrap: wrap; gap: 8px; }
  .dl-btn {
    background: var(--navy-mid);
    color: #fff;
    padding: 8px 14px;
    border-radius: 7px;
    text-decoration: none;
    font-size: 13px;
    font-weight: 600;
  }
  .dl-btn:hover { background: var(--blue); }
  .dl-btn.zip { background: #059669; }
  pre.log {
    margin: 10px 0 0;
    padding: 10px;
    background: #0f172a;
    color: #e2e8f0;
    border-radius: 6px;
    font-size: 12px;
    overflow-x: auto;
    white-space: pre-wrap;
  }
  details summary { cursor: pointer; font-size: 12.5px; color: var(--muted); font-weight: 600; }
  .hidden { display: none !important; }
</style>
</head>
<body>
<header>
  <div>
    <h1>Markdown / HTML → HWPX · DOCX · PPTX 오프라인 변환기</h1>
    <p>LaTeX 수식 · 표 · 그림 · 6개 스타일 · 기준 한글파일(.hwpx) 양식 상속 — 100% 로컬 실행</p>
  </div>
  <button class="btn-shutdown" onclick="shutdownServer()">서버 종료</button>
</header>

<main>
  <!-- Step 1: Input Files -->
  <section class="card">
    <h2 class="card-title"><span class="badge">1</span> 변환할 파일 선택 (.md / .html)</h2>
    <div id="docDrop" class="dropzone" onclick="document.getElementById('docInput').click()">
      <div><strong>여기에 .md / .html 파일 또는 폴더 전체를 끌어다 놓거나 클릭하세요</strong></div>
      <div class="hint">문서에 그림이 들어있으면 그림 파일(.png/.jpg)을 함께 끌어다 놓거나 아래 [폴더 전체 선택]을 누르세요.</div>
      <input id="docInput" type="file" multiple accept=".md,.markdown,.html,.htm,.png,.jpg,.jpeg,.webp,.gif,.bmp" class="hidden" />
      <input id="folderInput" type="file" webkitdirectory directory multiple class="hidden" />
    </div>
    <div class="row" style="margin-top: 8px;">
      <button type="button" class="btn-secondary" onclick="document.getElementById('docInput').click()">파일 선택</button>
      <button type="button" class="btn-secondary" onclick="document.getElementById('folderInput').click()">폴더 전체 선택 (그림 포함)</button>
      <button type="button" class="btn-secondary" onclick="clearFiles()" style="margin-left:auto;">목록 비우기</button>
    </div>
    <div id="fileList" class="file-list"></div>

    <details style="margin-top: 12px;">
      <summary>고급: 로컬 파일/폴더 경로 직접 입력 (그림 파일이 여러 하위 폴더에 있을 때)</summary>
      <div class="grid2" style="margin-top: 8px;">
        <label class="field">
          <span>입력 파일 또는 폴더 경로 (선택)</span>
          <input id="localInputPath" type="text" placeholder="예: C:\docs\보고서.md" />
        </label>
        <label class="field">
          <span>결과 저장 폴더 경로 (비우면 브라우저 다운로드)</span>
          <input id="localOutputDir" type="text" placeholder="예: C:\docs\output" />
        </label>
      </div>
    </details>
  </section>

  <!-- Step 2: Output Formats -->
  <section class="card">
    <h2 class="card-title"><span class="badge">2</span> 출력 포맷 선택</h2>
    <div class="row">
      <label class="opt-check"><input type="checkbox" id="fmtHwpx" checked /> HWPX (아래한글)</label>
      <label class="opt-check"><input type="checkbox" id="fmtDocx" /> DOCX (MS Word)</label>
      <label class="opt-check"><input type="checkbox" id="fmtPptx" /> PPTX (PowerPoint)</label>
      <label class="field" style="margin-left: auto; min-width: 180px;">
        <span>HWPX 수식 방식</span>
        <select id="hwpxEqMode">
          <option value="native" selected>한글 네이티브 수식 (편집 가능)</option>
          <option value="image">고해상도 PNG 이미지 수식</option>
        </select>
      </label>
    </div>
  </section>

  <!-- Step 3: Style / Reference Template -->
  <section class="card">
    <h2 class="card-title"><span class="badge">3</span> 한글 스타일 / 기준 양식 선택</h2>
    <div class="grid2">
      <label class="radio-card">
        <div class="r-head"><input type="radio" name="styleMode" value="default" checked onchange="syncStylePanels()" /> 기본 스타일 (style_profile.json)</div>
        <div class="r-desc">맑은 고딕 · 기본 무채색 표 · 번호 기반 제목1/2/3 자동 분류</div>
      </label>
      <label class="radio-card">
        <div class="r-head"><input type="radio" name="styleMode" value="preset" onchange="syncStylePanels()" /> 내장 프리셋 선택</div>
        <div class="r-desc">기술보고서(맑은 고딕) 또는 한국 공문서(휴먼명조·함초롬바탕)</div>
      </label>
      <label class="radio-card">
        <div class="r-head"><input type="radio" name="styleMode" value="template" onchange="syncStylePanels()" /> 기준 한글파일 (.hwpx) 양식 상속</div>
        <div class="r-desc">회사 양식의 여백 · 머리말/꼬리말 · 쪽번호 · 글꼴 · 표 색 그대로 적용</div>
      </label>
      <label class="radio-card">
        <div class="r-head"><input type="radio" name="styleMode" value="custom_json" onchange="syncStylePanels()" /> 사용자 스타일 JSON 업로드</div>
        <div class="r-desc">직접 수정한 나만의 style_profile.json 파일 적용</div>
      </label>
    </div>

    <!-- Panel: Preset selector -->
    <div id="panelPreset" class="sub-panel hidden">
      <label class="field">
        <span>프리셋 선택</span>
        <select id="presetSelect">
          <option value="tech_report">기술보고서 (맑은 고딕 · 표 1. / 그림 1.)</option>
          <option value="official_kr">한국 공문서·보고서 (휴먼명조 + 함초롬바탕 · &lt;표 1&gt; / [그림 1])</option>
        </select>
      </label>
    </div>

    <!-- Panel: Reference .hwpx template -->
    <div id="panelTemplate" class="sub-panel hidden">
      <div id="tplDrop" class="dropzone" style="padding: 16px;" onclick="document.getElementById('tplInput').click()">
        <div id="tplLabel"><strong>기준 한글파일(.hwpx)을 여기에 끌어다 놓거나 클릭하세요</strong></div>
        <div class="hint">기준 파일의 기존 본문만 비우고 머리말·꼬리말·여백·스타일을 유지합니다.</div>
        <input id="tplInput" type="file" accept=".hwpx" class="hidden" />
      </div>
      <div class="row" style="margin-top: 10px;">
        <button type="button" class="btn-secondary" onclick="extractStyleFromTemplate()">기준 파일에서 스타일 JSON 추출 다운로드</button>
        <span id="extractInfo" style="font-size: 12px; color: var(--muted);"></span>
      </div>
    </div>

    <!-- Panel: Custom JSON upload -->
    <div id="panelCustomJson" class="sub-panel hidden">
      <div class="row">
        <input id="customJsonInput" type="file" accept=".json" />
        <span style="font-size: 12px; color: var(--muted);">6개 기본 스타일 + custom_styles JSON 파일</span>
      </div>
    </div>

    <!-- Quick style overrides (for default / preset modes) -->
    <div id="panelQuick" class="sub-panel">
      <div class="grid2" style="grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));">
        <label class="field">
          <span>표 색상 스타일</span>
          <select id="tableTheme">
            <option value="">설정 파일 기본값 유지</option>
            <option value="plain">기본 표 (배경 없음 · 검정 선/글씨)</option>
            <option value="gray">보고서 표 (연회색 헤더 · 검정 글씨)</option>
            <option value="navy">모던 표 (남색 헤더 · 흰색 글씨)</option>
          </select>
        </label>
        <label class="field">
          <span>표 레이블(캡션) 위치</span>
          <select id="tableCapPos">
            <option value="">기본값 (표 위)</option>
            <option value="top">표 위 (top)</option>
            <option value="bottom">표 아래 (bottom)</option>
            <option value="none">표시 안 함 (none)</option>
          </select>
        </label>
        <label class="field">
          <span>그림 레이블(캡션) 위치</span>
          <select id="figureCapPos">
            <option value="">기본값 (그림 아래)</option>
            <option value="bottom">그림 아래 (bottom)</option>
            <option value="top">그림 위 (top)</option>
            <option value="none">표시 안 함 (none)</option>
          </select>
        </label>
      </div>
    </div>
  </section>

  <!-- Step 4: Convert Button & Results -->
  <section class="card">
    <button id="convertBtn" class="btn-primary" onclick="runConvert()">변환 실행</button>
    <div id="statusBox" class="status-box"></div>
  </section>
</main>

<script>
const docFiles = [];
const assetFiles = [];
let templateFile = null;
let customJsonFile = null;

const DOC_EXTS = ['.md', '.markdown', '.html', '.htm'];
const IMG_EXTS = ['.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp', '.svg'];

function extOf(name) {
  const idx = name.lastIndexOf('.');
  return idx >= 0 ? name.slice(idx).toLowerCase() : '';
}

function addFiles(fileList) {
  for (const f of fileList) {
    const ext = extOf(f.name);
    if (DOC_EXTS.includes(ext)) {
      if (!docFiles.some(x => x.name === f.name)) docFiles.push(f);
    } else if (IMG_EXTS.includes(ext)) {
      if (!assetFiles.some(x => x.name === f.name)) assetFiles.push(f);
    }
  }
  renderFileChips();
}

function clearFiles() {
  docFiles.length = 0;
  assetFiles.length = 0;
  renderFileChips();
}

async function traverseEntry(entry, out) {
  if (entry.isFile) {
    await new Promise(resolve => entry.file(f => { out.push(f); resolve(); }, () => resolve()));
  } else if (entry.isDirectory) {
    const reader = entry.createReader();
    const entries = await new Promise(resolve => reader.readEntries(res => resolve(res), () => resolve([])));
    for (const child of entries) await traverseEntry(child, out);
  }
}

function wireDocDropzone() {
  const z = document.getElementById('docDrop');
  z.addEventListener('dragover', e => { e.preventDefault(); z.classList.add('dragover'); });
  z.addEventListener('dragleave', () => z.classList.remove('dragover'));
  z.addEventListener('drop', async e => {
    e.preventDefault();
    z.classList.remove('dragover');
    const items = e.dataTransfer.items;
    if (items && items.length && items[0].webkitGetAsEntry) {
      const collected = [];
      for (const it of items) {
        const entry = it.webkitGetAsEntry();
        if (entry) await traverseEntry(entry, collected);
      }
      if (collected.length) { addFiles(collected); return; }
    }
    if (e.dataTransfer.files.length) addFiles(e.dataTransfer.files);
  });
}

function renderFileChips() {
  const el = document.getElementById('fileList');
  el.innerHTML = '';
  docFiles.forEach((f, idx) => {
    const c = document.createElement('span');
    c.className = 'chip';
    c.innerHTML = `${f.name} <button title="제거" onclick="removeDoc(${idx})">×</button>`;
    el.appendChild(c);
  });
  assetFiles.forEach((f, idx) => {
    const c = document.createElement('span');
    c.className = 'chip img';
    c.innerHTML = `그림: ${f.name} <button title="제거" onclick="removeAsset(${idx})">×</button>`;
    el.appendChild(c);
  });
}
function removeDoc(i) { docFiles.splice(i, 1); renderFileChips(); }
function removeAsset(i) { assetFiles.splice(i, 1); renderFileChips(); }

function wireDropzone(zoneId, onFiles) {
  const z = document.getElementById(zoneId);
  z.addEventListener('dragover', e => { e.preventDefault(); z.classList.add('dragover'); });
  z.addEventListener('dragleave', () => z.classList.remove('dragover'));
  z.addEventListener('drop', e => {
    e.preventDefault();
    z.classList.remove('dragover');
    if (e.dataTransfer.files.length) onFiles(e.dataTransfer.files);
  });
}

wireDocDropzone();
document.getElementById('docInput').addEventListener('change', e => { addFiles(e.target.files); e.target.value = ''; });
document.getElementById('folderInput').addEventListener('change', e => { addFiles(e.target.files); e.target.value = ''; });

wireDropzone('tplDrop', files => {
  const f = Array.from(files).find(x => x.name.toLowerCase().endsWith('.hwpx'));
  if (f) setTemplateFile(f);
});
document.getElementById('tplInput').addEventListener('change', e => {
  if (e.target.files[0]) setTemplateFile(e.target.files[0]);
});
function setTemplateFile(f) {
  templateFile = f;
  document.getElementById('tplLabel').innerHTML = `선택된 기준 양식: <strong>${f.name}</strong> (${(f.size/1024).toFixed(1)} KB)`;
  document.getElementById('extractInfo').textContent = '';
}

document.getElementById('customJsonInput').addEventListener('change', e => {
  customJsonFile = e.target.files[0] || null;
});

function syncStylePanels() {
  const mode = document.querySelector('input[name="styleMode"]:checked').value;
  document.getElementById('panelPreset').classList.toggle('hidden', mode !== 'preset');
  document.getElementById('panelTemplate').classList.toggle('hidden', mode !== 'template');
  document.getElementById('panelCustomJson').classList.toggle('hidden', mode !== 'custom_json');
  document.getElementById('panelQuick').classList.toggle('hidden', mode === 'template' || mode === 'custom_json');
}

function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => {
      const res = String(r.result || '');
      const comma = res.indexOf(',');
      resolve(comma >= 0 ? res.slice(comma + 1) : res);
    };
    r.onerror = reject;
    r.readAsDataURL(file);
  });
}

async function extractStyleFromTemplate() {
  if (!templateFile) { alert('먼저 기준 .hwpx 파일을 선택해 주세요.'); return; }
  const info = document.getElementById('extractInfo');
  info.textContent = '추출 중...';
  try {
    const b64 = await fileToBase64(templateFile);
    const resp = await fetch('/api/extract-style', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ template_hwpx: { name: templateFile.name, data_b64: b64 } })
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) throw new Error(data.error || '추출 실패');

    const blob = new Blob([data.json_text], { type: 'application/json;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = data.filename;
    a.click();
    URL.revokeObjectURL(url);
    const s = data.summary;
    info.textContent = `추출 완료! (제목1: ${s.heading1_font} ${s.heading1_size_pt}pt / 본문: ${s.body_font} ${s.body_size_pt}pt / 좌여백 ${s.margin_left_mm}mm)`;
  } catch (err) {
    info.textContent = '오류: ' + err.message;
  }
}

async function runConvert() {
  const btn = document.getElementById('convertBtn');
  const box = document.getElementById('statusBox');
  box.className = 'status-box';
  box.innerHTML = '';

  const formats = [];
  if (document.getElementById('fmtHwpx').checked) formats.push('hwpx');
  if (document.getElementById('fmtDocx').checked) formats.push('docx');
  if (document.getElementById('fmtPptx').checked) formats.push('pptx');
  if (!formats.length) { showError('최소 1개 이상의 출력 포맷을 선택해 주세요.'); return; }

  const localIn = document.getElementById('localInputPath').value.trim();
  if (!docFiles.length && !localIn) { showError('변환할 .md 또는 .html 파일을 선택해 주세요.'); return; }

  const styleMode = document.querySelector('input[name="styleMode"]:checked').value;
  if (styleMode === 'template' && !templateFile) { showError('기준 한글파일(.hwpx)을 선택해 주세요.'); return; }
  if (styleMode === 'custom_json' && !customJsonFile) { showError('스타일 JSON 파일을 선택해 주세요.'); return; }

  btn.disabled = true;
  btn.textContent = '변환 중...';
  try {
    const docsPayload = [];
    for (const f of docFiles) docsPayload.push({ name: f.name, data_b64: await fileToBase64(f) });
    const assetsPayload = [];
    for (const f of assetFiles) assetsPayload.push({ name: f.name, path: f.webkitRelativePath || f.name, data_b64: await fileToBase64(f) });

    const payload = {
      documents: docsPayload,
      assets: assetsPayload,
      local_input_path: localIn,
      local_output_dir: document.getElementById('localOutputDir').value.trim(),
      formats,
      hwpx_eq_mode: document.getElementById('hwpxEqMode').value,
      style_mode: styleMode,
      preset: document.getElementById('presetSelect').value,
      table_theme: document.getElementById('tableTheme').value,
      table_caption_pos: document.getElementById('tableCapPos').value,
      figure_caption_pos: document.getElementById('figureCapPos').value,
    };
    if (styleMode === 'template' && templateFile) {
      payload.template_hwpx = { name: templateFile.name, data_b64: await fileToBase64(templateFile) };
    }
    if (styleMode === 'custom_json' && customJsonFile) {
      payload.custom_style_json = { name: customJsonFile.name, data_b64: await fileToBase64(customJsonFile) };
    }

    const resp = await fetch('/api/convert', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) throw new Error(data.error || '변환 중 오류가 발생했습니다.');

    let html = `<strong>변환 완료!</strong> (${data.files.length}개 파일 생성)`;
    if (data.output_dir) html += `<div style="margin-top:4px;font-size:12px;">저장 위치: <code>${data.output_dir}</code></div>`;
    if (data.warnings && data.warnings.length) {
      html += `<div style="margin-top:8px;padding:8px 10px;border-radius:6px;background:#fffbeb;border:1px solid #fcd34d;color:#92400e;font-size:12.5px;"><strong>⚠ 주의:</strong><br>${data.warnings.join('<br>')}</div>`;
    }
    html += '<div class="dl-list">';
    for (const f of data.files) {
      const kb = (f.size_bytes / 1024).toFixed(1);
      html += `<a class="dl-btn" href="${f.download_url}" download="${f.name}">⬇ ${f.name} (${kb} KB)</a>`;
    }
    if (data.zip_url) {
      html += `<a class="dl-btn zip" href="${data.zip_url}" download="converted_docs.zip">⬇ 전체 ZIP 다운로드</a>`;
    }
    html += '</div>';
    if (data.logs && data.logs.length) {
      html += `<pre class="log">${data.logs.join('\n')}</pre>`;
    }
    box.className = 'status-box ok';
    box.innerHTML = html;
  } catch (err) {
    showError(err.message || String(err));
  } finally {
    btn.disabled = false;
    btn.textContent = '변환 실행';
  }
}

function showError(msg) {
  const box = document.getElementById('statusBox');
  box.className = 'status-box err';
  box.textContent = '오류: ' + msg;
}

async function shutdownServer() {
  if (!confirm('로컬 변환기 서버를 종료할까요?')) return;
  try { await fetch('/api/shutdown', { method: 'POST' }); } catch (_) {}
  document.body.innerHTML = '<div style="padding:48px;text-align:center;font-family:sans-serif;"><h2>서버가 종료되었습니다.</h2><p>이 브라우저 탭을 닫으셔도 됩니다.</p></div>';
}
</script>
</body>
</html>
"""


class _GuiHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Keep console output clean
        pass

    def _send_json(self, data: dict[str, Any], status: int = HTTPStatus.OK) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path in ("/", "/index.html"):
            body = INDEX_HTML.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/api/health":
            self._send_json({"ok": True, "default_style_exists": DEFAULT_STYLE_JSON.is_file()})
            return

        if path.startswith("/api/download/"):
            parts = path[len("/api/download/"):].split("/", 1)
            if len(parts) == 2:
                job_id, fid = parts
                with _JOBS_LOCK:
                    info = _JOBS.get(job_id)
                    fpath = info["files"].get(fid) if info else None
                if fpath is not None and fpath.is_file():
                    data = fpath.read_bytes()
                    from urllib.parse import quote
                    dl_name = fpath.name
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header(
                        "Content-Disposition",
                        f"attachment; filename=\"output{fpath.suffix}\"; filename*=UTF-8''{quote(dl_name)}",
                    )
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return

        self.send_error(HTTPStatus.NOT_FOUND, "Not Found")

    def do_POST(self) -> None:
        path = urlparse(self.path).path

        if path == "/api/convert":
            try:
                payload = self._read_json_body()
                result = handle_convert_payload(payload)
                self._send_json(result, HTTPStatus.OK)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/extract-style":
            try:
                payload = self._read_json_body()
                result = handle_extract_style_payload(payload)
                self._send_json(result, HTTPStatus.OK)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/shutdown":
            self._send_json({"ok": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return

        self.send_error(HTTPStatus.NOT_FOUND, "Not Found")


def create_server(host: str = "127.0.0.1", port: int = 8765) -> tuple[ThreadingHTTPServer, int]:
    actual_port = _find_free_port(host, port)
    server = ThreadingHTTPServer((host, actual_port), _GuiHandler)
    return server, actual_port


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Launch offline local browser GUI for md_doc_converter.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Preferred port (default: 8765)")
    parser.add_argument("--no-browser", action="store_true", help="Start server without opening browser.")
    args = parser.parse_args(argv)

    server, port = create_server(args.host, args.port)
    url = f"http://{args.host}:{port}"
    print(f"[md_doc_converter GUI] Running offline at {url}")
    print("Press Ctrl+C (or click '서버 종료' in the browser) to stop.")

    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[md_doc_converter GUI] Stopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
