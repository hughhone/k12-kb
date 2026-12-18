#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""extract.py — 把 PDF 逐页抽成文本（有文字层就直取，没有就 OCR），并建立页码映射。

输出契约与原项目完全一致：
    <out>/
      _text/p0001.txt ...        # 每页一个文本文件（页码按 PDF 物理页）
      pages.json                 # [{pdf_page, printed_page, chars, source, ocr_pending?}]
      meta.json                  # 页数、书名、是否扫描件、OCR 引擎、后端等

本版修改（相对原项目）：
  * 新增 PyMuPDF 后端（--backend auto 优先 PyMuPDF，不必安装 Poppler）；
  * 修复 Windows 编码（子进程强制 UTF-8 解码）与 --ocr-cmd 反斜杠路径被 shlex 破坏的问题；
  * OCR 抽成可替换后端（ocr_backends.py）；缺少 OCR 引擎时扫描页标记 ocr_pending 并友好提示；
  * 外部命令缺失/超时给出中文错误与退出码 5，不再 traceback；
  * 缓存带 PDF 大小/mtime/后端/OCR 配置指纹，PDF 或参数变化时自动失效。

退出码：0 成功；2 参数/文件问题；4 没有可抽取文字（纯扫描件待 OCR）；5 依赖/后端错误。
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from ocr_backends import build_ocr, ocr_missing_hint
from pdf_backend import open_pdf
from wb_common import read_text_utf8, run_main

MIN_CHARS = 40          # 一页有效文本少于此值，视为"没有文字层"
OCR_DPI = 250


def ocr_page(doc, page: int, ocr) -> str:
    """渲染单页灰度图并交给 OCR 后端。"""
    with tempfile.TemporaryDirectory() as td:
        img = Path(td) / "page.png"
        doc.render(page, OCR_DPI, img, gray=True)
        return ocr.recognize(img)


def cache_matches(prev: dict, args, backend_name: str, ocr, pdf: Path) -> bool:
    if not isinstance(prev, dict):
        return False
    expect = {
        "pdf": str(pdf.resolve()),
        "pdf_size": pdf.stat().st_size,
        "pdf_mtime_ns": pdf.stat().st_mtime_ns,
        "backend": backend_name,
        "ocr_mode": args.ocr,
        "ocr_engine": ocr.name,
        "ocr_available": bool(ocr.available),
        "ocr_cmd": args.ocr_cmd or "",
        "ocr_lang": args.ocr_lang if args.ocr != "none" else "",
        "printed_offset": args.printed_offset,
        "max_pages": args.max_pages,
    }
    for k, v in expect.items():
        if prev.get(k) != v:
            return False
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description="PDF 逐页抽取文本（PyMuPDF / Poppler 双后端）")
    ap.add_argument("pdf")
    ap.add_argument("--out", required=True, help="工作目录（会生成 _text/ pages.json meta.json）")
    ap.add_argument("--ocr", choices=["auto", "tesseract", "none"], default="auto")
    ap.add_argument("--ocr-cmd", default=None, help="自定义 OCR 命令模板，占位符 {img} {out}")
    ap.add_argument("--ocr-lang", default="chi_sim+eng")
    ap.add_argument("--printed-offset", type=int, default=None,
                    help="书上页码 = PDF页 - offset；不填则 printed_page = pdf_page")
    ap.add_argument("--max-pages", type=int, default=None, help="只处理前 N 页（试跑用）")
    ap.add_argument("--force", action="store_true", help="已存在的页也重新抽取")
    ap.add_argument("--backend", choices=["auto", "pymupdf", "poppler"], default="auto",
                    help="PDF 处理后端：auto 优先 PyMuPDF，其次 Poppler")
    args = ap.parse_args()

    pdf = Path(args.pdf)
    if not pdf.is_file():
        print(f"找不到 PDF：{pdf}", file=sys.stderr)
        return 2
    out = Path(args.out)
    text_dir = out / "_text"
    text_dir.mkdir(parents=True, exist_ok=True)

    ocr = build_ocr(args.ocr, args.ocr_cmd, args.ocr_lang)
    doc = open_pdf(pdf, args.backend)
    try:
        total = doc.page_count()
    except Exception:
        doc.close()
        raise
    if args.max_pages:
        total = min(total, args.max_pages)
    print(f"PDF：{pdf.name}　页数：{total}　后端：{doc.name}　OCR：{ocr.name}"
          + ("（可用）" if ocr.available else "（不可用）"))

    if args.ocr != "none" and not ocr.available:
        print(f"⚠️ {ocr_missing_hint(args.ocr_lang)}", file=sys.stderr)

    # ---------- 缓存指纹 ----------
    prev_meta: dict = {}
    prev_pages: dict[int, dict] = {}
    meta_path = out / "meta.json"
    pages_path = out / "pages.json"
    cache_ok = False
    if not args.force and meta_path.exists() and pages_path.exists():
        try:
            prev_meta = json.loads(read_text_utf8(meta_path))
            prev_list = json.loads(read_text_utf8(pages_path))
            prev_pages = {int(p["pdf_page"]): p for p in prev_list if "pdf_page" in p}
            cache_ok = cache_matches(prev_meta, args, doc.name, ocr, pdf)
        except Exception:
            cache_ok = False
    if args.force:
        print("  --force：忽略缓存，重新抽取全部页面")

    pages: list[dict] = []
    n_text = n_ocr = n_empty = n_pending = 0
    pending_pages: list[int] = []

    for p in range(1, total + 1):
        f = text_dir / f"p{p:04d}.txt"
        pending = False
        cached = False
        if cache_ok and f.exists() and p in prev_pages:
            txt = read_text_utf8(f)
            prev_src = prev_pages[p].get("source", "text")
            src = prev_src if prev_src in ("text", "ocr") else "text"
            pending = bool(prev_pages[p].get("ocr_pending")) and not ocr.available
            cached = True
        else:
            txt = doc.text(p)
            src = "text"
            if len(txt) < MIN_CHARS and args.ocr != "none":
                if ocr.available:
                    ocr_txt = ocr_page(doc, p, ocr)
                    if len(ocr_txt) > len(txt):
                        txt, src = ocr_txt, "ocr"
                else:
                    pending = True
            f.write_text(txt, encoding="utf-8")

        if src == "ocr":
            n_ocr += 1
        elif len(txt) >= MIN_CHARS:
            n_text += 1
        else:
            n_empty += 1
        if pending:
            n_pending += 1
            pending_pages.append(p)

        printed = p - args.printed_offset if args.printed_offset is not None else p
        entry = {"pdf_page": p, "printed_page": printed, "chars": len(txt), "source": src}
        if cached:
            entry["cached"] = True
        if pending:
            entry["ocr_pending"] = True
        pages.append(entry)
        if p % 20 == 0 or p == total:
            print(f"\r  抽页 {p}/{total}  文字 {n_text} / OCR {n_ocr} / 空 {n_empty}"
                  + (f" / 待OCR {n_pending}" if n_pending else ""), end="", flush=True)
    print()
    doc.close()

    meta = {
        "pdf": str(pdf.resolve()),
        "pdf_size": pdf.stat().st_size,
        "pdf_mtime_ns": pdf.stat().st_mtime_ns,
        "pages": total,
        "backend": doc.name,
        "ocr_mode": args.ocr,
        "ocr_engine": ocr.name,
        "ocr_available": bool(ocr.available),
        "ocr_cmd": args.ocr_cmd or "",
        "ocr_lang": args.ocr_lang if args.ocr != "none" else "",
        "ocr_dpi": OCR_DPI,
        "printed_offset": args.printed_offset,
        "max_pages": args.max_pages,
        "scanned": n_text == 0 and n_ocr > 0,
        "counts": {"text": n_text, "ocr": n_ocr, "empty": n_empty, "pending_ocr": n_pending},
        "ocr_pending_pages": pending_pages,
    }
    pages_path.write_text(json.dumps(pages, ensure_ascii=False, indent=1), encoding="utf-8")
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(meta, ensure_ascii=False, indent=2))

    if n_text == 0 and n_ocr == 0:
        if n_pending > 0:
            print(
                f"✗ 没有抽到文字：{n_pending} 页待 OCR（已标记 ocr_pending: true）。\n"
                + "  " + ocr_missing_hint(args.ocr_lang).replace("\n", "\n  "),
                file=sys.stderr,
            )
        else:
            print(
                "✗ 一页文字都没抽到：PDF 可能是纯扫描件/空文件/加密文件，且当前未启用 OCR。\n"
                "  → 去掉 --ocr none，或安装 Tesseract / 用 --ocr-cmd 指定 OCR 引擎后重跑。",
                file=sys.stderr,
            )
        return 4
    return 0


if __name__ == "__main__":
    sys.exit(run_main(main))
