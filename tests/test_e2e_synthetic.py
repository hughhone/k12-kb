# -*- coding: utf-8 -*-
"""端到端验收：合成 PDF → 逐页提取 → 切分 → 索引 → 检索/judge → 多种 verify 场景。

全程走真实 CLI，子进程实际执行；使用合成数学内容，不涉及任何真实教材。
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402
from helpers import run_script  # noqa: E402

U1 = "沪教数学五上-第一单元"
U2 = "沪教数学五上-第二单元"
Q = "小数乘法怎么计算"
QUOTE = "小数乘整数的计算方法：先按整数乘法算出积，再看因数中一共有几位小数"
ANSWER = "小数乘法先按整数乘法算出积，再看因数中一共有几位小数，然后点上小数点。"


class E2ESyntheticTest(unittest.TestCase):
    def test_full_pipeline_acceptance(self):
        base = helpers.sandbox()
        try:
            data = base / "教材数据"
            pdf = data / "教材" / "数学" / "五年级上册" / "数学五上.pdf"
            helpers.make_text_pdf(pdf, [helpers.PAGES_TEXT[1], helpers.PAGES_TEXT[2], helpers.PAGES_TEXT[3]])
            work = data / "work" / "数学五上"
            kb = data / "kb" / "数学五上"

            # 1) PDF 逐页提取（PyMuPDF 后端，无 Poppler / 无 Tesseract 也可）
            r = run_script("extract.py", [pdf, "--out", work, "--backend", "auto", "--ocr", "none"])
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            meta = json.loads((work / "meta.json").read_text(encoding="utf-8"))
            self.assertEqual((meta["pages"], meta["backend"]), (3, "pymupdf"))
            self.assertIn("小数乘整数的计算方法", (work / "_text" / "p0001.txt").read_text(encoding="utf-8"))

            # 2) 单元切分（带教材版本元数据）
            manifest = helpers.make_manifest(base, pdf)
            r = run_script("segment.py", ["--work", work, "--manifest", manifest, "--out", kb])
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertTrue((kb / "units" / f"{U1}.md").is_file())

            # 3) 索引构建与 frontmatter 自检
            r = run_script("build.py", ["--kb", kb, "--verify"])
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            stats = json.loads((kb / "_index" / "stats.json").read_text(encoding="utf-8"))
            self.assertEqual(stats["units"], 2)
            self.assertGreaterEqual(stats["chunks"], 3)

            # 4) 中文检索 + 版本过滤
            r = run_script("kb.py", ["--kb", kb, "search", "小数 乘法 小数点", "--volume", "上册", "--json"])
            self.assertEqual(r.returncode, 0, r.stderr)
            rows = json.loads(r.stdout)
            self.assertEqual(rows[0]["unit_id"], U1)
            self.assertEqual(rows[0]["publisher"], "上海教育出版社")

            # 5) judge：可答 / 不存在教材拒答
            r = run_script("kb.py", ["--kb", kb, "judge", Q])
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("判定：可靠", r.stdout)
            r = run_script("kb.py", ["--kb", kb, "judge", "光合作用的场所是叶绿体吗"])
            self.assertIn("判定：无", r.stdout)

            # 6) 正常引用 verify
            drafts = data / "drafts"
            d_ok = helpers.write_draft(drafts / "ok.md", f"{ANSWER}\n\n[引] {U1} @p1 :: {QUOTE}\n")
            r = run_script("kb.py", ["--kb", kb, "verify", d_ok, "--question", Q])
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("✅ 通过", r.stdout)

            # 7) 伪造引用 verify
            d_fake = helpers.write_draft(drafts / "fake.md",
                                         f"{ANSWER}\n\n[引] {U1} @p1 :: 小数乘法就是把小数点去掉直接相加得到结果\n")
            r = run_script("kb.py", ["--kb", kb, "verify", d_fake, "--question", Q])
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("引文对不上原文", r.stdout)

            # 8) 多行引用 verify：真实跨行通过；续行夹带编造失败
            d_multi_ok = helpers.write_draft(
                drafts / "multi_ok.md", f"{ANSWER}\n\n[引] {U1} @p1 :: {QUOTE[:15]}\n{QUOTE[15:]}\n")
            r = run_script("kb.py", ["--kb", kb, "verify", d_multi_ok, "--question", Q])
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            d_multi_bad = helpers.write_draft(
                drafts / "multi_bad.md", f"{ANSWER}\n\n[引] {U1} @p1 :: {QUOTE[:15]}\n{QUOTE[15:]}编造尾巴\n")
            r = run_script("kb.py", ["--kb", kb, "verify", d_multi_bad, "--question", Q])
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

            # 9) 单字引用 verify：失败
            d_short = helpers.write_draft(drafts / "short.md", f"{ANSWER}\n\n[引] {U1} @p1 :: 的\n")
            r = run_script("kb.py", ["--kb", kb, "verify", d_short, "--question", Q])
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("引文过短", r.stdout)

            # 10) 格式错误引用：必须失败，不得静默跳过
            d_badfmt = helpers.write_draft(
                drafts / "badfmt.md",
                f"{ANSWER}\n\n[引] {U1} @p1 :: {QUOTE}\n[引] {U2} @p3 这是一条没有双冒号的伪造引用\n")
            r = run_script("kb.py", ["--kb", kb, "verify", d_badfmt, "--question", Q])
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("格式错误", r.stdout)

            # 11) 目录穿越拦截
            (kb / "secret.md").write_text("---\nid: secret\n---\n<!-- p.1 (pdf 1) -->\n库外秘密文字内容测试\n",
                                          encoding="utf-8")
            d_trav = helpers.write_draft(
                drafts / "trav.md",
                f"{ANSWER}\n\n[引] {U1} @p1 :: {QUOTE}\n[引] ../secret @p1 :: 库外秘密文字内容测试\n")
            r = run_script("kb.py", ["--kb", kb, "verify", d_trav, "--question", Q])
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertNotIn("✅ 通过", r.stdout)

            # 12) 按需渲染原页
            r = run_script("kb.py", ["--kb", kb, "page", U1, "--page", "2"])
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertTrue(Path(r.stdout.strip().splitlines()[-1]).is_file())

            # 13) 缺失 OCR 依赖：友好提示 + 待 OCR 标记（非 traceback）
            scan_pdf = data / "教材" / "数学" / "五年级上册" / "扫描版.pdf"
            helpers.make_image_only_pdf(scan_pdf, 1)
            empty_bin = base / "empty_bin"
            empty_bin.mkdir()
            r = run_script("extract.py", [scan_pdf, "--out", data / "work" / "扫描版", "--ocr", "auto"],
                           env_extra={"PATH": str(empty_bin)})
            self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
            self.assertNotIn("Traceback", r.stderr)
            self.assertIn("待 OCR", r.stderr)
            scan_pages = json.loads((data / "work" / "扫描版" / "pages.json").read_text(encoding="utf-8"))
            self.assertTrue(scan_pages[0].get("ocr_pending"))
        finally:
            helpers.cleanup(base)


if __name__ == "__main__":
    unittest.main()
