# -*- coding: utf-8 -*-
"""P0-4 / P0-5 / P0-6：kb.py 引用验证漏洞修复、路径白名单、检索/判定、缺依赖友好提示。"""
import json
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402
from helpers import run_script  # noqa: E402

U1 = "沪教数学五上-第一单元"
U2 = "沪教数学五上-第二单元"
Q = "小数乘法怎么计算"
GOOD_QUOTE = "小数乘整数的计算方法：先按整数乘法算出积，再看因数中一共有几位小数"
GOOD_ANSWER = "小数乘法先按整数乘法算出积，再看因数中一共有几位小数，然后点上小数点。"


def verify(kb, draft, question=Q, extra=None):
    args = ["--kb", kb, "verify", draft]
    if question:
        args += ["--question", question]
    if extra:
        args += extra
    return run_script("kb.py", args)


class KBTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = helpers.sandbox()
        cls.kb = helpers.make_kb(cls.base)
        cls.drafts = cls.base / "drafts"
        cls.drafts.mkdir()

    @classmethod
    def tearDownClass(cls):
        helpers.cleanup(cls.base)

    def draft(self, name: str, body: str) -> Path:
        return helpers.write_draft(self.drafts / name, body)

    # ---------- 检索 / judge ----------
    def test_search_chinese_and_version_filters(self):
        r = run_script("kb.py", ["--kb", self.kb.kb, "search", "小数 乘法 小数点", "--top", "3", "--json"])
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = json.loads(r.stdout)
        self.assertTrue(rows)
        self.assertEqual(rows[0]["unit_id"], U1)
        self.assertIn("小数", rows[0]["text"])
        # 过滤：命中的版本
        r = run_script("kb.py", ["--kb", self.kb.kb, "search", "小数 乘法",
                                 "--volume", "上册", "--grade", "五年级",
                                 "--publisher", "上海教育", "--subject", "数学", "--json"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(json.loads(r.stdout))
        # 过滤：不存在的册次/出版社 → 没有命中（exit 3），不会跨版本误检
        r = run_script("kb.py", ["--kb", self.kb.kb, "search", "小数 乘法", "--volume", "下册"])
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("没有命中", r.stderr)
        r = run_script("kb.py", ["--kb", self.kb.kb, "search", "小数 乘法", "--publisher", "人民教育出版社"])
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)

    def test_judge_reliable_doubtful_none_and_filter(self):
        r = run_script("kb.py", ["--kb", self.kb.kb, "judge", Q])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("判定：可靠", r.stdout)
        self.assertIn(U1, r.stdout)
        r = run_script("kb.py", ["--kb", self.kb.kb, "judge", "今天天气怎么样"])
        self.assertIn("判定：无", r.stdout)
        r = run_script("kb.py", ["--kb", self.kb.kb, "judge", Q, "--volume", "下册"])
        self.assertIn("判定：无", r.stdout)

    # ---------- verify 正向 ----------
    def test_verify_normal_pass(self):
        d = self.draft("good.md", GOOD_ANSWER + "\n\n[引] " + U1 + " @p1 :: " + GOOD_QUOTE + "\n")
        r = verify(self.kb.kb, d)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("✅ 通过", r.stdout)
        self.assertIn("非引用正文", r.stdout)

    def test_verify_fabricated_quote_fails(self):
        d = self.draft("fake.md", GOOD_ANSWER + "\n\n[引] " + U1
                       + " @p1 :: 小数乘整数时可以直接把小数点去掉再随便点上，这是编造的原文内容\n")
        r = verify(self.kb.kb, d)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("引文对不上原文", r.stdout)

    # ---------- verify 格式必须硬失败 ----------
    def test_verify_malformed_citation_never_silently_skipped(self):
        body = (
            GOOD_ANSWER + "\n\n"
            "[引] " + U1 + " @p1 :: " + GOOD_QUOTE + "\n"
            "[引] " + U1 + " @p1 课上还说过一句完全编造的话\n"
            "[引] " + U2 + " @p3：这是伪造的另一种写法\n"
        )
        d = self.draft("malformed.md", body)
        r = verify(self.kb.kb, d)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("格式错误", r.stdout)
        self.assertIn("❌ 不通过", r.stdout)
        # 行内 [引] 同样失败
        d2 = self.draft("inline.md", GOOD_ANSWER + " [引] " + U1 + " @p1 :: " + GOOD_QUOTE + "\n")
        r2 = verify(self.kb.kb, d2)
        self.assertEqual(r2.returncode, 1, r2.stdout + r2.stderr)
        self.assertIn("必须独占行首", r2.stdout)
        # 完全不合法（没有一条能解析）也失败
        d3 = self.draft("allbad.md", GOOD_ANSWER + "\n\n[引] 随便写写没有格式\n")
        r3 = verify(self.kb.kb, d3)
        self.assertEqual(r3.returncode, 1, r3.stdout + r3.stderr)

    def test_verify_multiline_quote_valid_and_fabricated(self):
        first, second = GOOD_QUOTE[:18], GOOD_QUOTE[18:]
        good = self.draft("multiline_good.md",
                          GOOD_ANSWER + "\n\n[引] " + U1 + " @p1 :: " + first + "\n" + second + "\n\n课后备注：以上为原文。\n")
        r = verify(self.kb.kb, good)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        bad = self.draft("multiline_bad.md",
                         GOOD_ANSWER + "\n\n[引] " + U1 + " @p1 :: " + first + "\n" + second
                         + "，完全编造的后半句\n")
        r = verify(self.kb.kb, bad)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("引文对不上原文", r.stdout)

    def test_verify_single_char_and_short_quote_fail(self):
        d = self.draft("short1.md", GOOD_ANSWER + "\n\n[引] " + U1 + " @p1 :: 的\n")
        r = verify(self.kb.kb, d)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("引文过短", r.stdout)
        # 5 字真实子串默认也过短
        d2 = self.draft("short5.md", GOOD_ANSWER + "\n\n[引] " + U1 + " @p1 :: 小数乘整数\n")
        r2 = verify(self.kb.kb, d2)
        self.assertEqual(r2.returncode, 1, r2.stdout + r2.stderr)
        self.assertIn("引文过短", r2.stdout)
        # 调低 --min-quote 后可放行（显式、可审计）
        r3 = verify(self.kb.kb, d2, extra=["--min-quote", "4"])
        self.assertEqual(r3.returncode, 0, r3.stdout + r3.stderr)
        # 空引文
        d3 = self.draft("empty_quote.md", GOOD_ANSWER + "\n\n[引] " + U1 + " @p1 :: \n")
        r4 = verify(self.kb.kb, d3)
        self.assertEqual(r4.returncode, 1, r4.stdout + r4.stderr)
        self.assertIn("引文为空", r4.stdout)

    # ---------- 覆盖率只算正文 ----------
    def test_verify_coverage_only_counts_non_citation_text(self):
        # 正文答非所问，但引文本身包含问题关键词：不能靠引文凑覆盖
        d = self.draft("coverage.md",
                       "答案是三个步骤。\n\n[引] " + U1 + " @p1 :: " + GOOD_QUOTE + "\n")
        r = verify(self.kb.kb, d)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("正文没有覆盖问题的核心概念", r.stdout)

    # ---------- 目录穿越 ----------
    def test_verify_path_traversal_blocked(self):
        secret = self.kb.kb / "secret.md"
        secret.write_text("---\nid: secret\n---\n<!-- p.1 (pdf 1) -->\n这是一段库外文件里的秘密文字内容\n",
                          encoding="utf-8")
        for uid in ("../secret", "..\\secret", "units/../../secret", U1 + "/../secret"):
            d = self.draft("trav.md", GOOD_ANSWER + "\n\n[引] " + U1 + " @p1 :: " + GOOD_QUOTE
                           + "\n[引] " + uid + " @p1 :: 这是一段库外文件里的秘密文字内容\n")
            r = verify(self.kb.kb, d)
            self.assertEqual(r.returncode, 1, f"{uid}: {r.stdout}{r.stderr}")
            self.assertTrue("非法 unit_id" in r.stdout or "路径越界" in r.stdout or "单元不存在" in r.stdout,
                            f"{uid}: {r.stdout}")
            self.assertNotIn("✅ 通过", r.stdout)

    # ---------- 正文含 --- 分隔线 + 相邻页 ----------
    def test_horizontal_rule_in_body_does_not_break_verify(self):
        alt_base = helpers.sandbox()
        try:
            kb2 = alt_base / "kb"
            shutil.copytree(self.kb.kb, kb2)
            unit = kb2 / "units" / f"{U1}.md"
            t = unit.read_text(encoding="utf-8")
            t += "\n---\n\n课堂练习：完成第 3 页第 1 题。\n"
            unit.write_text(t, encoding="utf-8")
            d = self.draft("hr.md", GOOD_ANSWER + "\n\n[引] " + U1 + " @p1 :: " + GOOD_QUOTE + "\n")
            r = verify(kb2, d)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("✅ 通过", r.stdout)
        finally:
            helpers.cleanup(alt_base)

    def test_wrong_adjacent_page_fails_but_true_boundary_cross_passes(self):
        b = helpers.sandbox()
        try:
            p1 = "第一单元 小数乘法\n先按整数乘法算出积，再看因数中一共有几位小数"
            p2 = "再从积的右边起数出几位，点上小数点。这是第二页的补充说明文字，用于让本页长度足够进行检索测试。"
            work = helpers.write_work(b, texts={1: p1, 2: p2})
            pdf = b / "教材" / "book.pdf"
            manifest = helpers.make_manifest(b, pdf, units=[
                {"id": "跨页单元", "title": "第一单元 小数乘法", "chapter": "第一单元", "pdf_pages": [1, 2]},
            ])
            kb = b / "kb"
            self.assertEqual(run_script("segment.py", ["--work", work, "--manifest", manifest, "--out", kb]).returncode, 0)
            self.assertEqual(run_script("build.py", ["--kb", kb, "--verify"]).returncode, 0)
            answer = "小数乘法先按整数乘法算出积，再看因数中一共有几位小数，然后点上小数点。"
            # 引文整段在第 1 页，却标 @p2 → 失败（相邻页不再无条件放行）
            d_wrong = helpers.write_draft(b / "wrong_page.md",
                                          answer + "\n\n[引] 跨页单元 @p2 :: 再看因数中一共有几位小数\n")
            r = verify(kb, d_wrong)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("引文对不上原文", r.stdout)
            # 引文真的跨 1→2 页边界，标 @p1 → 警告放行
            cross_quote = "再看因数中一共有几位小数再从积的右边起数出几位"
            d_cross = helpers.write_draft(b / "cross_page.md",
                                          answer + "\n\n[引] 跨页单元 @p1 :: " + cross_quote + "\n")
            r2 = verify(kb, d_cross)
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            self.assertIn("引文跨页", r2.stdout)
        finally:
            helpers.cleanup(b)

    def test_low_ocr_quality_warning(self):
        alt_base = helpers.sandbox()
        try:
            kb2 = alt_base / "kb"
            shutil.copytree(self.kb.kb, kb2)
            uj = kb2 / "_index" / "units.json"
            data = json.loads(uj.read_text(encoding="utf-8"))
            for u in data["units"]:
                if u["id"] == U1:
                    u["ocr_quality"] = "low"
            uj.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            d = self.draft("lowocr.md", GOOD_ANSWER + "\n\n[引] " + U1 + " @p1 :: " + GOOD_QUOTE + "\n")
            r = verify(kb2, d)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("低质量 OCR", r.stdout)
        finally:
            helpers.cleanup(alt_base)

    # ---------- 其它命令与错误处理 ----------
    def test_get_cite_stats(self):
        r = run_script("kb.py", ["--kb", self.kb.kb, "get", U1])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("<!-- p.1 (pdf 1) -->", r.stdout)
        r = run_script("kb.py", ["--kb", self.kb.kb, "cite", U1])
        self.assertEqual(r.returncode, 0, r.stderr)
        info = json.loads(r.stdout)
        self.assertTrue(info["abs_paths"])
        self.assertTrue(Path(info["abs_paths"][0]).is_file())
        r = run_script("kb.py", ["--kb", self.kb.kb, "stats"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("数学", r.stdout)

    def test_page_command_pymupdf_and_poppler_missing(self):
        r = run_script("kb.py", ["--kb", self.kb.kb, "page", U1, "--page", "1"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        png = Path(r.stdout.strip().splitlines()[-1])
        self.assertTrue(png.is_file())
        from PIL import Image
        with Image.open(png) as im:
            self.assertGreater(im.size[0], 100)
        # 页范围校验
        r = run_script("kb.py", ["--kb", self.kb.kb, "page", U1, "--page", "99"])
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("不在该单元", r.stderr)
        # 缺 Poppler 时友好提示（不 traceback）；先清掉页面缓存，确保真的调用后端
        shutil.rmtree(self.kb.kb / "_cache", ignore_errors=True)
        empty_path = self.base / "empty_bin_page"
        empty_path.mkdir(exist_ok=True)
        r = run_script("kb.py", ["--kb", self.kb.kb, "page", U1, "--page", "1", "--backend", "poppler"],
                       env_extra={"PATH": str(empty_path)})
        self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
        self.assertIn("Poppler", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_missing_draft_and_missing_kb_friendly(self):
        r = verify(self.kb.kb, self.drafts / "not_exist.md")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("找不到草稿文件", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        r = run_script("kb.py", ["--kb", self.base / "no_such_kb", "judge", Q])
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("chunks.jsonl 不存在", r.stderr)
        self.assertNotIn("Traceback", r.stderr)


if __name__ == "__main__":
    unittest.main()
