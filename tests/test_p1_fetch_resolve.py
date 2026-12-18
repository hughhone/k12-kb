# -*- coding: utf-8 -*-
"""P1-1 / P1-2：fetch.py 完整性、416、损坏 .part；resolve_smartedu 文件名与 probe 语义。"""
import http.server
import json
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402
from helpers import ROOT, run_script  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))


class FetchResolveTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = helpers.sandbox()
        cls.pdf = helpers.make_text_pdf(cls.tmp / "src.pdf", [helpers.PAGES_TEXT[1]])
        cls.PDF = cls.pdf.read_bytes()
        assert len(cls.PDF) > 1024

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path == "/ok.pdf":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/pdf")
                    self.send_header("Content-Length", str(len(cls.PDF)))
                    self.end_headers()
                    self.wfile.write(cls.PDF)
                elif self.path == "/trunc.pdf":
                    # 声明完整长度，但只发前缀并补一个 %%EOF（旧版会误判 verified）
                    cut = cls.PDF[: int(len(cls.PDF) * 0.6)] + b"\n%%EOF\n"
                    self.send_response(200)
                    self.send_header("Content-Type", "application/pdf")
                    self.send_header("Content-Length", str(len(cls.PDF) + 5000))
                    self.end_headers()
                    self.wfile.write(cut)
                    self.close_connection = True
                elif self.path == "/416.pdf":
                    if self.headers.get("Range"):
                        self.send_response(416)
                        self.send_header("Content-Range", f"bytes */{len(cls.PDF)}")
                        self.end_headers()
                        return
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(cls.PDF)))
                    self.end_headers()
                    self.wfile.write(cls.PDF)
                elif self.path == "/401.pdf":
                    self.send_response(401)
                    self.end_headers()
                else:
                    self.send_response(404)
                    self.end_headers()

        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        helpers.cleanup(cls.tmp)

    def setUp(self):
        self.base = helpers.sandbox()

    def tearDown(self):
        helpers.cleanup(self.base)

    def test_download_ok_chinese_path_and_verified(self):
        out = self.base / "中文目录" / "数学 五上.pdf"
        r = run_script("fetch.py", [f"{self.url}/ok.pdf", "-o", out, "--resume"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(out.read_bytes(), self.PDF)
        self.assertIn('"verified": true', r.stdout.replace("'", '"'))

    def test_truncated_body_with_eof_rejected_by_content_length(self):
        out = self.base / "trunc.pdf"
        r = run_script("fetch.py", [f"{self.url}/trunc.pdf", "-o", out, "--retries", "1"])
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertFalse(out.exists(), "不完整文件不能交付")
        self.assertIn("Content-Length", r.stderr)

    def test_resume_416_complete_part_finalized(self):
        out = self.base / "full.pdf"
        part = out.with_suffix(".pdf.part")
        part.write_bytes(self.PDF)
        r = run_script("fetch.py", [f"{self.url}/416.pdf", "-o", out, "--resume", "--retries", "1"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(out.is_file())
        self.assertFalse(part.exists())
        self.assertEqual(out.read_bytes(), self.PDF)
        self.assertIn("416", r.stdout)

    def test_resume_416_incomplete_part_restarts_from_scratch(self):
        out = self.base / "incomplete.pdf"
        part = out.with_suffix(".pdf.part")
        part.write_bytes(self.PDF[:1500])  # 头是 %PDF- 但没有 %%EOF
        self.assertGreater(part.stat().st_size, 1024)
        r = run_script("fetch.py", [f"{self.url}/416.pdf", "-o", out, "--resume", "--retries", "2"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(out.is_file())
        self.assertFalse(part.exists())
        self.assertEqual(out.read_bytes(), self.PDF)

    def test_resume_corrupt_part_restarts(self):
        out = self.base / "corrupt.pdf"
        part = out.with_suffix(".pdf.part")
        part.write_bytes(b"NOT-A-PDF" * 200)
        r = run_script("fetch.py", [f"{self.url}/ok.pdf", "-o", out, "--resume", "--retries", "1"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(out.read_bytes(), self.PDF)
        self.assertFalse(part.exists())
        self.assertIn("不是有效 PDF 片段", r.stderr)

    def test_401_returns_3_and_sensitive_header_warning(self):
        r = run_script("fetch.py", [f"{self.url}/401.pdf", "-o", self.base / "x.pdf", "--retries", "1"])
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        out = self.base / "h.pdf"
        r2 = run_script("fetch.py", [f"{self.url}/ok.pdf", "-o", out,
                                     "--header", "Authorization: Bearer secret-token"])
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertIn("认证类请求头", r2.stderr)

    def test_sanitize_filename_and_probe_info(self):
        import resolve_smartedu as rs
        f = rs.sanitize_filename
        self.assertEqual(f("义务教育教科书 英语 Reader 五年级上册"), "义务教育教科书 英语 Reader 五年级上册.pdf")
        self.assertEqual(f("数学 五年级 上册 r1"), "数学 五年级 上册 r1.pdf")
        self.assertEqual(f('语文:五年级/上册*测试?<A>|B"'), "语文_五年级_上册_测试__A__B_.pdf")
        self.assertEqual(f("CON"), "_CON.pdf")
        self.assertEqual(f("   ...   "), "textbook.pdf")
        long_name = f("书" * 200)
        self.assertEqual(len(long_name), 124)
        self.assertTrue(long_name.endswith(".pdf"))
        self.assertEqual(rs.probe_info(401, ""), {"status": 401, "content_type": "",
                                                  "need_login": True, "forbidden": False})
        self.assertEqual(rs.probe_info(403, "text/html"), {"status": 403, "content_type": "text/html",
                                                           "need_login": False, "forbidden": True})
        self.assertEqual(rs.probe_info(200, "application/pdf"), {"status": 200,
                                                                 "content_type": "application/pdf",
                                                                 "need_login": False, "forbidden": False})


if __name__ == "__main__":
    unittest.main()
