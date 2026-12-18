# -*- coding: utf-8 -*-
"""P0-2 / P0-6：extract.py 的 PyMuPDF 后端、Windows 编码与路径、缓存失效、缺依赖友好提示。"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402
from helpers import ROOT, run_script  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))


class ExtractTest(unittest.TestCase):
    def setUp(self):
        self.base = helpers.sandbox()

    def tearDown(self):
        helpers.cleanup(self.base)

    def test_pymupdf_extract_contract_chinese(self):
        pdf = helpers.make_text_pdf(self.base / "教材" / "数学五上.pdf", [
            helpers.PAGES_TEXT[1], helpers.PAGES_TEXT[2], helpers.PAGES_TEXT[3]])
        out = self.base / "work"
        r = run_script("extract.py", [pdf, "--out", out, "--ocr", "none"])
        self.assertEqual(r.returncode, 0, r.stderr)
        meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
        pages = json.loads((out / "pages.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["backend"], "pymupdf")
        self.assertEqual(meta["pages"], 3)
        self.assertEqual(len(pages), 3)
        for p in pages:
            self.assertEqual({"pdf_page", "printed_page", "chars", "source"} - set(p), set())
            self.assertEqual(p["source"], "text")
        t1 = (out / "_text" / "p0001.txt").read_text(encoding="utf-8")
        self.assertIn("第一单元 小数乘法", t1)
        self.assertIn("小数乘整数的计算方法", t1)
        self.assertGreater(pages[0]["chars"], 40)
        # 中文输出路径
        out_cn = self.base / "中文目录" / "工作区"
        r2 = run_script("extract.py", [pdf, "--out", out_cn, "--ocr", "none", "--printed-offset", "2"])
        self.assertEqual(r2.returncode, 0, r2.stderr)
        pages2 = json.loads((out_cn / "pages.json").read_text(encoding="utf-8"))
        self.assertEqual([p["printed_page"] for p in pages2], [-1, 0, 1])
        self.assertTrue((out_cn / "_text" / "p0003.txt").exists())

    def test_cache_reuse_and_invalidation_on_pdf_change(self):
        pdf = helpers.make_text_pdf(self.base / "book.pdf", ["第一页旧内容：小数乘法原始文本，用于验证缓存是否会被错误复用。" * 2])
        out = self.base / "work"
        r = run_script("extract.py", [pdf, "--out", out, "--ocr", "none"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("旧内容", (out / "_text" / "p0001.txt").read_text(encoding="utf-8"))
        # 相同 PDF 重跑：复用缓存，保留真实 source 并标 cached
        r = run_script("extract.py", [pdf, "--out", out, "--ocr", "none"])
        self.assertEqual(r.returncode, 0, r.stderr)
        pages = json.loads((out / "pages.json").read_text(encoding="utf-8"))
        self.assertEqual(pages[0]["source"], "text")
        self.assertTrue(pages[0].get("cached"))
        # 修改 PDF 内容（页数与大小也变化）→ 缓存必须失效并重新抽取
        helpers.make_text_pdf(pdf, ["第一页新内容：小数除法已经更新，旧缓存不得再被复用。" * 3,
                                    "第二页新增内容：验证 PDF 变更后页数同步更新。" * 2])
        r = run_script("extract.py", [pdf, "--out", out, "--ocr", "none"])
        self.assertEqual(r.returncode, 0, r.stderr)
        t = (out / "_text" / "p0001.txt").read_text(encoding="utf-8")
        self.assertIn("新内容", t)
        self.assertNotIn("旧内容", t)
        meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["pages"], 2)

    def test_image_only_pdf_without_ocr_is_pending_and_friendly(self):
        pdf = helpers.make_image_only_pdf(self.base / "scan.pdf", 1)
        empty_path = self.base / "empty_bin"
        empty_path.mkdir()
        out = self.base / "work_scan"
        r = run_script("extract.py", [pdf, "--out", out, "--ocr", "auto"],
                       env_extra={"PATH": str(empty_path)})
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn("待 OCR", r.stderr)
        self.assertIn("Tesseract", r.stderr)
        meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["counts"]["pending_ocr"], 1)
        self.assertEqual(meta["ocr_available"], False)
        self.assertEqual(meta["ocr_pending_pages"], [1])
        pages = json.loads((out / "pages.json").read_text(encoding="utf-8"))
        self.assertTrue(pages[0].get("ocr_pending"))
        self.assertEqual(pages[0]["chars"], 0)

    def test_custom_ocr_backend_with_spaces_and_backslashes_in_path(self):
        pdf = helpers.make_image_only_pdf(self.base / "scan.pdf", 1)
        tool_dir = self.base / "ocr tool"
        tool_dir.mkdir()
        fake = tool_dir / "fake_ocr.py"
        fake.write_text(
            "import sys\nfrom pathlib import Path\n"
            "img, out = Path(sys.argv[1]), sys.argv[2]\n"
            "assert img.exists(), 'image missing'\n"
            "Path(out + '.txt').write_text('第二单元 小数除法\\n除数是小数的除法，先移动除数的小数点，使它变成整数；再按整数除法计算。', encoding='utf-8')\n",
            encoding="utf-8",
        )
        py = Path(sys.executable)
        # 故意使用 Windows 反斜杠路径 + 引号 + 目录含空格（旧版 shlex 会破坏）
        tpl = f'"{py}" "{fake}" {{img}} {{out}}'
        out = self.base / "work_ocr"
        r = run_script("extract.py", [pdf, "--out", out, "--ocr", "auto", "--ocr-cmd", tpl])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
        pages = json.loads((out / "pages.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["ocr_engine"], "custom")
        self.assertEqual(meta["ocr_available"], True)
        self.assertEqual(pages[0]["source"], "ocr")
        text = (out / "_text" / "p0001.txt").read_text(encoding="utf-8")
        self.assertIn("除数是小数的除法", text)
        # 重跑：复用缓存时必须保留真实来源 ocr（不能降级为 text，否则 ocr_quality 会被误判 high）
        r2 = run_script("extract.py", [pdf, "--out", out, "--ocr", "auto", "--ocr-cmd", tpl])
        self.assertEqual(r2.returncode, 0, r2.stderr)
        pages2 = json.loads((out / "pages.json").read_text(encoding="utf-8"))
        self.assertEqual(pages2[0]["source"], "ocr")
        self.assertTrue(pages2[0].get("cached"))

    def test_split_cmd_preserves_windows_backslashes(self):
        import wb_common
        toks = wb_common.split_cmd(r"C:\tools\vision_ocr.exe {img} {out}")
        self.assertEqual(toks[0], r"C:\tools\vision_ocr.exe")
        toks2 = wb_common.split_cmd(r'"C:\Program Files\OCR\ocr.exe" {img} "{out}"')
        self.assertEqual(toks2[0], r"C:\Program Files\OCR\ocr.exe")
        self.assertEqual(toks2[1], "{img}")

    def test_run_cmd_decodes_utf8_even_without_workbuddy_env(self):
        import wb_common
        code = "import sys; sys.stdout.buffer.write('中文子进程输出'.encode('utf-8'))"
        r = wb_common.run_cmd([sys.executable, "-B", "-c", code],
                              env={k: v for k, v in helpers.env().items() if k != "PYTHONIOENCODING"})
        self.assertEqual(r.stdout, "中文子进程输出")

    def test_missing_poppler_backend_friendly(self):
        pdf = helpers.make_text_pdf(self.base / "book.pdf", ["这是一段用于测试的文字层内容，长度足够超过四十个字符，避免走 OCR 分支。"])
        empty_path = self.base / "empty_bin2"
        empty_path.mkdir()
        r = run_script("extract.py", [pdf, "--out", self.base / "w", "--backend", "poppler", "--ocr", "none"],
                       env_extra={"PATH": str(empty_path)})
        self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
        self.assertIn("Poppler", r.stderr)
        self.assertIn("--backend pymupdf", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_corrupt_pdf_friendly(self):
        bad = self.base / "bad.pdf"
        bad.write_text("this is not a pdf", encoding="utf-8")
        r = run_script("extract.py", [bad, "--out", self.base / "w_bad", "--ocr", "none"])
        self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn("打开 PDF 失败", r.stderr)


if __name__ == "__main__":
    unittest.main()
