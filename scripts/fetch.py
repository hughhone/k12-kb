#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fetch.py — 通用 PDF 下载器（断点续传 + 完整性校验，只用标准库）。

本版修改（相对原项目）：
  * 完整性校验补齐：实际接收字节数必须等于 Content-Length（若服务器给出）；
    此前只用于进度显示，截断响应可被误判为 verified；
  * 416 处理：`.part` 已完整时（续传请求越界）直接校验并转正为成品；
    `.part` 不完整/损坏则删除后从头重下；
  * 续传前检查 `.part` 头是否为 `%PDF-`，不是则丢弃重下；
  * MD5 改为分块读取，不再把大文件整块读入内存；
  * `--header` 传入认证类头时给出泄露提醒（会进入命令行/日志）。

退出码：0 成功；2 参数问题；3 下载失败（含 401/403）；4 校验/完整性不通过。
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import re
import sys
import time
import urllib.error
import urllib.parse as up
import urllib.request
from pathlib import Path

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
CHUNK = 1 << 20  # 1 MiB
SENSITIVE_HEADERS = {"authorization", "cookie", "x-nd-auth", "x-auth-token", "token"}


def ascii_url(url: str) -> str:
    """URL 里的中文/空格必须百分号编码，否则 urllib 直接抛 ascii codec 错。"""
    parts = up.urlsplit(url)
    return up.urlunsplit((parts.scheme, parts.netloc,
                          up.quote(parts.path, safe="/%"),
                          up.quote(parts.query, safe="=&%"), ""))


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def head_tail_ok(path: Path) -> tuple[bool, str]:
    """PDF 完整性初筛：头必须是 %PDF-，尾 4096 字节里应出现 %%EOF。"""
    size = path.stat().st_size
    if size < 1024:
        return False, f"文件太小（{size} B），不像 PDF"
    with path.open("rb") as f:
        if not f.read(5).startswith(b"%PDF-"):
            return False, "文件头不是 %PDF-"
        f.seek(max(0, size - 4096))
        tail = f.read()
    if b"%%EOF" not in tail:
        return False, "文件尾找不到 %%EOF（可能下载被截断）"
    return True, "头尾正常"


def md5_file(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        while True:
            b = f.read(CHUNK)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def _part_is_pdf(part: Path) -> bool:
    try:
        with part.open("rb") as f:
            return f.read(5).startswith(b"%PDF-")
    except OSError:
        return False


def _finish(part: Path, out: Path, why: str, size: int) -> int:
    part.replace(out)
    print(json.dumps({
        "file": str(out), "size_bytes": size, "size_human": human(size),
        "md5": md5_file(out), "verified": True, "reason": why,
    }, ensure_ascii=False, indent=2))
    return 0


def download(url: str, out: Path, headers: dict[str, str], resume: bool,
             retries: int, expect_size: int | None,
             timeout: int = 60) -> int:
    retries = max(1, int(retries))
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_suffix(out.suffix + ".part")

    for attempt in range(1, retries + 1):
        have = part.stat().st_size if (resume and part.exists()) else 0
        if resume and part.exists() and have:
            if have < 5 or not _part_is_pdf(part):
                print("  ⚠️ 已有 .part 不是有效 PDF 片段（头不是 %PDF-），删除后从头下载",
                      file=sys.stderr)
                part.unlink(missing_ok=True)
                have = 0
            else:
                print(f"  ↻ 断点续传：已有 {human(have)}，从该处继续")
        elif part.exists():
            part.unlink(missing_ok=True)
            have = 0

        req_headers = {"User-Agent": UA, **headers}
        if have:
            req_headers["Range"] = f"bytes={have}-"

        done = have
        total = None
        try:
            req = urllib.request.Request(ascii_url(url), headers=req_headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = resp.status
                cr = resp.headers.get("Content-Length")
                if status == 200 and have:
                    print("  ⚠️ 服务器不支持 Range，从头下载")
                    have = 0
                if cr is not None:
                    try:
                        total = int(cr) + (have if status == 206 else 0)
                    except ValueError:
                        total = None
                ctype = resp.headers.get("Content-Type", "")
                if "pdf" not in ctype.lower() and not url.lower().split("?")[0].endswith(".pdf"):
                    print(f"  ⚠️ Content-Type 是 {ctype!r}，可能不是 PDF", file=sys.stderr)
                mode = "ab" if have else "wb"
                t0 = time.time()
                done = have
                with part.open(mode) as f:
                    last = 0.0
                    while True:
                        chunk = resp.read(CHUNK)
                        if not chunk:
                            break
                        f.write(chunk)
                        done += len(chunk)
                        now = time.time()
                        if now - last > 1.0:
                            last = now
                            speed = (done - have) / max(now - t0, 1e-6)
                            if total:
                                pct = done * 100.0 / total
                                print(f"\r  ↓ {pct:5.1f}%  {human(done)}/{human(total)}  "
                                      f"{human(speed)}/s", end="", flush=True)
                            else:
                                print(f"\r  ↓ {human(done)}  {human(speed)}/s",
                                      end="", flush=True)
                print()
        except urllib.error.HTTPError as e:
            code = e.code
            print(f"\n  ✗ 第 {attempt}/{retries} 次失败：HTTP {code}", file=sys.stderr)
            if code == 416 and part.exists():
                # 续传起点已经到达/超过文件末尾：part 若已完整就直接转正，否则删掉重下
                ok, why = head_tail_ok(part)
                size = part.stat().st_size
                size_ok = (not expect_size) or size == expect_size
                if ok and size_ok:
                    print("  ↻ 服务器返回 416：现有 .part 已完整，校验后转正", file=sys.stderr)
                    return _finish(part, out, f"服务器 416，使用已完整 .part（{why}）", size)
                part.unlink(missing_ok=True)
                if attempt < retries:
                    print("    → 现有 .part 不完整，已删除，从头重下", file=sys.stderr)
                    continue
                return 4
            if code in (401, 403):
                print("    → 401/403 说明该资源需要登录态或无权限。本工具不处理登录/凭证；"
                      "请改用用户有权访问的公开链接或本地已有 PDF。", file=sys.stderr)
                return 3
            if attempt < retries:
                time.sleep(min(2 ** attempt, 20))
                continue
            return 3
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as e:
            print(f"\n  ✗ 第 {attempt}/{retries} 次失败：{e}", file=sys.stderr)
            if attempt < retries:
                time.sleep(min(2 ** attempt, 20))
                continue
            return 3

        # ---- 字节数完整性：必须与 Content-Length 一致 ----
        if total is not None and done != total:
            print(f"  ✗ 完整性校验失败：收到 {done} 字节，但 Content-Length 声明 {total} 字节"
                  "（连接可能提前断开）", file=sys.stderr)
            if attempt < retries:
                part.unlink(missing_ok=True)
                print("    → 已删除残片，重试", file=sys.stderr)
                continue
            return 4

        ok, why = head_tail_ok(part)
        size = part.stat().st_size
        if not ok:
            print(f"  ✗ 校验失败：{why}", file=sys.stderr)
            if attempt < retries:
                part.unlink(missing_ok=True)
                print("    → 已删除残片，重试", file=sys.stderr)
                continue
            return 4
        if expect_size and size != expect_size:
            print(f"  ✗ 字节数不符：得到 {size}，期望 {expect_size}", file=sys.stderr)
            if attempt < retries:
                part.unlink(missing_ok=True)
                print("    → 已删除，重试", file=sys.stderr)
                continue
            return 4
        return _finish(part, out, why, size)

    return 3


def main() -> int:
    ap = argparse.ArgumentParser(description="PDF 下载器（断点续传 + 完整性校验）")
    ap.add_argument("url")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--expect-size", type=int, default=None)
    ap.add_argument("--resume", action="store_true", help="断点续传（推荐）")
    ap.add_argument("--header", action="append", default=[],
                    help='额外请求头，形如 "Key: Value"，可重复；不建议在命令行传认证凭证')
    ap.add_argument("--retries", type=int, default=3)
    args = ap.parse_args()

    headers: dict[str, str] = {}
    for h in args.header:
        if ":" not in h:
            print(f'请求头格式应为 "Key: Value"：{h!r}', file=sys.stderr)
            return 2
        k, v = h.split(":", 1)
        headers[k.strip()] = v.strip()
    if any(k.lower() in SENSITIVE_HEADERS for k in headers):
        print("  ⚠️ 你正在通过 --header 传入认证类请求头：它可能留在 shell 历史、进程列表与"
              "Agent 日志中；更安全的做法是使用公开链接或本地已有 PDF。", file=sys.stderr)

    print(f"下载：{args.url}\n   → {args.out}")
    return download(args.url, Path(args.out), headers, args.resume,
                    args.retries, args.expect_size)


if __name__ == "__main__":
    sys.exit(main())
