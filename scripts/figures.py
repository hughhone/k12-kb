#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""figures.py — 把 PDF 里的图抽出来，并和图题（「图12-4-1 ……」）对上，建图索引。

产物（与原项目一致）：
    kb/figures/*.png
    kb/_index/figures.json   [{fig_id, caption, pdf_page, printed_page, unit_id, file, w, h, type}]

本版修改（相对原项目）：
  * 修复图文错配：先取「全部图片列表」与「全部抽出文件」按原始顺序一一配对，再做面积过滤；
    数量不一致时直接报错，拒绝悄悄错配；
  * 支持 PyMuPDF / Poppler 双后端（--backend auto 优先 PyMuPDF）；
  * 图题正则扩展：支持「图1」「图1-2」「图 1－2－3」「表1-1」「Fig. 1」；
  * 缺少依赖/后端异常转为中文错误（退出码 5）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

from pdf_backend import BackendError, open_pdf
from wb_common import KernelError, read_text_utf8, run_main

CAPTION_RE = re.compile(
    r"(?:图|表|Fig(?:ure)?\.?)\s*(\d+(?:\s*[-－—.．]\s*\d+){0,2})",
    re.IGNORECASE,
)
MIN_PX = 60 * 60          # 小于这个面积的图多半是图标/装饰


def find_caption(text: str) -> tuple[str, str]:
    """返回 (图号, 图题整行)。图号形如 图12-4-1 / 图1 / 表1-1 / Fig.1；找不到返回 ('', '')。"""
    for line in text.splitlines():
        m = CAPTION_RE.search(line)
        if m:
            prefix = m.group(0).strip()
            kind = "表" if prefix.startswith("表") else ("Fig." if prefix.lower().startswith("fig") else "图")
            fid = kind + re.sub(r"\s*[-－—.．]\s*", "-", m.group(1))
            return fid, line.strip()[:120]
    return "", ""


def unit_of(units: list[dict], p: int) -> str:
    for u in units:
        rng = u.get("pdf_pages", "")
        for part in str(rng).split(","):
            if "-" in part:
                a, b = part.split("-", 1)
                if a.isdigit() and b.isdigit() and int(a) <= p <= int(b):
                    return u["id"]
            elif part.isdigit() and int(part) == p:
                return u["id"]
    return ""


def main() -> int:
    ap = argparse.ArgumentParser(description="抽取 PDF 插图并建立图索引")
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--kb", required=True)
    ap.add_argument("--min-px", type=int, default=MIN_PX)
    ap.add_argument("--render-scan", action="store_true",
                    help="没有可用内嵌位图的页面，整页渲染成图（扫描件用）")
    ap.add_argument("--render-dpi", type=int, default=150)
    ap.add_argument("--max-pages", type=int, default=None)
    ap.add_argument("--backend", choices=["auto", "pymupdf", "poppler"], default="auto")
    args = ap.parse_args()

    pdf, work, kb = Path(args.pdf), Path(args.work), Path(args.kb)
    if not pdf.is_file():
        raise KernelError(f"找不到 PDF：{pdf}", code=2)
    pages_file = work / "pages.json"
    if not pages_file.is_file():
        raise KernelError(f"{work} 里缺少 pages.json，请先运行 extract.py", code=2)
    pages = json.loads(read_text_utf8(pages_file))
    if args.max_pages:
        pages = [p for p in pages if p["pdf_page"] <= args.max_pages]
    if not pages:
        print("没有可处理的页面", file=sys.stderr)
        return 0
    upath = kb / "_index" / "units.json"
    units = json.loads(read_text_utf8(upath))["units"] if upath.exists() else []

    fig_dir = kb / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)
    index: list[dict] = []

    doc = open_pdf(pdf, args.backend)
    try:
        for pg in pages:
            p = pg["pdf_page"]
            txt_f = work / "_text" / f"p{p:04d}.txt"
            txt = read_text_utf8(txt_f) if txt_f.exists() else ""
            raw = doc.list_images(p)
            cap_id, cap = find_caption(txt)

            kept_any = False
            if raw:
                with tempfile.TemporaryDirectory() as td:
                    files = doc.extract_images(p, Path(td))
                    if len(files) != len(raw):
                        raise BackendError(
                            f"第 {p} 页图片列表有 {len(raw)} 项，但抽取出 {len(files)} 个文件，"
                            "无法可靠配对（拒绝对错误配图建索引）"
                        )
                    n = 0
                    for meta, src in zip(raw, files):
                        if meta["w"] * meta["h"] < args.min_px:
                            continue
                        n += 1
                        kept_any = True
                        ext = src.suffix or ".png"
                        if cap_id and n == 1:
                            fig_id = cap_id
                            name = f"{cap_id}-1{ext}"
                        else:
                            fig_id = f"p{p}-{n}"
                            name = f"p{p}-{n}{ext}"
                        dest = fig_dir / name
                        dest.write_bytes(src.read_bytes())
                        index.append({
                            "fig_id": fig_id, "caption": cap, "pdf_page": p,
                            "printed_page": pg["printed_page"],
                            "unit_id": unit_of(units, p), "file": f"figures/{name}",
                            "w": meta["w"], "h": meta["h"],
                            "type": "embedded",
                        })

            if args.render_scan and not kept_any:
                name = f"page-{p}.png"
                doc.render(p, args.render_dpi, fig_dir / name)
                index.append({
                    "fig_id": cap_id or f"p{p}", "caption": cap, "pdf_page": p,
                    "printed_page": pg["printed_page"], "unit_id": unit_of(units, p),
                    "file": f"figures/{name}", "w": 0, "h": 0, "type": "page_scan",
                })

            if p % 20 == 0 or p == pages[-1]["pdf_page"]:
                print(f"\r  扫页 {p}/{pages[-1]['pdf_page']}　已抽图 {len(index)}", end="", flush=True)
    finally:
        doc.close()
    print()

    (kb / "_index").mkdir(parents=True, exist_ok=True)
    (kb / "_index" / "figures.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    named = sum(1 for f in index if f["fig_id"].startswith(("图", "表", "Fig.")))
    print(f"✅ 图 {len(index)} 张（其中 {named} 张有图号图题）→ {fig_dir}")
    if not index:
        print("   提示：这本书没有可用位图；若是扫描件加 --render-scan，"
              "或干脆不用图（只做文本问答）。")
    return 0


if __name__ == "__main__":
    sys.exit(run_main(main))
