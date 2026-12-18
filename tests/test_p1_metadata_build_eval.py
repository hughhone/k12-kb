# -*- coding: utf-8 -*-
"""P1-3 / P1-4 / P1-6：教材元数据、陈旧索引过滤、ocr_quality、eval 逻辑与示例。"""
import json
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402
from helpers import ROOT, run_script  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))

U1 = "沪教数学五上-第一单元"
U2 = "沪教数学五上-第二单元"
GOOD_QUOTE = "小数乘整数的计算方法：先按整数乘法算出积，再看因数中一共有几位小数"
GOOD_ANSWER = "小数乘法先按整数乘法算出积，再看因数中一共有几位小数，然后点上小数点。"


class MetadataBuildEvalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = helpers.sandbox()
        cls.kb = helpers.make_kb(cls.base)

    @classmethod
    def tearDownClass(cls):
        helpers.cleanup(cls.base)

    def test_frontmatter_and_chunks_carry_version_metadata(self):
        import wb_common
        unit_md = (self.kb.kb / "units" / f"{U1}.md").read_text(encoding="utf-8")
        self.assertIn('publisher: "上海教育出版社"', unit_md)
        self.assertIn('grade: "五年级"', unit_md)
        self.assertIn('volume: "上册"', unit_md)
        self.assertIn('school_system: "五四学制"', unit_md)
        fm, _ = wb_common.parse_frontmatter(unit_md)
        self.assertEqual(fm["publisher"], "上海教育出版社")
        self.assertEqual(fm["grade"], "五年级")
        self.assertEqual(fm["volume"], "上册")
        self.assertEqual(fm["school_system"], "五四学制")
        self.assertEqual(fm["tags"], ["小数", "乘法"])
        # 标准 YAML 解析也能读（引号标量）
        import yaml
        doc = yaml.safe_load(unit_md.split("---")[1])
        self.assertEqual(doc["publisher"], "上海教育出版社")
        self.assertEqual(doc["tags"], ["小数", "乘法"])
        # chunks 携带字段
        chunks = [json.loads(l) for l in (self.kb.kb / "_index" / "chunks.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
        self.assertTrue(chunks)
        for key in ("subject", "book", "publisher", "grade", "volume", "school_system", "tags", "ocr_quality"):
            self.assertIn(key, chunks[0])
        self.assertEqual(chunks[0]["volume"], "上册")
        self.assertEqual(chunks[0]["ocr_quality"], "high")
        # units.json 也带字段
        units = json.loads((self.kb.kb / "_index" / "units.json").read_text(encoding="utf-8"))["units"]
        self.assertEqual(units[0]["publisher"], "上海教育出版社")

    def test_heading_prelude_not_indexed(self):
        chunks = [json.loads(l) for l in (self.kb.kb / "_index" / "chunks.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
        for c in chunks:
            self.assertGreaterEqual(c["page"], 1)
            self.assertFalse(c["text"].strip().startswith("# "), c["text"][:40])
            self.assertNotEqual(c["text"].strip(), "第一单元 小数乘法")
        r = run_script("kb.py", ["--kb", self.kb.kb, "search", "小数乘法怎么计算", "--top", "3", "--json"])
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = json.loads(r.stdout)
        self.assertTrue(all(not x["text"].strip().startswith("# ") for x in rows))

    def test_stale_unit_ignored_by_build(self):
        alt_base = helpers.sandbox()
        try:
            kb2 = alt_base / "kb"
            shutil.copytree(self.kb.kb, kb2)
            stale = kb2 / "units" / "陈旧单元.md"
            stale.write_text(
                '---\nid: "陈旧单元"\ntitle: "陈旧单元"\nsource_file: "x.pdf"\npdf_pages: "1"\n---\n\n'
                "# 陈旧单元\n\n<!-- p.1 (pdf 1) -->\n陈旧单元里的旧内容，不应该被检索到。\n",
                encoding="utf-8",
            )
            r = run_script("build.py", ["--kb", kb2, "--verify"])
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("忽略未在 units.json 登记", r.stderr)
            stats = json.loads((kb2 / "_index" / "stats.json").read_text(encoding="utf-8"))
            self.assertEqual(stats["units"], 2)
            self.assertEqual(stats["stale_ignored"], ["陈旧单元.md"])
            chunks_text = (kb2 / "_index" / "chunks.jsonl").read_text(encoding="utf-8")
            self.assertNotIn("陈旧单元", chunks_text)
            r = run_script("kb.py", ["--kb", kb2, "search", "陈旧"])
            self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        finally:
            helpers.cleanup(alt_base)

    def test_ocr_quality_rules_include_empty_pages(self):
        import segment
        work = helpers.sandbox()
        try:
            (work / "_text").mkdir(parents=True)
            (work / "_text" / "p0001.txt").write_text("有文字的第一页内容，长度足够用于测试 OCR 质量规则。", encoding="utf-8")
            (work / "_text" / "p0002.txt").write_text("有文字的第二页内容，长度足够用于测试 OCR 质量规则。", encoding="utf-8")
            (work / "_text" / "p0003.txt").write_text("有文字的第三页内容，长度足够用于测试 OCR 质量规则。", encoding="utf-8")
            book = {"title": "测试书", "subject": "数学", "pdf": "x.pdf", "printed_offset": 0}
            unit = {"id": "u", "title": "t", "pdf_pages": [1]}
            pages = [{"pdf_page": 1, "source": "text"}, {"pdf_page": 2, "source": "text"},
                     {"pdf_page": 3, "source": "text"}]
            _, ent = segment.build_unit(book, unit, pages, work, None)
            self.assertEqual(ent["ocr_quality"], "high")
            # 3 页中 1 页 OCR → medium
            pages[0]["source"] = "ocr"
            _, ent = segment.build_unit(book, dict(unit, pdf_pages=[1, 2, 3]), pages, work, None)
            self.assertEqual(ent["ocr_quality"], "medium")
            # 2 页中 1 页 OCR → low（>=50%）
            _, ent = segment.build_unit(book, dict(unit, pdf_pages=[1, 2]), pages, work, None)
            self.assertEqual(ent["ocr_quality"], "low")
            # 整单元无文字（空页/未抽取）→ low（旧版会误标 high）
            _, ent = segment.build_unit(book, dict(unit, pdf_pages=[9, 10]), pages, work, None)
            self.assertEqual(ent["ocr_quality"], "low")
            self.assertEqual(ent["empty_pages"], 2)
            self.assertEqual(ent["chars"], 0)
        finally:
            helpers.cleanup(work)

    def test_eval_examples_are_valid(self):
        ex = ROOT / "examples"
        data = json.loads((ex / "eval.example.json").read_text(encoding="utf-8"))
        self.assertIsInstance(data, list)
        self.assertGreaterEqual(len(data), 2)
        for item in data:
            self.assertIn("q", item)
            self.assertIn("expect", item)
            if item.get("draft"):
                self.assertTrue((ex / item["draft"]).exists(), f"示例 draft 不存在：{item['draft']}")
        manifest = json.loads((ex / "manifest.example.json").read_text(encoding="utf-8"))
        for key in ("publisher", "grade", "volume", "school_system"):
            self.assertIn(key, manifest["book"])

    def test_eval_runs_example_set_and_supports_thresholds(self):
        r = run_script("eval.py", ["--kb", self.kb.kb, "--set", ROOT / "examples" / "eval.example.json"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rep = json.loads(r.stdout[r.stdout.index("{"):r.stdout.rindex("}") + 1])
        self.assertEqual(rep["citation_gate"], None)
        self.assertIn("thresholds", rep)

        # 自定义评估集：带一个相对路径 draft（相对评估集目录解析）+ 一条应拒答
        evdir = self.base / "custom_eval"
        (evdir / "drafts").mkdir(parents=True, exist_ok=True)
        (evdir / "drafts" / "answer.md").write_text(
            GOOD_ANSWER + "\n\n[引] " + U1 + " @p1 :: " + GOOD_QUOTE + "\n", encoding="utf-8")
        cases = [
            {"q": "小数乘法怎么计算", "expect": [U1], "draft": "drafts/answer.md"},
            {"q": "除数是小数的除法怎么算", "expect": [U2]},
            {"q": "这本书讲不讲量子力学", "expect": []},
        ]
        evjson = evdir / "set.json"
        evjson.write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
        r = run_script("eval.py", ["--kb", self.kb.kb, "--set", evjson, "--verbose"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('"citation_gate": "1/1"', r.stdout)
        self.assertIn("✅ 评估通过", r.stdout)

        # 不达标时 exit 1；阈值可配置
        bad_cases = [{"q": "小数乘法怎么计算", "expect": ["不存在的单元"]}]
        bad_json = evdir / "bad.json"
        bad_json.write_text(json.dumps(bad_cases, ensure_ascii=False), encoding="utf-8")
        r = run_script("eval.py", ["--kb", self.kb.kb, "--set", bad_json])
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        r = run_script("eval.py", ["--kb", self.kb.kb, "--set", bad_json, "--min-recall", "0"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_eval_missing_draft_does_not_crash(self):
        evdir = self.base / "eval_missing"
        evdir.mkdir(parents=True, exist_ok=True)
        cases = [
            {"q": "小数乘法怎么计算", "expect": [U1], "draft": "drafts/nope.md"},
            {"q": "除数是小数的除法怎么算", "expect": [U2]},
            {"q": "这本书讲不讲量子力学", "expect": []},
        ]
        evjson = evdir / "set.json"
        evjson.write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
        r = run_script("eval.py", ["--kb", self.kb.kb, "--set", evjson])
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn("draft 不存在", r.stderr)
        rep = json.loads(r.stdout[r.stdout.index("{"):r.stdout.rindex("}") + 1])
        self.assertEqual(rep["citation_gate"], "0/1")


if __name__ == "__main__":
    unittest.main()
