#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""kb.py — 本地知识库检索与**带出处问答**（零依赖，离线 BM25）。

设计原则只有一条：**宁可说"没找到"，不许编一句。**
三道闸门：
  ① judge  —— 先判能不能答：可靠 / 存疑 / 无
  ② search —— 检索并给出「单元 + 页码 + 逐字原文」，供引用
  ③ verify —— 交付前硬校验草稿里的每条 `[引]` 是否真能落到原文

命令：
  search "<关键词>" [--subject 数学] [--book ...] [--grade 五年级] [--volume 上册]
         [--publisher 沪教版] [--school-system 五四学制] [--top 8] [--json]
  judge  "<问题>"   [同上过滤参数]
  get    <unit_id>
  cite   <unit_id>
  fig    "<图号或关键词>"
  page   <unit_id> --page 89 [--dpi 170] [--backend auto|pymupdf|poppler]
  verify <草稿.md> --question "<原问题>" [--min-cov 0.6] [--min-quote 8]
  stats

本版修改（相对原项目，依据审计报告第 13 节）：
  * verify 不再静默跳过任何 `[引]`：格式错误、行内 [引]、空引文、过短引文（默认 <8 字）均硬失败；
  * 支持多行引文（紧跟在 [引] 行后的非空行合并为引文，直到空行/下一个 [引]/标题）；
  * unit_id 白名单 + units/ 目录边界校验，阻止 `../` 目录穿越；
  * unit_pages 只剥离第一个 frontmatter 块，正文中的 `---` 分隔线不再导致误拒；
  * 相邻页放行仅限“引文跨页边界”，整段引文位于相邻页而页码标错会失败；
  * 问题覆盖率只在去掉引用后的正文上计算，引文本身不能替正文“凑覆盖”；
  * 英文分词支持单字母词；新增教材版本过滤（学科/书名/出版社/年级/册次/学制）；
  * `page` 使用 PDF 后端（PyMuPDF 优先），缺依赖/草稿不存在时给中文错误而非 traceback。

退出码：verify 通过 0 / 不通过 1；其它命令 0 成功、2 参数/文件错、3 找不到、5 依赖错误。
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from pdf_backend import open_pdf
from wb_common import (KernelError, is_under, parse_frontmatter, read_text_utf8,
                       run_main)

CJK = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]+")
WORD = re.compile(r"[a-zA-Z][a-zA-Z0-9]*|\d+(?:\.\d+)?")
PUNCT = re.compile(r"[\s，。、；：？！“”‘’（）《》〈〉【】…—·,.;:?!\"'()\[\]<>/\\|@#$%^&*_+=~`-]+")
CITE_RE = re.compile(r"^\[引\]\s*(\S+)\s+@p(\d+)(?:-(\d+))?\s*::\s*(.*)$")
SAFE_UID = re.compile(r"^[0-9A-Za-z\u4e00-\u9fff][0-9A-Za-z_\u4e00-\u9fff.\-·（）()]*$")
CITE_MIN_NORM = 8          # 引文去空白标点后的最短长度
FILTER_KEYS = ("subject", "book", "publisher", "grade", "volume", "school_system")

K1, B = 1.2, 0.75


# ---------- 文本处理 ----------

def norm(s: str) -> str:
    """引用比对用：去空白与标点，只留文字（容忍排版差异）。"""
    return PUNCT.sub("", s or "")


CJK_GAP = re.compile(r"(?<=[\u3400-\u9fff\uf900-\ufaff])\s+(?=[\u3400-\u9fff\uf900-\ufaff])")


def tokens(text: str) -> list[str]:
    """中文按二元组（+单字兜底），英文数字按词。"""
    text = CJK_GAP.sub("", text or "")
    out: list[str] = []
    for run in CJK.findall(text or ""):
        if len(run) == 1:
            out.append(run)
        else:
            out.extend(run[i:i + 2] for i in range(len(run) - 1))
    out.extend(w.lower() for w in WORD.findall(text or ""))
    return out


# ---------- 语料与索引 ----------

class KB:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.index = self.root / "_index"
        chunks_path = self.index / "chunks.jsonl"
        if not chunks_path.is_file():
            raise KernelError(f"{chunks_path} 不存在，先跑 segment.py 与 build.py", code=2)
        try:
            self.chunks = [json.loads(l) for l in read_text_utf8(chunks_path).splitlines() if l.strip()]
        except Exception as exc:
            raise KernelError(f"读取 {chunks_path} 失败：{exc}", code=2) from exc
        units_path = self.index / "units.json"
        try:
            self.units_meta = (json.loads(read_text_utf8(units_path)).get("units", [])
                               if units_path.exists() else [])
        except Exception as exc:
            raise KernelError(f"读取 {units_path} 失败：{exc}", code=2) from exc
        self.by_id = {u["id"]: u for u in self.units_meta if u.get("id")}
        figs_p = self.index / "figures.json"
        try:
            self.figures = json.loads(read_text_utf8(figs_p)) if figs_p.exists() else []
        except Exception:
            self.figures = []
        self._build()

    def _build(self) -> None:
        self.tf: list[Counter] = []
        self.len: list[int] = []
        self.post: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for i, c in enumerate(self.chunks):
            toks = tokens(c.get("text", "") + " " + c.get("unit_title", ""))
            cnt = Counter(toks)
            self.tf.append(cnt)
            self.len.append(len(toks))
            for t, f in cnt.items():
                self.post[t].append((i, f))
        self.avg = (sum(self.len) / len(self.len)) if self.len else 0.0
        self.N = len(self.chunks)

    def _match(self, chunk: dict, filters: dict) -> bool:
        if not filters:
            return True
        meta = self.by_id.get(chunk.get("unit_id", ""), {})
        for key, want in filters.items():
            if want is None or str(want).strip() == "":
                continue
            val = chunk.get(key)
            if not val:
                val = meta.get(key, "")
            if isinstance(val, list):
                val = " ".join(str(x) for x in val)
            if str(want).strip().lower() not in str(val).lower():
                return False
        return True

    def idf(self, t: str) -> float:
        df = len(self.post.get(t, ()))
        return math.log(1 + (self.N - df + 0.5) / (df + 0.5)) if self.N else 0.0

    def score(self, q: str, subject: str | None = None,
              filters: dict | None = None) -> list[tuple[int, float]]:
        flt = dict(filters or {})
        if subject and not flt.get("subject"):
            flt["subject"] = subject
        qt = Counter(tokens(q))
        if not qt:
            return []
        res: list[tuple[int, float]] = []
        for i, c in enumerate(self.chunks):
            if not self._match(c, flt):
                continue
            s = 0.0
            cl = self.len[i] or 1
            for t, qf in qt.items():
                f = self.tf[i].get(t, 0)
                if not f:
                    continue
                s += self.idf(t) * (f * (K1 + 1)) / (f + K1 * (1 - B + B * cl / (self.avg or 1))) * qf
            if s > 0:
                res.append((i, s))
        res.sort(key=lambda x: -x[1])
        return res

    QUESTION_STOP = re.compile(
        r"(什么|怎么|怎样|如何|哪些|哪个|哪种|是否|多少|为何|为什么|请问|一下|这个|那个|"
        r"可以|需要|告诉|帮我|解释|说说|讲讲|看看|区别|关系|意思|含义|指的是|是指|"
        r"是什|么性|质的|的运|么意|有哪|有什)")

    def content_tokens(self, q: str) -> list[str]:
        """问题里的"实词"：在语料词表中出现、且不是疑问/指令词。"""
        toks = [t for t in tokens(q) if t in self.post and not self.QUESTION_STOP.search(t)]
        return toks or tokens(q)

    def unit_scores(self, q: str, subject: str | None = None,
                    filters: dict | None = None) -> dict[str, float]:
        agg: dict[str, float] = defaultdict(float)
        for i, s in self.score(q, subject=subject, filters=filters)[:60]:
            c = self.chunks[i]
            agg[c["unit_id"]] = max(agg[c["unit_id"]], s)
        return dict(sorted(agg.items(), key=lambda kv: -kv[1]))

    def judge(self, q: str, subject: str | None = None, filters: dict | None = None,
              min_rel: float = 0.22, min_cov: float = 0.5, min_margin: float = 0.12) -> dict:
        """唯一判定实现：可靠 / 存疑 / 无。cmd_judge 和 eval 都调这里。"""
        us = self.unit_scores(q, subject=subject, filters=filters)
        if not us:
            return {"verdict": "无", "top": [], "rel": 0.0, "cov": 0.0, "margin": 0.0,
                    "content_tokens": []}
        items = list(us.items())
        top1 = items[0][1]
        top2 = items[1][1] if len(items) > 1 else 0.0
        ct = [t for t in self.content_tokens(q) if t in self.post]
        qt = set(ct)
        u1 = [c for c in self.chunks if c["unit_id"] == items[0][0]]
        hit = {t for t in qt if any(t in tokens(c.get("text", "") + " " + c.get("unit_title", "")) for c in u1)}
        cov = sum(self.idf(t) for t in hit) / (sum(self.idf(t) for t in qt) or 1.0)
        rel = top1 / ((sum(self.idf(t) for t in qt) or 1.0) * (K1 + 1))
        margin = (top1 - top2) / top1 if top1 else 0.0
        if not ct or rel < min_rel:
            verdict = "无"
        elif cov < min_cov or (len(items) > 1 and margin < min_margin):
            verdict = "存疑"
        else:
            verdict = "可靠"
        return {"verdict": verdict, "top": items[:3], "rel": rel, "cov": cov,
                "margin": margin, "content_tokens": ct}


# ---------- 单元正文与路径白名单 ----------

def unit_file_path(kb: KB, uid: str) -> Path:
    """把 unit_id 解析为 units/ 目录内的 md 路径；非法 id 或越界直接报错。"""
    if not isinstance(uid, str) or not SAFE_UID.match(uid) or ".." in uid:
        raise KernelError(f"非法 unit_id（只允许字母/数字/中文/._-，禁止路径分隔符与 ..）：{uid!r}", code=1)
    units_dir = (kb.root / "units").resolve()
    meta = kb.by_id.get(uid)
    rel = meta.get("file") if meta and meta.get("file") else f"units/{uid}.md"
    p = (kb.root / rel).resolve()
    if not is_under(p, units_dir) or p == units_dir:
        raise KernelError(f"unit_id 路径越界（不在 units/ 目录内）：{uid!r}", code=1)
    return p


def unit_pages(kb: KB, uid: str) -> dict[int, str]:
    """读单元 md，返回 {书上页码: 该页正文}。只剥离第一个 frontmatter 块。"""
    try:
        p = unit_file_path(kb, uid)
    except KernelError:
        return {}
    if not p.is_file():
        return {}
    try:
        text = read_text_utf8(p)
    except OSError:
        return {}
    _, body = parse_frontmatter(text)
    out: dict[int, str] = {}
    cur, buf = None, []
    for line in body.splitlines():
        m = re.match(r"^<!--\s*p\.(\d+)", line.strip())
        if m:
            if cur is not None:
                out[cur] = "\n".join(buf)
            cur, buf = int(m.group(1)), []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        out[cur] = "\n".join(buf)
    return out


def unit_meta(kb: KB, uid: str) -> dict:
    """单元元信息：优先索引，缺字段时回落到读 md frontmatter。"""
    m = dict(kb.by_id.get(uid, {}))
    if m.get("source_file") and m.get("source_pages"):
        return m
    try:
        p = unit_file_path(kb, uid)
    except KernelError:
        return m
    if not p.is_file():
        return m
    try:
        fm, _ = parse_frontmatter(read_text_utf8(p))
    except OSError:
        return m
    for k, v in fm.items():
        if not m.get(k):
            m[k] = v
    return m


def source_paths(kb: KB, uid: str) -> list[Path]:
    """单元 frontmatter 的 source_file：依次尝试 cwd / kb 根 / kb 上级 / ~ 展开。"""
    meta = unit_meta(kb, uid)
    sf = str(meta.get("source_file", "") or "").strip()
    if not sf:
        return []
    cands = [Path(sf), kb.root / sf, kb.root.parent / sf, Path(sf).expanduser()]
    seen, out = set(), []
    for p in cands:
        try:
            key = str(p.resolve()).lower()
        except OSError:
            continue
        if p.is_file() and key not in seen:
            seen.add(key)
            out.append(p)
    return out


def _first_page(s: str) -> int:
    s = str(s or "").split(",")[0]
    m = re.match(r"^\s*(\d+)", s)
    return int(m.group(1)) if m else 0


def _page_in_spec(page: int, spec: str) -> bool:
    for part in str(spec or "").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            if a.strip().isdigit() and b.strip().isdigit() and int(a) <= page <= int(b):
                return True
        elif part.isdigit() and int(part) == page:
            return True
    return False


# ---------- 引用解析与校验 ----------

def parse_citations(text: str, min_quote: int = CITE_MIN_NORM) -> tuple[list[dict], list[str], str]:
    """解析草稿中的全部 `[引]`。

    返回 (cites, errors, answer_text)。
    规则：
      * 任何以 `[引]` 开头的行都必须符合 `[引] <unit_id> @p<页码> :: <原文>`，否则记入 errors；
      * `[引]` 不允许出现在行中/续行里；
      * 紧跟在 [引] 行之后、直到空行/下一个 [引]/Markdown 标题之前的非空行，视为该条引文的续行；
      * 引文去空白标点后为空或短于 min_quote 记入 errors。
    """
    lines = text.splitlines()
    cites: list[dict] = []
    errors: list[str] = []
    answer_lines: list[str] = []
    i, n = 0, len(lines)
    while i < n:
        raw = lines[i]
        stripped = raw.strip()
        if stripped.startswith("[引]"):
            m = CITE_RE.match(stripped)
            if not m:
                errors.append(
                    f"第 {i + 1} 行 [引] 格式错误：{stripped[:60]!r}"
                    "（必须为 `[引] <unit_id> @p<页码> :: <逐字原文>`，三个字段齐全且不能省 ::）"
                )
                i += 1
                continue
            uid, page_s, page_e, first_quote = m.group(1), m.group(2), m.group(3), m.group(4)
            parts = [first_quote.strip()] if first_quote.strip() else []
            j = i + 1
            while j < n:
                ns = lines[j].strip()
                if ns == "" or ns.startswith("[引]") or ns.startswith("#"):
                    break
                if "[引]" in ns:
                    errors.append(f"第 {j + 1} 行 [引] 必须独占行首，不能出现在续行/正文中")
                    j += 1
                    break
                parts.append(ns)
                j += 1
            quote = "\n".join(parts).strip()
            qn = norm(quote)
            if not qn:
                errors.append(f"第 {i + 1} 行 [引] 引文为空：{stripped[:60]!r}")
            elif len(qn) < min_quote:
                errors.append(
                    f"第 {i + 1} 行 [引] 引文过短（去空白标点后 {len(qn)} 字 < {min_quote}）：{quote[:30]!r}"
                )
            else:
                page = int(page_s)
                end = int(page_e) if page_e else page
                if end < page:
                    errors.append(f"第 {i + 1} 行 [引] 页码范围写反：@p{page}-{end}")
                else:
                    cites.append({"unit_id": uid, "page": page, "page_end": end,
                                  "quote": quote, "line": i + 1})
            i = j if j > i else i + 1
            continue
        if "[引]" in stripped:
            errors.append(f"第 {i + 1} 行 [引] 必须独占行首（格式：`[引] <unit_id> @p<页码> :: <原文>`）")
        answer_lines.append(raw)
        i += 1
    return cites, errors, "\n".join(answer_lines)


def _cross_page_hit(qn: str, prev: str | None, cur: str, nxt: str | None) -> bool:
    """仅当引文跨“上一页|当前页”或“当前页|下一页”边界时返回 True。"""
    for a, b in ((prev, cur), (cur, nxt)):
        if not a or not b:
            continue
        na, nb = norm(a), norm(b)
        both = na + nb
        start = 0
        while True:
            pos = both.find(qn, start)
            if pos < 0:
                break
            if pos < len(na) and pos + len(qn) > len(na):
                return True
            start = pos + 1
    return False


# ---------- 命令 ----------

def cmd_search(kb: KB, q: str, filters: dict, top: int, as_json: bool) -> int:
    scored = kb.score(q, filters=filters)
    if not scored:
        print(f"没有命中：{q!r}", file=sys.stderr)
        return 3
    seen, rows = Counter(), []
    for i, s in scored:
        c = kb.chunks[i]
        if seen[c["unit_id"]] >= 2:
            continue
        seen[c["unit_id"]] += 1
        rows.append((c, s))
        if len(rows) >= top:
            break
    if as_json:
        print(json.dumps([{"score": round(s, 2), **c} for c, s in rows],
                         ensure_ascii=False, indent=1))
        return 0
    for c, s in rows:
        print(f"\n[{s:6.2f}] {c['unit_id']}  @p{c['page']}")
        print(f"         {c['unit_title']}" + (f" · {c['chapter']}" if c.get("chapter") else ""))
        snippet = re.sub(r"\s+", " ", c["text"])[:220]
        print(f"         {snippet}")
    print("\n提示：引用写 `[引] <unit_id> @p<页码> :: <逐字原文>`")
    return 0


def cmd_judge(kb: KB, q: str, filters: dict) -> int:
    j = kb.judge(q, filters=filters)
    if j["verdict"] == "无" and not j["top"]:
        print("判定：无　　这条问题在本地知识库里没有依据 → 只能回答「本地资料没有」。")
        return 0
    print(f"判定：{j['verdict']}　(相关度 {j['rel']:.0%}，加权覆盖 {j['cov']:.0%}，"
          f"与第二名差 {j['margin']:.0%})")
    print(f"首选单元：{j['top'][0][0]}  {kb.by_id.get(j['top'][0][0], {}).get('title', '')}")
    for uid, sc in j["top"]:
        m = kb.by_id.get(uid, {})
        print(f"  {sc:6.2f}  {uid}  @p{m.get('source_pages', '?')}  {m.get('title', '')}")
    if j["verdict"] == "无":
        print("\n→ 只能回答「本地资料没有这部分内容」，可给常识但必须标 ⚠️ 非本地资料。")
    elif j["verdict"] == "存疑":
        print("\n→ 有多个相近候选，必须逐条给页码说明，不许只挑一个当定论。")
    else:
        print("\n→ 可以答，但每个结论都要配 [引] 并在交付前跑 verify。")
    return 0


def cmd_get(kb: KB, uid: str) -> int:
    m = kb.by_id.get(uid)
    if not m:
        print(f"没有这个单元：{uid}", file=sys.stderr)
        return 3
    p = unit_file_path(kb, uid)
    if not p.is_file():
        print(f"单元文件不存在：{p}", file=sys.stderr)
        return 3
    print(read_text_utf8(p))
    return 0


def cmd_cite(kb: KB, uid: str) -> int:
    m = unit_meta(kb, uid)
    if not m:
        print(f"没有这个单元：{uid}", file=sys.stderr)
        return 3
    paths = source_paths(kb, uid)
    try:
        unit_file = str(unit_file_path(kb, uid).resolve())
    except KernelError:
        unit_file = ""
    print(json.dumps({
        "unit_id": uid,
        "title": m.get("title"),
        "chapter": m.get("chapter"),
        "source_file": m.get("source_file"),
        "pdf_pages": m.get("pdf_pages"),
        "source_pages": m.get("source_pages"),
        "abs_paths": [str(p.resolve()) for p in paths],
        "file_url": [p.resolve().as_uri() for p in paths],
        "unit_file": unit_file,
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_fig(kb: KB, q: str) -> int:
    if not kb.figures:
        print("这个库里没有图索引（figures.json 不存在或为空）", file=sys.stderr)
        return 3
    qq = q.strip()
    hits = [f for f in kb.figures
            if qq in f.get("fig_id", "") or qq in f.get("caption", "")
            or (f.get("unit_id") and qq in f["unit_id"])]
    if not hits:
        print(f"没找到图：{qq}", file=sys.stderr)
        return 3
    for f in hits[:12]:
        print(f"{f.get('fig_id', ''):<14} p.{f.get('printed_page', '?'):<5} "
              f"(pdf {f.get('pdf_page', '?')}) {f.get('unit_id', ''):<28} "
              f"{str(f.get('caption', ''))[:60]}")
        print(f"                 {kb.root / f.get('file', '')}")
    return 0


def cmd_page(kb: KB, uid: str, page: int | None, dpi: int, backend: str) -> int:
    unit_file_path(kb, uid)  # 先校验 unit_id 合法性（目录穿越拦截）
    m = unit_meta(kb, uid)
    if not m:
        print(f"没有这个单元：{uid}", file=sys.stderr)
        return 3
    paths = source_paths(kb, uid)
    if not paths:
        print(f"找不到单元 {uid} 的源 PDF（frontmatter.source_file={m.get('source_file')!r}）",
              file=sys.stderr)
        return 3
    pdf = paths[0]
    if page is None:
        print(f"该单元覆盖书上第 {m.get('source_pages')} 页（pdf {m.get('pdf_pages')}），"
              f"用 --page 指定要渲染的书上页码", file=sys.stderr)
        return 2
    if m.get("source_pages") and not _page_in_spec(page, m.get("source_pages")):
        print(f"第 {page} 页不在该单元的 source_pages={m.get('source_pages')} 范围内",
              file=sys.stderr)
        return 2
    off = _first_page(m.get("pdf_pages", "0")) - _first_page(m.get("source_pages", "0"))
    pdf_page = page + off
    if pdf_page < 1:
        print(f"换算出的 PDF 物理页非法：{pdf_page}（检查 pdf_pages/source_pages 与 printed_offset）",
              file=sys.stderr)
        return 2
    cache = kb.root / "_cache" / "pages"
    cache.mkdir(parents=True, exist_ok=True)
    out = cache / f"{uid}-p{page}.png"
    if not out.exists():
        doc = open_pdf(pdf, backend)
        try:
            doc.render(pdf_page, dpi, out, gray=False)
        finally:
            doc.close()
    if out.exists():
        print(out)
        return 0
    print(f"渲染失败：{pdf} 第 {pdf_page} 页", file=sys.stderr)
    return 3


def cmd_verify(kb: KB, draft: Path, question: str | None, min_cov: float,
               min_quote: int = CITE_MIN_NORM) -> int:
    if not draft.is_file():
        print(f"错误：找不到草稿文件：{draft}", file=sys.stderr)
        return 2
    text = read_text_utf8(draft)
    cites, parse_errors, answer_text = parse_citations(text, min_quote=min_quote)
    print(f"引用核验：{draft.name}（原问题：{(question or '')[:40]}…）")
    if parse_errors:
        print(f"❌ [引] 格式错误 {len(parse_errors)} 处（格式错误一律不通过）：")
        for err in parse_errors:
            print(f"   - {err}")
    if not cites and not parse_errors:
        print("❌ 一处 [引] 都没有 —— 无出处不许交付")
        return 1

    fails: list[str] = list(parse_errors)
    units = set()
    low_ocr_warned = set()
    for c in cites:
        uid, page, quote, line = c["unit_id"], c["page"], c["quote"], c["line"]
        units.add(uid)
        try:
            upath = unit_file_path(kb, uid)
        except KernelError as exc:
            fails.append(f"第 {line} 行：{exc}")
            continue
        if not upath.is_file():
            fails.append(f"第 {line} 行：单元不存在：{uid}")
            continue
        pages = unit_pages(kb, uid)
        if not pages:
            fails.append(f"第 {line} 行：读不到单元正文：{uid}")
            continue
        got = pages.get(page)
        if got is None:
            keys = sorted(pages)
            fails.append(f"第 {line} 行：{uid} 没有第 {page} 页"
                         f"（该单元覆盖 {keys[:1]}–{keys[-1:]}）")
            continue
        qn = norm(quote)
        if qn in norm(got):
            pass
        elif _cross_page_hit(qn, pages.get(page - 1), got, pages.get(page + 1)):
            print(f"  ⚠️ 第 {line} 行：{uid} @p{page} 引文跨页，已在相邻页边界命中（请人工核对页码）")
        else:
            fails.append(f"第 {line} 行：{uid} @p{page} 引文对不上原文：{quote[:40]!r}")
        meta = unit_meta(kb, uid)
        if meta.get("ocr_quality") == "low" and uid not in low_ocr_warned:
            low_ocr_warned.add(uid)
            print(f"  ⚠️ 单元 {uid} 标记为低质量 OCR：引文校验基于 OCR 文本，请对照原书页核对")

    print(f"  引用 {len(cites)} 处，涉及单元 {len(units)} 个")
    if question:
        qt = set(kb.content_tokens(question))
        answer_norm = norm(answer_text).lower()
        hit = [t for t in qt if t.lower() in answer_norm]
        cov = len(hit) / max(len(qt), 1)
        print(f"  问题覆盖（仅统计非引用正文）：{cov:.0%}")
        if cov < min_cov:
            missing = [t for t in qt if t.lower() not in answer_norm][:8]
            fails.append(f"正文没有覆盖问题的核心概念（覆盖率 {cov:.0%}，缺 {missing}）"
                         " —— 属于答非所问")
    if fails:
        print(f"  ❌ 不通过（{len(fails)} 条硬错误）：")
        for f in fails[:12]:
            print(f"     - {f}")
        return 1
    print("  ✅ 通过：所有 [引] 都能落到所引页原文（仅校验引文出处，不校验正文推理）")
    return 0


def cmd_stats(kb: KB) -> int:
    p = kb.index / "stats.json"
    if p.exists():
        print(read_text_utf8(p))
    else:
        print(json.dumps({"units": len(kb.units_meta), "chunks": len(kb.chunks),
                          "figures": len(kb.figures)}, ensure_ascii=False, indent=2))
    subs = Counter(u.get("subject", "?") for u in kb.units_meta)
    print("学科分布：" + "，".join(f"{k} {v}" for k, v in subs.most_common()))
    return 0


def _add_filter_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--subject", default=None, help="学科包含匹配，如 数学")
    p.add_argument("--book", default=None, help="书名包含匹配")
    p.add_argument("--publisher", default=None, help="出版社包含匹配，如 沪教版")
    p.add_argument("--grade", default=None, help="年级包含匹配，如 五年级")
    p.add_argument("--volume", default=None, help="册次包含匹配，如 上册")
    p.add_argument("--school-system", dest="school_system", default=None,
                   help="学制包含匹配，如 五四学制")


def _filters_from(args) -> dict:
    return {k: getattr(args, k) for k in FILTER_KEYS if getattr(args, k, None)}


def main() -> int:
    ap = argparse.ArgumentParser(description="本地知识库检索 + 带出处问答闸门")
    ap.add_argument("--kb", default="kb", help="知识库根目录（含 units/ 和 _index/）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("search")
    s.add_argument("q")
    _add_filter_args(s)
    s.add_argument("--top", type=int, default=8)
    s.add_argument("--json", action="store_true")
    j = sub.add_parser("judge")
    j.add_argument("q")
    _add_filter_args(j)
    g = sub.add_parser("get"); g.add_argument("unit_id")
    c = sub.add_parser("cite"); c.add_argument("unit_id")
    f = sub.add_parser("fig"); f.add_argument("q")
    pg = sub.add_parser("page"); pg.add_argument("unit_id")
    pg.add_argument("--page", type=int, default=None)
    pg.add_argument("--dpi", type=int, default=170)
    pg.add_argument("--backend", choices=["auto", "pymupdf", "poppler"], default="auto")
    v = sub.add_parser("verify"); v.add_argument("draft")
    v.add_argument("--question", default=None)
    v.add_argument("--min-cov", type=float, default=0.6)
    v.add_argument("--min-quote", type=int, default=CITE_MIN_NORM,
                   help="引文去空白标点后的最短长度（默认 8）")
    sub.add_parser("stats")

    args = ap.parse_args()
    root = Path(args.kb)
    if not (root / "_index" / "chunks.jsonl").exists():
        print(f"{root}/_index/chunks.jsonl 不存在，先跑 pdf-to-kb 流程（extract → segment → build）",
              file=sys.stderr)
        return 2
    kb = KB(root)

    if args.cmd == "search":
        return cmd_search(kb, args.q, _filters_from(args), args.top, args.json)
    if args.cmd == "judge":
        return cmd_judge(kb, args.q, _filters_from(args))
    if args.cmd == "get":
        return cmd_get(kb, args.unit_id)
    if args.cmd == "cite":
        return cmd_cite(kb, args.unit_id)
    if args.cmd == "fig":
        return cmd_fig(kb, args.q)
    if args.cmd == "page":
        return cmd_page(kb, args.unit_id, args.page, args.dpi, args.backend)
    if args.cmd == "verify":
        return cmd_verify(kb, Path(args.draft), args.question, args.min_cov, args.min_quote)
    return cmd_stats(kb)


if __name__ == "__main__":
    sys.exit(run_main(main))
