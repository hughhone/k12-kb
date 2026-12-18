---
name: k12-kb
description: '中小学教材本地知识库内核：把合法取得的教材 PDF 逐页抽取成带页码锚点的知识单元，构建 BM25 检索索引，并用 judge、search、verify 对回答做程序化引用校验。当用户要导入教材 PDF、建立教材知识库、查询知识点或原句出自哪一页、核对答案是否有教材原文依据时使用本技能。'
license: MIT
agent_created: true
---

# k12-kb — 教材本地知识库内核（WorkBuddy 适配版）

本技能基于开源项目 `yuna78/cn-k12-textbook-skills`（MIT）修改，只负责**教材获取、PDF 解析、知识库构建、检索与引用验证**；教学与学习管理由后续的 `g5-tutor` 技能负责，不在本技能范围内。

## 路径与环境约定

- **技能根目录**：本 `SKILL.md` 所在文件夹。下文命令里的 `$SKILL_ROOT` 均指该绝对路径；调用脚本一律写绝对路径，不依赖当前工作目录。
- **数据目录**：所有教材、清单、中间产物、知识库都放在工作区下的数据目录（例如 `<工作区>\教材数据\`），**不要放进技能目录**。
- **Python**：WorkBuddy 自带 `python`（3.13+）。PDF 默认后端为 **PyMuPDF**（WorkBuddy 环境已内置，无需安装 Poppler）。
- **可选依赖**：Poppler（`pdfinfo/pdftotext/pdftoppm/pdfimages`）与 Tesseract（含 `chi_sim`）都**不是必需**；没有它们时文本型 PDF 仍可正常建库，扫描页会标记为 `ocr_pending`。不要擅自安装系统软件；需要时先告知用户。
- 所有命令输出为 UTF-8；退出码：0 成功、1 verify 不通过、2 参数/文件问题、3 找不到、4 无可抽取文字、5 依赖或后端错误。

推荐数据布局（可自行调整，命令行参数显式指定即可）：

```
<工作区>/教材数据/
├── 教材/<学科>/<年级册次>/book.pdf
├── manifests/<book>.json
├── work/<book>/            # extract 中间产物：_text/ pages.json meta.json
└── kb/<book>/              # units/*.md、_index/*.json、figures/、_cache/
```

## 四步建库流水线

```bash
# 1) 逐页抽取文本（默认 PyMuPDF；也可 --backend poppler；扫描页自动尝试 OCR）
python "<SKILL_ROOT>/scripts/extract.py" "<数据>/教材/数学/五年级上册/book.pdf" \
       --out "<数据>/work/数学五上" --backend auto --ocr auto
#    书上页码 ≠ PDF 物理页时：--printed-offset 10（PDF 第 11 页 = 书上第 1 页）
#    纯文字层、不想 OCR：加 --ocr none

# 2) 按清单切知识单元（推荐；清单字段见 references/schema.md）
python "<SKILL_ROOT>/scripts/segment.py" --work "<数据>/work/数学五上" \
       --manifest "<数据>/manifests/数学五上.json" --out "<数据>/kb/数学五上"

# 3) 抽图 + 图题索引（默认 PyMuPDF；扫描页可加 --render-scan）
python "<SKILL_ROOT>/scripts/figures.py" --pdf "<数据>/教材/数学/五年级上册/book.pdf" \
       --work "<数据>/work/数学五上" --kb "<数据>/kb/数学五上"

# 4) 建检索索引 + frontmatter 自检
python "<SKILL_ROOT>/scripts/build.py" --kb "<数据>/kb/数学五上" --verify
```

## 问答与引用闸门（交付前必跑）

```bash
KB="python \"<SKILL_ROOT>/scripts/kb.py\" --kb \"<数据>/kb/数学五上\""

# ① 先判能不能答：可靠 / 存疑 / 无
$KB judge "小数乘法怎么计算" --subject 数学 --grade 五年级 --volume 上册
# ② 检索原文（可换 2-3 种关键词）；get 读单元全文；cite 看源文件与页码
$KB search "小数 乘法 小数点" --top 6
$KB get "沪教数学五上-第一单元"
$KB cite "沪教数学五上-第一单元"
# ③ 图与页面：图号/图题/单元定位；按需渲染原页 PNG
$KB fig "图1-2"
$KB page "沪教数学五上-第一单元" --page 12
# ④ 写草稿（格式见下）后硬校验：exit 1 = 不许交付
$KB verify "<工作区>/drafts/answer.md" --question "小数乘法怎么计算"
```

**教材版本过滤参数**（`search` / `judge` 均支持）：`--subject`、`--book`、`--publisher`、`--grade`、`--volume`、`--school-system`，均为包含匹配（不区分大小写）。

### `[引]` 格式与硬规则

```markdown
小数乘整数，先按整数乘法算出积，再看因数中一共有几位小数。

[引] 沪教数学五上-第一单元 @p12 :: 小数乘整数的计算方法：先按整数乘法算出积，再看因数中一共有几位小数
```

- `[引] <unit_id> @p<书上页码> :: <逐字原文>`，三个字段必须齐全；`[引]` 必须独占行首。
- 引文去空白/标点后至少 8 个字（可用 `--min-quote` 调整），必须是该页原文的**连续子串**；字不能改。
- **多行引文**：紧跟在 `[引]` 行后的非空行会合并为同一条引文，直到空行、下一个 `[引]` 或 Markdown 标题为止。因此**引用之后如果还要写正文，请先空一行**。
- 任何以 `[引]` 开头但格式不对的行（缺 `::`、缺 `@p`、行内出现 `[引]`、引文为空/过短）都会让 verify **直接失败**，不会跳过。
- verify 只验证“引文确实出现在所引页的知识库文本里”，不判断正文推理是否正确；扫描件低质量 OCR 的单元会提示“请对照原书页”。
- 问题覆盖率只统计去掉引用后的正文：正文必须自己覆盖问题实词（默认 ≥60%），不能靠引文凑覆盖。

`judge` 三档处置（详见 `references/gates.md`）：

| judge 结果 | 允许怎么答 |
|---|---|
| 可靠 | 正常答 + 每条结论配 `[引]` + verify 通过 |
| 存疑 | 列出多个候选、逐条给页码，不许下单一结论 |
| 无 | 只说“本地资料没有”；给常识必须标 `⚠️ 非本地资料` |

`judge` 判可靠但 `verify` 不通过 → **以 verify 为准，拒答**。

## 常见故障与处理

| 现象 | 原因 / 处理 |
|---|---|
| `没有可用的 PDF 后端` | 当前 Python 无 `pymupdf` 且无 Poppler；在 WorkBuddy 自带 Python 运行，或安装 `pymupdf` / Poppler 后重试 |
| 退出码 4、提示“待 OCR” | 纯扫描教材且未找到 OCR 引擎；页面已标 `ocr_pending`。安装 Tesseract（含 `chi_sim`）后重跑同一命令，或用 `--ocr-cmd "<命令> {img} {out}"` 接入自定义 OCR |
| `pdf_pages` 与书上页码差一截 | 校准 `--printed-offset` 或 manifest 的 `book.printed_offset`（书上页 = PDF 页 − offset） |
| 单元字数明显偏少 | 该单元可能只是章节扉页；整章都少则检查 manifest 的 `pdf_pages` 与 `ocr_quality` |
| `build.py --verify` 报缺 frontmatter 字段 | 必填 `id/title/source_file/pdf_pages`；按 `references/schema.md` 补齐 |
| 修改清单后旧单元还在 | `build.py` 只索引 `_index/units.json` 登记过的单元，旧 md 会被忽略并告警；确认后可手动清理 `units/` 中未登记的旧文件 |
| 英文/单词检索不到 | 当前为中文二元组+英文词级 BM25，不做词形还原；换用教材原词或 `get` 看整单元 |

## 边界与合规

- 只处理用户自己提供、且用户有权访问的教材 PDF；MIT 许可只覆盖代码，不覆盖教材内容。
- 不绕过付费墙、不破解 DRM、不批量爬站；本技能不包含登录态抓取功能（原项目的浏览器注入脚本已移除）。
- 下载后的教材与知识库仅供个人学习，不要公开分发。

## 参考资料

- `references/schema.md` — 单元 frontmatter 字段（含出版社/年级/册次/学制）、页锚点、`ocr_quality` 规则
- `references/gates.md` — judge 判定矩阵、verify 硬规则、阈值标定顺序
- `references/sources.md` — smartedu 公开元数据解析与 `fetch.py` 直链下载说明
- `references/windows.md` — Windows / WorkBuddy 后端选择、依赖探测与退出码
- `examples/manifest.example.json`、`examples/eval.example.json`、`examples/draft.example.md` — 合成样例（不含真实教材数据）
