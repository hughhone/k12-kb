#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pdf_backend.py — PDF 处理后端抽象（新增文件）。

同一套接口支持两种后端，输出契约完全一致：
  * pymupdf  — WorkBuddy 自带 PyMuPDF（推荐；无需安装 Poppler）
  * poppler  — 原项目使用的 pdfinfo/pdftotext/pdftoppm/pdfimages 命令行工具

接口：
  open_pdf(path, backend="auto") -> PdfDoc
  PdfDoc.page_count() -> int
  PdfDoc.text(page: int) -> str                 # 1-based，UTF-8 文本
  PdfDoc.render(page, dpi, out_file, gray=False) -> Path   # 写 PNG
  PdfDoc.list_images(page) -> list[dict]        # 顺序与 extract_images 一一对应
  PdfDoc.extract_images(page, out_dir) -> list[Path]
  PdfDoc.close()
"""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from wb_common import KernelError, require_tool, run_cmd, which


class BackendError(KernelError):
    """PDF 后端/外部工具相关错误（默认退出码 5）。"""

    def __init__(self, message: str, code: int = 5):
        super().__init__(message, code)


PYMUPDF_HINT = "WorkBuddy 自带 Python 通常已装 pymupdf；也可在终端执行 pip install pymupdf"
POPPLER_HINT = (
    "Windows 可下载 poppler-windows 发行包，把其中 bin\\ 加入 PATH，然后重新打开终端；"
    "或改用 --backend pymupdf"
)
POPPLER_TOOLS = ("pdfinfo", "pdftotext", "pdftoppm", "pdfimages")


def _import_pymupdf():
    try:
        import pymupdf  # type: ignore
        return pymupdf
    except Exception:
        try:
            import fitz as pymupdf  # type: ignore
            return pymupdf
        except Exception:
            return None


def pymupdf_available() -> bool:
    return _import_pymupdf() is not None


def poppler_available() -> bool:
    return all(which(t) for t in POPPLER_TOOLS)


def resolve_backend(preferred: str = "auto") -> str:
    if preferred not in ("auto", "pymupdf", "poppler"):
        raise BackendError(f"未知 PDF 后端：{preferred!r}（可选 auto/pymupdf/poppler）", code=2)
    if preferred == "pymupdf":
        if not pymupdf_available():
            raise BackendError(f"PyMuPDF 不可用。{PYMUPDF_HINT}", code=5)
        return "pymupdf"
    if preferred == "poppler":
        missing = [t for t in POPPLER_TOOLS if not which(t)]
        if len(missing) == len(POPPLER_TOOLS):
            raise BackendError(
                f"Poppler 未安装（缺少 {', '.join(missing)}）。{POPPLER_HINT}", code=5
            )
        # 部分安装时允许继续：具体子命令（pdftoppm/pdfimages 等）在调用处再 require_tool 给出精确提示
        return "poppler"
    # auto：优先 PyMuPDF（WorkBuddy 自带），否则 Poppler
    if pymupdf_available():
        return "pymupdf"
    if poppler_available():
        return "poppler"
    raise BackendError(
        "没有可用的 PDF 后端：PyMuPDF 不可导入，且 Poppler（pdfinfo/pdftotext/pdftoppm/pdfimages）不在 PATH。\n"
        f"  → 方案 A：{PYMUPDF_HINT}\n  → 方案 B：{POPPLER_HINT}",
        code=5,
    )


# ---------- Poppler 输出解析（纯函数，便于单元测试） ----------

def parse_pdfinfo_pages(stdout: str) -> int | None:
    for line in stdout.splitlines():
        if line.startswith("Pages:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                return int(parts[1])
    return None


def parse_pdfimages_list(stdout: str) -> list[dict]:
    """解析 `pdfimages -list` 输出，按输出顺序返回全部图片条目（含小图标，不在此过滤）。"""
    out: list[dict] = []
    for line in stdout.splitlines():
        parts = line.split()
        if len(parts) < 5 or not parts[0].isdigit() or not parts[1].isdigit():
            continue
        try:
            w, h = int(parts[3]), int(parts[4])
        except ValueError:
            continue
        out.append({
            "page": int(parts[0]),
            "num": int(parts[1]),
            "type": parts[2],
            "w": w,
            "h": h,
        })
    return out


# ---------- Poppler 后端 ----------

class PopplerDoc:
    name = "poppler"

    def __init__(self, pdf: Path):
        self.pdf = Path(pdf)
        if not self.pdf.is_file():
            raise BackendError(f"找不到 PDF：{self.pdf}", code=2)

    def page_count(self) -> int:
        require_tool("pdfinfo", POPPLER_HINT)
        r = run_cmd(["pdfinfo", str(self.pdf)])
        if r.returncode != 0:
            raise BackendError(f"pdfinfo 读取失败（exit {r.returncode}）：{r.stderr.strip()[:200]}")
        n = parse_pdfinfo_pages(r.stdout)
        if n is None:
            raise BackendError(f"pdfinfo 输出里没有 Pages 字段：{r.stdout[:120]!r}")
        return n

    def text(self, page: int) -> str:
        require_tool("pdftotext", POPPLER_HINT)
        r = run_cmd(["pdftotext", "-layout", "-f", str(page), "-l", str(page), str(self.pdf), "-"])
        if r.returncode != 0:
            raise BackendError(f"pdftotext 抽取第 {page} 页失败（exit {r.returncode}）：{r.stderr.strip()[:200]}")
        return (r.stdout or "").replace("\x0c", "").strip()

    def render(self, page: int, dpi: int, out_file: Path, gray: bool = False) -> Path:
        require_tool("pdftoppm", POPPLER_HINT)
        out_file = Path(out_file)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as td:
            pref = str(Path(td) / "page")
            cmd = ["pdftoppm", "-r", str(dpi), "-png"]
            if gray:
                cmd.append("-gray")
            cmd += ["-f", str(page), "-l", str(page), str(self.pdf), pref]
            r = run_cmd(cmd)
            if r.returncode != 0:
                raise BackendError(f"pdftoppm 渲染第 {page} 页失败（exit {r.returncode}）：{r.stderr.strip()[:200]}")
            got = sorted(Path(td).glob("page*.png"))
            if not got:
                raise BackendError(f"pdftoppm 没有生成第 {page} 页图片")
            shutil.copyfile(got[0], out_file)
        return out_file

    def list_images(self, page: int) -> list[dict]:
        require_tool("pdfimages", POPPLER_HINT)
        r = run_cmd(["pdfimages", "-list", "-f", str(page), "-l", str(page), str(self.pdf)])
        if r.returncode != 0:
            raise BackendError(f"pdfimages -list 第 {page} 页失败（exit {r.returncode}）：{r.stderr.strip()[:200]}")
        return parse_pdfimages_list(r.stdout)

    def extract_images(self, page: int, out_dir: Path) -> list[Path]:
        require_tool("pdfimages", POPPLER_HINT)
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        pref = str(out_dir / "img")
        r = run_cmd(["pdfimages", "-png", "-f", str(page), "-l", str(page), str(self.pdf), pref])
        if r.returncode != 0:
            raise BackendError(f"pdfimages 抽取第 {page} 页失败（exit {r.returncode}）：{r.stderr.strip()[:200]}")
        return sorted(out_dir.glob("img-*.png"))

    def close(self) -> None:
        return None


# ---------- PyMuPDF 后端 ----------

class PyMuPDFDoc:
    name = "pymupdf"

    def __init__(self, pdf: Path):
        self.pdf = Path(pdf)
        if not self.pdf.is_file():
            raise BackendError(f"找不到 PDF：{self.pdf}", code=2)
        pm = _import_pymupdf()
        if pm is None:
            raise BackendError(f"PyMuPDF 不可用。{PYMUPDF_HINT}")
        self._pm = pm
        try:
            self.doc = pm.open(str(self.pdf))
        except Exception as exc:
            raise BackendError(f"PyMuPDF 打开 PDF 失败：{self.pdf}（{exc}）") from exc
        if getattr(self.doc, "needs_pass", 0):
            self.doc.close()
            raise BackendError(f"PDF 已加密，需要先解密：{self.pdf}")

    def page_count(self) -> int:
        return int(self.doc.page_count)

    def _page(self, page: int):
        if page < 1 or page > self.doc.page_count:
            raise BackendError(f"页码越界：{page}（共 {self.doc.page_count} 页）", code=2)
        return self.doc[page - 1]

    def text(self, page: int) -> str:
        try:
            return self._page(page).get_text("text", sort=True).replace("\x0c", "").strip()
        except BackendError:
            raise
        except Exception as exc:
            raise BackendError(f"PyMuPDF 抽取第 {page} 页失败：{exc}") from exc

    def render(self, page: int, dpi: int, out_file: Path, gray: bool = False) -> Path:
        pm = self._pm
        out_file = Path(out_file)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        cs = pm.csGRAY if gray else pm.csRGB
        try:
            pix = self._page(page).get_pixmap(dpi=dpi, colorspace=cs, alpha=False)
            pix.save(str(out_file))
        except BackendError:
            raise
        except Exception as exc:
            raise BackendError(f"PyMuPDF 渲染第 {page} 页失败：{exc}") from exc
        return out_file

    def list_images(self, page: int) -> list[dict]:
        pg = self._page(page)
        out: list[dict] = []
        try:
            infos = pg.get_images(full=True)
        except Exception as exc:
            raise BackendError(f"PyMuPDF 读取第 {page} 页图片列表失败：{exc}") from exc
        for i, info in enumerate(infos):
            xref, smask = info[0], info[1]
            w, h = int(info[2]), int(info[3])
            out.append({"page": page, "num": i, "type": "image", "w": w, "h": h,
                        "xref": xref, "smask": smask})
        return out

    def extract_images(self, page: int, out_dir: Path) -> list[Path]:
        pm = self._pm
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        files: list[Path] = []
        for i, info in enumerate(self.list_images(page)):
            xref, smask = info["xref"], info["smask"]
            dest = out_dir / f"img-{i:03d}.png"
            try:
                pix = pm.Pixmap(self.doc, xref)
                if pix.colorspace is not None and pix.colorspace.n not in (1, 3):
                    pix = pm.Pixmap(pm.csRGB, pix)
                if smask:
                    try:
                        pix = pm.Pixmap(pix, pm.Pixmap(self.doc, smask))
                    except Exception:
                        pass
                pix.save(str(dest))
            except Exception as exc:
                raise BackendError(f"PyMuPDF 抽取第 {page} 页第 {i + 1} 张图失败：{exc}") from exc
            files.append(dest)
        return files

    def close(self) -> None:
        try:
            self.doc.close()
        except Exception:
            pass


def open_pdf(pdf: Path, backend: str = "auto"):
    kind = resolve_backend(backend)
    if kind == "pymupdf":
        return PyMuPDFDoc(pdf)
    return PopplerDoc(pdf)
