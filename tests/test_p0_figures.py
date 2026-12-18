# -*- coding: utf-8 -*-
"""P0-3：figures.py 图文配对修复（小图标过滤后不再错位）。"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402
from helpers import ROOT, run_script  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))


class FiguresTest(unittest.TestCase):
    def setUp(self):
        self.base = helpers.sandbox()

    def tearDown(self):
        helpers.cleanup(self.base)

    def test_pairing_skips_small_icon_and_keeps_big_image(self):
        pdf = helpers.make_mixed_images_pdf(self.base / "fig.pdf")
        work = self.base / "work"
        r = run_script("extract.py", [pdf, "--out", work, "--ocr", "none"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        kb = self.base / "kb"
        r = run_script("figures.py", ["--pdf", pdf, "--work", work, "--kb", kb])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        index = json.loads((kb / "_index" / "figures.json").read_text(encoding="utf-8"))
        self.assertEqual(len(index), 1, index)
        item = index[0]
        self.assertEqual(item["fig_id"], "图1-2")
        self.assertEqual((item["w"], item["h"]), (320, 240),
                         "元数据必须对应大图（320x240），不能错配成 40x40 小图标")
        f = kb / item["file"]
        self.assertTrue(f.exists())
        from PIL import Image
        with Image.open(f) as im:
            self.assertEqual(im.size, (320, 240),
                             "实际落盘文件必须是大图，而不是被过滤掉的小图标")

    def test_caption_variants(self):
        import figures
        cases = {
            "图1 观察物体": "图1",
            "图12-4-1 示意图": "图12-4-1",
            "图 1－2 练习": "图1-2",
            "表2-1 数据表": "表2-1",
            "Fig. 3-2 Layout": "Fig.3-2",
            "Figure 4 Graph": "Fig.4",
        }
        for line, want in cases.items():
            fid, _ = figures.find_caption("正文\n" + line + "\n")
            self.assertEqual(fid, want, line)
        self.assertEqual(figures.find_caption("没有图题的正文"), ("", ""))

    def test_parse_pdfimages_list(self):
        import pdf_backend
        sample = (
            "page   num  type   width height color comp bpc  enc interp  object ID x-ppi y-ppi size ratio\n"
            "--------------------------------------------------------------------------------------------\n"
            "   1     0 image      40    40  rgb     3   8  image  no       5  0    72   72  1.2K 4.0%\n"
            "   1     1 image     320   240  rgb     3   8  image  no       6  0    72   72  5.4K 9.0%\n"
            "   1     2 smask     320   240  gray    1   8  image  no       6  0    72   72  0.5K 1.0%\n"
        )
        rows = pdf_backend.parse_pdfimages_list(sample)
        self.assertEqual([(r["num"], r["type"], r["w"], r["h"]) for r in rows],
                         [(0, "image", 40, 40), (1, "image", 320, 240), (2, "smask", 320, 240)])
        self.assertEqual(pdf_backend.parse_pdfinfo_pages("Title: x\nPages:          12\n"), 12)


if __name__ == "__main__":
    unittest.main()
