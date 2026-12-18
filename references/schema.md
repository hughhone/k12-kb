# 知识单元与清单规范

本文件描述 `extract.py → segment.py → build.py → kb.py` 之间的数据契约。原项目字段全部保留，新增字段均为可选扩展，旧知识库（无新字段）仍可被 `kb.py` 读取与检索。

## 1. 清单 manifest（JSON 或 YAML）

```json
{
  "book": {
    "id": "sh-math-5a-hujiao",
    "title": "数学 五年级上册（沪教版）",
    "subject": "数学",
    "publisher": "上海教育出版社",
    "grade": "五年级",
    "volume": "上册",
    "school_system": "五四学制",
    "pdf": "教材/数学/五年级上册/数学五上.pdf",
    "printed_offset": 0
  },
  "units": [
    {
      "id": "沪教数学五上-第一单元",
      "title": "第一单元 小数乘法",
      "chapter": "第一单元",
      "pdf_pages": [1, 2, 3],
      "tags": ["小数", "乘法"]
    }
  ]
}
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `book.title` | 推荐 | 书名，写入 frontmatter `book` 与 chunks，可用于 `--book` 过滤 |
| `book.subject` | 推荐 | 学科，用于 `--subject` 过滤 |
| `book.publisher` | 可选（新增） | 出版社/版本，如“上海教育出版社”“沪教版”，写入 frontmatter 与 chunks，用于 `--publisher` 过滤 |
| `book.grade` | 可选（新增） | 年级，如“五年级”，用于 `--grade` 过滤 |
| `book.volume` | 可选（新增） | 册次，如“上册”“下册”“全一册”，用于 `--volume` 过滤 |
| `book.school_system` | 可选（新增） | 学制，如“五四学制”“六三学制”，用于 `--school-system` 过滤 |
| `book.pdf` | 推荐 | 源 PDF 路径；`kb.py cite/page` 用它定位原文件。相对路径依次按当前目录、kb 根目录、kb 上级目录查找，建议写绝对路径或放到 kb 上级的 `教材/` 下 |
| `book.printed_offset` | 可选 | 书上页 = PDF 物理页 − offset；不填则沿用 `extract.py --printed-offset`，再没有则视为 0 |
| `units[].id` | ✅ | 单元唯一标识，也是 `[引]` 里的 `unit_id`。不要包含 `/ \ : ..` 或空格；建议“版本-学段-单元” |
| `units[].title` / `chapter` / `tags` | 推荐 | 标题、章节、主题词（tags 会写入 chunks，但检索主权重仍来自正文与标题） |
| `units[].pdf_pages` | ✅ | 该单元覆盖的 **PDF 物理页**整数数组（从 1 开始）；越界/空页在构建时跳过并计入质量评估 |

> manifest 里的单元决定 `units.json`。`build.py` 只索引 `units.json` 登记过的 md，清单删改后旧的 `units/*.md` 即使还在磁盘上也不会进入索引（会告警）。

## 2. 单元 md

```markdown
---
id: "沪教数学五上-第一单元"
title: "第一单元 小数乘法"
subject: "数学"
book: "数学 五年级上册（沪教版）"
publisher: "上海教育出版社"
grade: "五年级"
volume: "上册"
school_system: "五四学制"
chapter: "第一单元"
source_file: "教材/数学/五年级上册/数学五上.pdf"
pdf_pages: "1-3"
source_pages: "1-3"
tags: ["小数", "乘法"]
ocr_quality: "high"
updated: "2026-12-18"
---

# 第一单元 小数乘法

<!-- p.1 (pdf 1) -->
（该页正文）
```

| 字段 | 必填 | 含义 |
|---|---|---|
| `id` / `title` / `source_file` / `pdf_pages` | ✅ | `build.py --verify` 必填字段，缺任一 exit 3 |
| `subject` / `book` / `publisher` / `grade` / `volume` / `school_system` | 可选 | 教材版本文本，供 `kb.py` 过滤；`publisher/grade/volume/school_system` 仅当 manifest 提供时写出 |
| `chapter` | 可选 | 章节号/名称 |
| `source_pages` | 可选 | 书上印刷页范围（`[引] @p` 用这个）；页范围写法 `a-b` 或 `3-5,9,12-14` |
| `tags` | 可选 | 主题词列表 |
| `ocr_quality` | 可选 | `high` / `medium` / `low`；见下 |
| `updated` | 可选 | 生成日期 |

**页锚点**（`verify` 的定位依据）：`<!-- p.<书上页> (pdf <物理页>) -->`。删掉后该页无法被引用校验。锚点前的内容（`# 标题`）不会进入 chunk 索引。

**`ocr_quality` 规则**（本版修复）：对单元覆盖的页统计 `ocr_pages`（`pages.json` 中 `source == "ocr"` 的页）与 `empty_pages`（无文本或文件缺失的页）：
- `high`：`ocr_pages == 0` 且 `empty_pages == 0`（全部文字层/非空页）；
- `low`：`ocr_pages >= 50%` 或 `empty_pages >= 50%`（含整单元为空的情况）；
- `medium`：其余。

`low` 单元在 `verify` 时会打印“引文校验基于 OCR 文本，请对照原书页”，但不会自动判失败。

## 3. `pages.json`（extract 产物，兼容扩展）

```json
[{"pdf_page": 1, "printed_page": 1, "chars": 812, "source": "text"}]
```

- `source`：`text` / `ocr`（重新抽取时复用缓存也保留真实来源，另带 `"cached": true`）；
- 新增可选字段 `"ocr_pending": true`：该页需要 OCR 但当前没有可用 OCR 引擎，等待安装/指定 OCR 后重跑；
- `meta.json` 新增 `backend`、`ocr_available`、`ocr_lang`、`pdf_size`、`pdf_mtime_ns`、`ocr_pending_pages`、`counts.pending_ocr`。PDF 内容或 OCR/后端配置变化时缓存自动失效。

## 4. `chunks.jsonl`（build 产物，兼容扩展）

每行一个 JSON，原字段 `id / unit_id / unit_title / chapter / page / pdf_page / heading / text` 不变，新增：
`subject / book / publisher / grade / volume / school_system / tags / ocr_quality`。

## 5. `kb.py` 过滤与阈值

- 过滤参数（`search`/`judge`）：`--subject --book --publisher --grade --volume --school-system`，包含匹配、不区分大小写。
- `verify` 参数：`--min-cov`（默认 0.6）、`--min-quote`（默认 8，去空白标点后最短引文字数）。
