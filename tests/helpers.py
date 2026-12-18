# -*- coding: utf-8 -*-
"""测试公共工具：全部使用本地合成 PDF / 合成知识库，不使用任何真实教材。"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
PY = sys.executable
sys.path.insert(0, str(SCRIPTS))


def env(extra: dict | None = None) -> dict:
    e = os.environ.copy()
    e["PYTHONUTF8"] = "1"
    e["PYTHONIOENCODING"] = "utf-8"
    e["PYTHONDONTWRITEBYTECODE"] = "1"
    if extra:
        e.update(extra)
    return e


def run_script(name: str, args: list, cwd: Path | None = None,
               env_extra: dict | None = None, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(
        [PY, "-B", str(SCRIPTS / name), *[str(a) for a in args]],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=str(cwd) if cwd else None, env=env(env_extra), timeout=timeout,
    )


def sandbox() -> Path:
    return Path(tempfile.mkdtemp(prefix="k12kb_test_"))


def make_text_pdf(path: Path, pages_text: list[str], fontsize: int = 11) -> Path:
    import pymupdf
    doc = pymupdf.open()
    for txt in pages_text:
        page = doc.new_page(width=595, height=842)
        y = 70
        for line in txt.split("\n"):
            page.insert_text((50, y), line, fontname="china-s", fontsize=fontsize)
            y += 20
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    doc.close()
    return path


def make_image_only_pdf(path: Path, n_pages: int = 1) -> Path:
    import pymupdf
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 400, 300), False)
    pix.clear_with(200)
    doc = pymupdf.open()
    for _ in range(n_pages):
        page = doc.new_page(width=595, height=842)
        page.insert_image(pymupdf.Rect(40, 40, 555, 800), pixmap=pix)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    doc.close()
    return path


def make_mixed_images_pdf(path: Path) -> Path:
    """一页内先放 40x40 小图标，再放 320x240 大图；用于验证图文配对不错位。"""
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    small = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40), False)
    small.clear_with(50)
    big = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 320, 240), False)
    big.clear_with(120)
    page.insert_image(pymupdf.Rect(20, 20, 60, 60), pixmap=small)
    page.insert_image(pymupdf.Rect(80, 80, 400, 320), pixmap=big)
    page.insert_text((50, 360),
                     "图1-2 长方体示意图：图中标注了长、宽、高三个方向的数据，请同学们观察后完成填空并交流。",
                     fontname="china-s", fontsize=11)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    doc.close()
    return path


PAGES_TEXT = {
    1: "第一单元 小数乘法\n小数乘整数的计算方法：先按整数乘法算出积，再看因数中一共有几位小数，就从积的右边起数出几位，点上小数点。",
    2: "第一单元 小数乘法\n小数乘小数的计算方法：先按整数乘法算出积，再看因数中一共有几位小数，就从积的右边起数出几位，点上小数点。",
    3: "第二单元 小数除法\n除数是小数的除法，先移动除数的小数点，使它变成整数；除数的小数点向右移动几位，被除数的小数点也向右移动几位。",
}


def write_work(base: Path, texts: dict[int, str] | None = None,
               pdf_name: str = "数学五上.pdf", printed_offset: int | None = None) -> Path:
    texts = texts if texts is not None else PAGES_TEXT
    work = base / "work"
    (work / "_text").mkdir(parents=True, exist_ok=True)
    pages = []
    for p, t in sorted(texts.items()):
        (work / "_text" / f"p{p:04d}.txt").write_text(t, encoding="utf-8")
        printed = p - printed_offset if printed_offset is not None else p
        pages.append({"pdf_page": p, "printed_page": printed, "chars": len(t), "source": "text"})
    (work / "pages.json").write_text(json.dumps(pages, ensure_ascii=False), encoding="utf-8")
    (work / "meta.json").write_text(json.dumps({
        "pdf": str(base / "教材" / pdf_name), "pages": len(pages),
        "printed_offset": printed_offset, "backend": "pymupdf",
        "ocr_mode": "none", "ocr_engine": "none", "ocr_available": False,
        "counts": {"text": len(pages), "ocr": 0, "empty": 0, "pending_ocr": 0},
    }, ensure_ascii=False), encoding="utf-8")
    return work


def make_manifest(base: Path, pdf: Path, *, volume: str = "上册", subject: str = "数学",
                  publisher: str = "上海教育出版社", grade: str = "五年级",
                  school_system: str = "五四学制",
                  units: list[dict] | None = None) -> Path:
    units = units or [
        {"id": "沪教数学五上-第一单元", "title": "第一单元 小数乘法", "chapter": "第一单元",
         "pdf_pages": [1, 2], "tags": ["小数", "乘法"]},
        {"id": "沪教数学五上-第二单元", "title": "第二单元 小数除法", "chapter": "第二单元",
         "pdf_pages": [3], "tags": ["小数", "除法"]},
    ]
    manifest = {
        "book": {
            "id": "demo-math-5a", "title": "示例数学 五年级上册（沪教版）",
            "subject": subject, "publisher": publisher, "grade": grade,
            "volume": volume, "school_system": school_system,
            "pdf": str(pdf), "printed_offset": 0,
        },
        "units": units,
    }
    p = base / "manifest.json"
    p.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return p


def make_kb(base: Path, *, with_pdf: bool = True) -> SimpleNamespace:
    """用合成文本建一个 2 单元知识库（走真实 segment.py / build.py 子进程）。"""
    pdf = base / "教材" / "数学五上.pdf"
    if with_pdf:
        make_text_pdf(pdf, [PAGES_TEXT[1], PAGES_TEXT[2], PAGES_TEXT[3]])
    work = write_work(base)
    manifest = make_manifest(base, pdf)
    kb = base / "知识库" / "数学五上"
    r = run_script("segment.py", ["--work", work, "--manifest", manifest, "--out", kb])
    assert r.returncode == 0, r.stderr
    r = run_script("build.py", ["--kb", kb, "--verify"])
    assert r.returncode == 0, r.stderr
    return SimpleNamespace(base=base, work=work, manifest=manifest, kb=kb, pdf=pdf)


def write_draft(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


def cleanup(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)
