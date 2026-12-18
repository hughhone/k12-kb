#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build.py — 把知识单元切成检索用的 chunk，并生成索引统计。

产物（与原项目兼容，新增若干元数据字段）：
    kb/_index/chunks.jsonl   [{id, unit_id, unit_title, chapter, page, pdf_page, heading, text,
                               subject, book, publisher, grade, volume, school_system,
                               tags, ocr_quality}]
    kb/_index/stats.json     {units, chunks, chars, figures, avg_chunk_chars, ...}

本版修改（相对原项目）：
  * 只索引 _index/units.json 中登记的单元（避免 manifest 删改后陈旧 md 继续进入索引）；
  * 页锚点之前的单元标题行（`# 标题`）不再生成不可校验的 chunk；
  * chunk 携带教材版本元数据（出版社/年级/册次/学制/学科/标签/OCR 质量），供 kb.py 过滤；
  * frontmatter 使用公共解析器（支持带引号标量与 JSON 列表，兼容旧的无引号文件）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from wb_common import KernelError, parse_frontmatter, read_text_utf8, run_main

REQUIRED = ["id", "title", "source_file", "pdf_pages"]
PAGE_MARK = re.compile(r"^<!--\s*p\.(\d+)(?:\s*\(pdf\s*(\d+)\))?\s*-->\s*$")
META_KEYS = ("subject", "book", "publisher", "grade", "volume", "school_system")


def split_pages(body: str) -> list[tuple[int, int | None, str]]:
    """按 <!-- p.N (pdf M) --> 切页，返回 [(printed, pdf, text)]（printed=0 表示锚点前内容）。"""
    out, cur_p, cur_pdf, buf = [], 0, None, []
    for line in body.splitlines():
        m = PAGE_MARK.match(line.strip())
        if m:
            if buf and any(x.strip() for x in buf):
                out.append((cur_p, cur_pdf, "\n".join(buf).strip()))
            cur_p = int(m.group(1))
            cur_pdf = int(m.group(2)) if m.group(2) else None
            buf = []
        else:
            buf.append(line)
    if buf and any(x.strip() for x in buf):
        out.append((cur_p, cur_pdf, "\n".join(buf).strip()))
    return out


def chunk_page(text: str, target: int) -> list[str]:
    """按段落聚合成 ~target 字的块，不切碎句子。"""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks, buf, n = [], [], 0
    for p in paras:
        if len(p) > target * 2:
            sents = re.split(r"(?<=[。！？；])", p)
            for s in sents:
                s = s.strip()
                if not s:
                    continue
                if n + len(s) > target and buf:
                    chunks.append("".join(buf))
                    buf, n = [], 0
                buf.append(s)
                n += len(s)
            continue
        if n + len(p) > target and buf:
            chunks.append("\n".join(buf))
            buf, n = [], 0
        buf.append(p)
        n += len(p)
    if buf:
        chunks.append("\n".join(buf))
    return chunks


def registered_units(kb: Path):
    """返回 (允许的文件名集合, 允许的 id 集合) 或 (None, None) 表示未登记信息。"""
    p = kb / "_index" / "units.json"
    if not p.exists():
        return None, None
    try:
        data = json.loads(read_text_utf8(p))
        units = data.get("units", [])
    except Exception as exc:
        raise KernelError(f"读取 {p} 失败：{exc}", code=2) from exc
    files = {Path(u["file"]).name for u in units if u.get("file")}
    ids = {u["id"] for u in units if u.get("id")}
    return files, ids


def main() -> int:
    ap = argparse.ArgumentParser(description="生成检索 chunk 索引")
    ap.add_argument("--kb", required=True)
    ap.add_argument("--chunk-chars", type=int, default=420)
    ap.add_argument("--verify", action="store_true")
    args = ap.parse_args()

    kb = Path(args.kb)
    unit_dir = kb / "units"
    if not unit_dir.is_dir():
        print(f"{unit_dir} 不存在，先跑 segment.py", file=sys.stderr)
        return 2
    files_all = sorted(unit_dir.glob("*.md"))
    if not files_all:
        print(f"{unit_dir} 里没有 .md，先跑 segment.py", file=sys.stderr)
        return 2

    allow_files, allow_ids = registered_units(kb)
    if allow_files is not None:
        files = [f for f in files_all if f.name in allow_files or f.stem in allow_ids]
        stale = [f.name for f in files_all if f not in set(files)]
        if stale:
            print(f"⚠️ 忽略未在 units.json 登记的陈旧单元 {len(stale)} 个："
                  + "、".join(stale[:5]) + ("…" if len(stale) > 5 else ""), file=sys.stderr)
    else:
        files = files_all
        stale = []
    if not files:
        print(f"{unit_dir} 中没有已登记的知识单元（检查 _index/units.json 或先跑 segment.py）",
              file=sys.stderr)
        return 2

    chunks, bad, total_chars = [], [], 0
    for f in files:
        fm, body = parse_frontmatter(read_text_utf8(f))
        missing = [k for k in REQUIRED if not fm.get(k)]
        if missing:
            bad.append((f.name, missing))
            if args.verify:
                continue
        uid = fm.get("id") or f.stem
        title = fm.get("title", uid)
        chapter = fm.get("chapter", "")
        base = {k: fm.get(k, "") for k in META_KEYS}
        tags = fm.get("tags", [])
        if not isinstance(tags, list):
            tags = [tags] if tags else []
        ocr_quality = fm.get("ocr_quality", "")
        pages = split_pages(body)
        for printed, pdf, txt in pages:
            if printed <= 0:
                continue  # 跳过首个页锚点前的单元标题/空行，不再生成不可 verify 的 chunk
            total_chars += len(re.sub(r"\s", "", txt))
            for i, ch in enumerate(chunk_page(txt, args.chunk_chars)):
                chunks.append({
                    "id": f"{uid}#p{printed}#{i}",
                    "unit_id": uid,
                    "unit_title": title,
                    "chapter": chapter,
                    "page": printed,
                    "pdf_page": pdf,
                    "heading": title,
                    "text": ch,
                    **base,
                    "tags": tags,
                    "ocr_quality": ocr_quality,
                })

    (kb / "_index").mkdir(parents=True, exist_ok=True)
    with (kb / "_index" / "chunks.jsonl").open("w", encoding="utf-8") as fh:
        for c in chunks:
            fh.write(json.dumps(c, ensure_ascii=False) + "\n")

    figs = 0
    fj = kb / "_index" / "figures.json"
    if fj.exists():
        try:
            figs = len(json.loads(read_text_utf8(fj)))
        except Exception:
            figs = 0
    units = json.loads(read_text_utf8(kb / "_index" / "units.json"))["units"] \
        if (kb / "_index" / "units.json").exists() else []

    stats = {
        "units": len(files),
        "chunks": len(chunks),
        "chars": total_chars,
        "avg_chunk_chars": round(total_chars / max(len(chunks), 1)),
        "figures": figs,
        "books": sorted({u.get("book") for u in units if u.get("book")}),
        "bad_frontmatter": [{"file": n, "missing": m} for n, m in bad],
        "stale_ignored": stale,
    }
    (kb / "_index" / "stats.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(stats, ensure_ascii=False, indent=2))

    if bad:
        print(f"\n⚠️ {len(bad)} 个单元 frontmatter 缺必填字段 {REQUIRED}：", file=sys.stderr)
        for n, m in bad[:5]:
            print(f"   {n}: 缺 {m}", file=sys.stderr)
        return 3 if args.verify else 0
    print(f"\n✅ 索引完成：{len(chunks)} 个 chunk / {len(files)} 个单元")
    return 0


if __name__ == "__main__":
    sys.exit(run_main(main))
