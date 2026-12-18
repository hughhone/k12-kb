#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""resolve_smartedu.py — 把国家中小学智慧教育平台（smartedu）的资源页面解析成真实 PDF 直链。

仅访问公开元数据镜像（无需登录、不使用任何账号/凭证）：
    https://s-file-{1,2,3}.ykt.cbern.com.cn/zxx/ndrv2/resources/<type>/details/<contentId>.json

本版修改（相对原项目）：
  * 修复文件名清洗正则：不再误把字母 r 替换为下划线，正确替换 Windows 非法字符 \\ / : * ? " < > |
    与控制字符，处理结尾点/空格、超长截断与 Windows 保留设备名；
  * --probe 区分 need_login（仅 401）与 forbidden（403，多为镜像/域名错误）；
  * 错误输出改走 KernelError（中文提示 + 退出码）。

用法：
    python resolve_smartedu.py "<详情页URL>"
    python resolve_smartedu.py "<contentId>" --probe
    python resolve_smartedu.py "<URL>" --type assets_document
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

from wb_common import KernelError, run_main

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"
DETAIL_TYPES = ["tch_material", "assets_document", "elite_lesson", "syncClassroom"]
MIRRORS = ["s-file-1", "s-file-2", "s-file-3"]
BAD_FILENAME_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t\x00-\x1f]')
WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                    *(f"LPT{i}" for i in range(1, 10))}


def extract_content_id(s: str) -> str:
    m = re.search(r"contentId=([0-9a-fA-F-]{36})", s)
    if m:
        return m.group(1)
    m = re.search(r"\b([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                  r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12})\b", s)
    if m:
        return m.group(1)
    raise KernelError(f"在给的内容里找不到 contentId（需要 36 位 UUID）：{s!r}", code=2)


def sanitize_filename(title: str, fallback: str = "textbook", max_len: int = 120) -> str:
    """把书名清洗成 Windows/Linux 都合法的 PDF 文件名（不改变普通中英文字符）。"""
    name = BAD_FILENAME_CHARS.sub("_", str(title or ""))
    name = re.sub(r"\s+", " ", name).strip().strip(".").strip()
    if not name:
        name = fallback
    if name.upper() in WINDOWS_RESERVED:
        name = "_" + name
    if len(name) > max_len:
        name = name[:max_len].rstrip(" .")
    return name + ".pdf"


def fetch_json(url: str, timeout: int = 25):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        if r.status != 200:
            return None
        return json.loads(r.read().decode("utf-8", errors="replace"))


def find_metadata(cid: str, preferred: str | None):
    types = ([preferred] if preferred else []) + [t for t in DETAIL_TYPES if t != preferred]
    for t in types:
        for m in MIRRORS:
            url = f"https://{m}.ykt.cbern.com.cn/zxx/ndrv2/resources/{t}/details/{cid}.json"
            try:
                data = fetch_json(url)
            except Exception:
                data = None
            if data:
                return t, url, data
    return None, None, None


def ascii_url(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((
        parts.scheme, parts.netloc,
        urllib.parse.quote(parts.path, safe="/%"),
        urllib.parse.quote(parts.query, safe="=&%"),
        "",))


def probe(url: str, timeout: int = 20) -> tuple[int, str]:
    """只取前 1KB，判断公开/需要登录。"""
    req = urllib.request.Request(ascii_url(url),
                                 headers={"User-Agent": UA, "Range": "bytes=0-1023"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", "") if e.headers else ""
    except Exception as e:  # 网络问题
        return 0, str(e)[:120]


def probe_info(code: int, ctype: str) -> dict:
    return {"status": code, "content_type": ctype,
            "need_login": code == 401, "forbidden": code == 403}


def main() -> int:
    ap = argparse.ArgumentParser(description="解析 smartedu 教材 PDF 直链（仅公开元数据）")
    ap.add_argument("target", help="详情页 URL 或裸 contentId")
    ap.add_argument("--type", default=None, help="资源类型目录，如 tch_material")
    ap.add_argument("--probe", action="store_true", help="顺手探测是否需要登录")
    args = ap.parse_args()

    cid = extract_content_id(args.target)
    rtype, meta_url, data = find_metadata(cid, args.type)
    if not data:
        print(f"没找到 contentId={cid} 的元数据。\n"
              f"可能资源类型不在默认列表 {DETAIL_TYPES} 里。\n"
              f"做法：打开详情页 → 看网络请求里 "
              f"`/zxx/ndrv2/resources/<TYPE>/details/<id>.json` 的 <TYPE>，"
              f"然后用 --type <TYPE> 重试。", file=sys.stderr)
        return 3

    title = data.get("title") or (data.get("global_title") or {}).get("zh-CN") or cid
    pdfs = []
    for it in data.get("ti_items", []):
        if (it.get("ti_format") or "").lower() != "pdf":
            continue
        for storage in it.get("ti_storages", []):
            path = re.sub(r"^https?://[^/]+", "", storage)
            host = re.sub(r"^https?://([^/]+).*$", r"\1", storage)
            entry = {
                "url": storage,
                "host": host,
                "decoded_path": urllib.parse.unquote(path),
                "size_bytes": it.get("ti_size"),
            }
            if args.probe:
                code, ctype = probe(storage)
                entry["probe"] = probe_info(code, ctype)
            pdfs.append(entry)

    if not pdfs:
        print(f"找到元数据（类型 {rtype}）但没有 PDF 条目。标题：{title!r}", file=sys.stderr)
        return 3

    out = {
        "content_id": cid,
        "resource_type": rtype,
        "metadata_url": meta_url,
        "title": title,
        "pdf_count": len(pdfs),
        "pdfs": pdfs,
        "suggested_filename": sanitize_filename(title),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(run_main(main))
