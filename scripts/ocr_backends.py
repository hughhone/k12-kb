#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ocr_backends.py — 可替换 OCR 后端（新增文件）。

约定：任何后端只需实现 `recognize(image_path) -> str`（返回该页纯文本）。
内置：
  * TesseractOCR — 调用 PATH 中的 tesseract（需 chi_sim 等语言包）
  * CommandOCR   — 执行用户提供的 --ocr-cmd 模板（占位符 {img} {out}，可选 .txt 输出）
  * NoOCR        — 不可用占位；扫描页会被标记为 ocr_pending，不算失败
"""
from __future__ import annotations

import tempfile
from pathlib import Path

from wb_common import KernelError, run_cmd, run_shell, which


class OCRBackend:
    name = "none"
    available = False

    def recognize(self, image: Path) -> str:  # pragma: no cover - 接口定义
        raise NotImplementedError


class NoOCR(OCRBackend):
    name = "none"
    available = False

    def recognize(self, image: Path) -> str:
        return ""


class TesseractOCR(OCRBackend):
    name = "tesseract"

    def __init__(self, lang: str = "chi_sim+eng"):
        self.lang = lang
        self.available = bool(which("tesseract"))

    def recognize(self, image: Path) -> str:
        if not self.available:
            return ""
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "ocr_out"
            r = run_cmd(["tesseract", str(image), str(out), "-l", self.lang])
            if r.returncode != 0:
                return ""
            txt = out.with_suffix(".txt")
            if txt.exists():
                return txt.read_text(encoding="utf-8", errors="replace").strip()
            return ""


class CommandOCR(OCRBackend):
    name = "custom"
    available = True

    def __init__(self, template: str):
        self.template = template

    def recognize(self, image: Path) -> str:
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "ocr_out"
            try:
                cmd = self.template.format(img=str(image), out=str(out))
            except (KeyError, IndexError, ValueError) as exc:
                raise KernelError(
                    "--ocr-cmd 模板只能使用 {img} 与 {out} 两个占位符（花括号需转义）："
                    f"{self.template!r}（{exc}）",
                    code=2,
                ) from exc
            run_shell(cmd)
            # 约定：引擎写 <out>.txt；若用 `> {out}` 重定向则直接写 out
            for cand in (out.with_suffix(".txt"), out):
                if cand.exists() and cand.is_file():
                    text = cand.read_text(encoding="utf-8", errors="replace").strip()
                    if text:
                        return text
            return ""


def build_ocr(mode: str, cmd_template: str | None, lang: str) -> OCRBackend:
    """按 --ocr / --ocr-cmd 选择 OCR 后端。"""
    if mode == "none":
        return NoOCR()
    if cmd_template:
        return CommandOCR(cmd_template)
    tess = TesseractOCR(lang)
    if mode == "tesseract":
        return tess
    # auto
    return tess if tess.available else NoOCR()


def ocr_missing_hint(lang: str = "chi_sim+eng") -> str:
    return (
        "未找到可用 OCR 引擎：扫描页会标记为 ocr_pending（待 OCR），不会当作已识别。\n"
        "  → 方案 A：安装 Tesseract 并勾选 Chinese (Simplified)，确保 tesseract 在 PATH 中，"
        f"重跑本命令即可（语言参数 --ocr-lang {lang}）；\n"
        "  → 方案 B：用 --ocr-cmd \"<你的OCR命令> {img} {out}\" 接入任意写 <out>.txt 的引擎。"
    )
