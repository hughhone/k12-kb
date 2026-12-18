#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""segment.py — 把逐页文本切成**知识单元**（一章/一节/一课一个 md），带 frontmatter 元信息。

两种切法（与原项目一致）：
1. 按清单切（推荐）：--manifest book.manifest.json（JSON，或装了 PyYAML 时的 YAML）
2. 按标题自动切：--auto "^第[一二三四五六七八九十百]+[章单元节]"

本版修改（相对原项目）：
  * frontmatter 标准化输出：字符串一律 YAML 双引号，避免书名/标题含冒号、井号等破坏结构；
  * 新增教材元数据字段（可选）：publisher / grade / volume / school_system，并写入 units.json；
  * 修复 ocr_quality：空页/未抽取页也计入质量评估，整单元为空时不再误标 high；
    high=全文字层；low=OCR 页 ≥50% 或 空页/无文字页 ≥50%；其余 medium；
  * 清单校验与中文错误提示（KernelError），不再裸 traceback。

产物：kb/units/<id>.md、kb/_index/units.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

from wb_common import (KernelError, read_text_utf8, run_main, yaml_list,
                       yaml_scalar)

SAFE = re.compile(r"[^\w\u4e00-\u9fff.-]+")
META_FIELDS = ("publisher", "grade", "volume", "school_system")


def load_manifest(path: Path) -> dict:
    if not path.is_file():
        raise KernelError(f"找不到清单文件：{path}", code=2)
    raw = read_text_utf8(path)
    if path.suffix.lower() in (".yaml", ".yml"):
        try:
            import yaml  # type: ignore
        except ImportError as exc:
            raise KernelError("给了 YAML 清单但没装 pyyaml；请改用 JSON 清单，或 pip install pyyaml", code=5) from exc
        try:
            return yaml.safe_load(raw) or {}
        except Exception as exc:
            raise KernelError(f"YAML 清单解析失败：{exc}", code=2) from exc
    try:
        return json.loads(raw)
    except Exception as exc:
        raise KernelError(f"JSON 清单解析失败：{exc}", code=2) from exc


def safe_id(s: str) -> str:
    return SAFE.sub("-", str(s)).strip("-")


def page_range(nums: list[int]) -> str:
    if not nums:
        return ""
    nums = sorted(nums)
    groups, start, prev = [], nums[0], nums[0]
    for n in nums[1:]:
        if n == prev + 1:
            prev = n
            continue
        groups.append((start, prev))
        start = prev = n
    groups.append((start, prev))
    return ",".join(f"{a}" if a == b else f"{a}-{b}" for a, b in groups)


def validate_unit(unit: dict, idx: int) -> None:
    if not isinstance(unit, dict):
        raise KernelError(f"清单第 {idx + 1} 个 unit 不是对象", code=2)
    for key in ("id", "title", "pdf_pages"):
        if not unit.get(key):
            raise KernelError(f"清单第 {idx + 1} 个 unit 缺少必填字段 {key!r}", code=2)
    pp = unit["pdf_pages"]
    if not isinstance(pp, list) or not all(isinstance(x, int) for x in pp):
        raise KernelError(f"unit {unit.get('id')!r} 的 pdf_pages 必须是整数数组（PDF 物理页）", code=2)


def build_unit(book: dict, unit: dict, pages: list[dict], work: Path,
               printed_offset: int | None) -> tuple[str, dict]:
    ids = sorted(set(unit["pdf_pages"]))
    chunks = []
    present = 0
    for p in ids:
        f = work / "_text" / f"p{p:04d}.txt"
        txt = read_text_utf8(f).strip() if f.exists() else ""
        printed = p - printed_offset if printed_offset is not None else p
        if txt:
            present += 1
            chunks.append(f"<!-- p.{printed} (pdf {p}) -->\n{txt}")
    body = "\n\n".join(chunks)
    printed_pages = [p - printed_offset if printed_offset is not None else p for p in ids]
    chars = len(re.sub(r"\s", "", body))
    empty_pages = len(ids) - present
    ocr_pages = sum(1 for p in pages if p["pdf_page"] in ids and p.get("source") == "ocr")
    total = max(len(ids), 1)
    if ocr_pages == 0 and empty_pages == 0:
        quality = "high"
    elif ocr_pages >= total * 0.5 or empty_pages >= total * 0.5:
        quality = "low"
    else:
        quality = "medium"

    fm: dict = {
        "id": unit["id"],
        "title": unit["title"],
        "subject": book.get("subject", ""),
        "book": book.get("title", ""),
    }
    for key in META_FIELDS:
        if book.get(key):
            fm[key] = book[key]
    fm.update({
        "chapter": unit.get("chapter", unit["title"]),
        "source_file": book.get("pdf", ""),
        "pdf_pages": page_range(ids),
        "source_pages": page_range(printed_pages),
        "tags": unit.get("tags", []),
        "ocr_quality": quality,
        "updated": dt.date.today().isoformat(),
    })
    lines = ["---"]
    for k, v in fm.items():
        if isinstance(v, list):
            lines.append(f"{k}: {yaml_list(v)}")
        else:
            lines.append(f"{k}: {yaml_scalar(v)}")
    lines += ["---", "", f"# {unit['title']}", "", body, ""]
    ent = {
        "id": unit["id"], "title": unit["title"], "chapter": fm["chapter"],
        "subject": fm["subject"], "book": fm["book"], "source_file": fm["source_file"],
        "pdf_pages": fm["pdf_pages"], "source_pages": fm["source_pages"],
        "chars": chars, "ocr_quality": quality,
        "ocr_pages": ocr_pages, "empty_pages": empty_pages,
    }
    for key in META_FIELDS:
        ent[key] = fm.get(key, "")
    return "\n".join(lines), ent


def book_of(meta: dict) -> dict:
    return {"title": Path(meta.get("pdf", "")).stem, "pdf": meta.get("pdf", ""),
            "subject": "", "printed_offset": meta.get("printed_offset")}


def emit_unit(book, unit, pages, work, offset, out, index) -> None:
    md, ent = build_unit(book, unit, pages, work, offset)
    name = safe_id(ent["id"]) + ".md"
    (out / "units" / name).write_text(md, encoding="utf-8")
    ent["file"] = f"units/{name}"
    index.append(ent)
    print(f"  ✓ {ent['id']:<28} pdf {ent['pdf_pages']:<10} "
          f"书页 {ent['source_pages']:<10} {ent['chars']:>6} 字  ocr={ent['ocr_quality']}")


def main() -> int:
    ap = argparse.ArgumentParser(description="把逐页文本切成知识单元")
    ap.add_argument("--work", required=True, help="extract.py 的输出目录")
    ap.add_argument("--manifest", default=None)
    ap.add_argument("--auto", default=None, help="自动切分用的标题正则")
    ap.add_argument("--out", required=True, help="知识库输出目录")
    ap.add_argument("--max-pages", type=int, default=None)
    args = ap.parse_args()

    work = Path(args.work)
    if not (work / "pages.json").is_file() or not (work / "meta.json").is_file():
        raise KernelError(f"{work} 里缺少 pages.json/meta.json，请先运行 extract.py", code=2)
    try:
        pages = json.loads(read_text_utf8(work / "pages.json"))
        meta = json.loads(read_text_utf8(work / "meta.json"))
    except Exception as exc:
        raise KernelError(f"读取 extract 输出失败：{exc}", code=2) from exc
    out = Path(args.out)
    (out / "units").mkdir(parents=True, exist_ok=True)
    (out / "_index").mkdir(parents=True, exist_ok=True)

    offset = meta.get("printed_offset")
    index: list[dict] = []

    if args.manifest:
        mf = load_manifest(Path(args.manifest))
        if not isinstance(mf, dict) or not isinstance(mf.get("units"), list):
            raise KernelError("清单格式错误：顶层需为对象且包含 units 数组", code=2)
        book = mf.get("book", {}) or {}
        if book.get("printed_offset") is not None:
            offset = book["printed_offset"]
        for idx, unit in enumerate(mf["units"]):
            validate_unit(unit, idx)
            if args.max_pages:
                unit = dict(unit)
                unit["pdf_pages"] = [p for p in unit["pdf_pages"] if p <= args.max_pages]
                if not unit["pdf_pages"]:
                    continue
            emit_unit(book, unit, pages, work, offset, out, index)
    elif args.auto:
        pat = re.compile(args.auto)
        cur = None
        dropped = 0
        for p in pages:
            if args.max_pages and p["pdf_page"] > args.max_pages:
                break
            f = work / "_text" / f"p{p['pdf_page']:04d}.txt"
            txt = read_text_utf8(f).strip() if f.exists() else ""
            if not txt:
                continue
            first = txt.splitlines()[0].strip()
            if pat.search(first):
                if cur:
                    emit_unit(book_of(meta), cur, pages, work, offset, out, index)
                cur = {"id": f"p{p['pdf_page']}", "title": first[:40],
                       "pdf_pages": [p["pdf_page"]]}
            elif cur:
                cur["pdf_pages"].append(p["pdf_page"])
            else:
                dropped += 1
        if cur:
            emit_unit(book_of(meta), cur, pages, work, offset, out, index)
        if dropped:
            print(f"⚠️ --auto 模式：首个标题命中前的 {dropped} 页未归入任何单元（建议用 --manifest 精确切分）",
                  file=sys.stderr)
    else:
        print("要么给 --manifest，要么给 --auto <标题正则>", file=sys.stderr)
        return 2

    (out / "_index" / "units.json").write_text(
        json.dumps({"book": meta.get("pdf"), "units": index}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    total = sum(u["chars"] for u in index)
    print(f"\n✅ {len(index)} 个知识单元 / {total} 字 → {out}")
    return 0


if __name__ == "__main__":
    sys.exit(run_main(main))
