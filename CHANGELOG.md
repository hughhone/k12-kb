# 修改记录（相对原项目 `yuna78/cn-k12-textbook-skills` commit `e263ddd`）

日期：2026-12-18。每项均对应 `WORKBUDDY_COMPATIBILITY_AUDIT.md` 第 13 节优先级，并有 `tests/` 下自动化测试覆盖（共 46 条，全部通过）。

## 一、新增文件

| 文件 | 原因 / 内容 | 对应修复项 | 测试 |
|---|---|---|---|
| `scripts/wb_common.py` | WorkBuddy/Windows 公共适配层：外部命令强制 UTF-8 解码、300s 超时、缺命令转中文 `KernelError`（退出码 5）、`split_cmd()` 保留 Windows 反斜杠、`run_shell()` 跨平台、共享 frontmatter 解析（支持 JSON 引号标量/列表）、YAML 标量输出、`is_under()` 路径边界 | P0-2、P0-5、P0-6 | `test_p0_extract.py`、`test_p0_kb.py` |
| `scripts/pdf_backend.py` | PDF 双后端抽象：`PyMuPDFDoc`（文本/渲染 PNG/列图/抽图，WorkBuddy 自带 `pymupdf 2.2`）与 `PopplerDoc`（原 `pdfinfo/pdftotext/pdftoppm/pdfimages` 路径）；`resolve_backend(auto/pymupdf/poppler)`；纯函数 `parse_pdfinfo_pages` / `parse_pdfimages_list` | PDF 方案§三、P0-6 | `test_p0_extract.py`、`test_p0_figures.py`、`test_p0_kb.py` |
| `scripts/ocr_backends.py` | 可替换 OCR 后端：`TesseractOCR`、`CommandOCR`（`{img}` `{out}` 模板，校验占位符）、`NoOCR`；缺引擎统一提示文案 | PDF 方案§三、P0-2、P0-6 | `test_p0_extract.py`、`test_e2e_synthetic.py` |
| `SKILL.md` | 合并原三个 SKILL.md 为单一 `k12-kb` 技能说明；单行 `description`（不含 `< >`）、`agent_created: true`、`license: MIT`；明确技能根绝对路径调用与数据目录 | P0-1 | `test_skill_config.py`（含 WorkBuddy 内置 `quick_validate.py` 实跑） |
| `references/schema.md` | 清单/单元/chunks 契约更新：新增 `publisher/grade/volume/school_system`、`ocr_quality` 新规则、`kb.py` 过滤与阈值、多行引文说明 | P1-3 | `test_p1_metadata_build_eval.py` |
| `references/gates.md` | verify 修复后硬规则（格式错误必失败、多行续行、最短 8 字、路径白名单、跨页仅限边界、覆盖率仅算正文、不校验推理） | P0-4 | `test_p0_kb.py`、`test_e2e_synthetic.py` |
| `references/sources.md` | 说明保留的公开下载/元数据解析能力；记录已移除 `fetch_in_page.js` 的原因；文件名清洗修复说明 | P1-2、安全 | `test_p1_fetch_resolve.py` |
| `references/windows.md` | Windows/WorkBuddy 后端选择、OCR 可替换设计、编码与退出码约定、长任务提示 | P0-2、P0-6 | 综合 |
| `examples/README.md`、`examples/manifest.example.json`、`examples/eval.example.json`、`examples/draft.example.md` | 修正 README 中错误命令（`figures.py` 缺 `--work`）与错误字段说明；示例 manifest 增加版本元数据；eval 示例移除指向不存在文件的 draft | P1-6、P1-3 | `test_p1_metadata_build_eval.py` |
| `tests/helpers.py` 及 `tests/test_*.py`（8 个文件） | 合成 PDF/合成知识库自动化测试；含真实 CLI 端到端验收 | 全部 | `python -B -m unittest discover -s tests -v` |
| `README.md`、`CHANGELOG.md` | 项目说明与逐文件修改记录 | 交付 | — |

## 二、修改的原项目文件

| 文件 | 具体修改 | 原因 | 对应修复项 | 测试 |
|---|---|---|---|---|
| `scripts/extract.py` | ① 子进程改走 `wb_common.run_cmd`：固定 UTF-8 解码、超时、缺命令/超时中文报错；② `--ocr-cmd` 改用 `split_cmd`（不再 `shlex.split` 吞反斜杠）；③ 新增 `--backend auto/pymupdf/poppler`，`auto` 优先 PyMuPDF；④ OCR 改为 `ocr_backends.build_ocr`，缺引擎时页面写 `ocr_pending: true`、`meta.ocr_pending_pages`，全书无字时退出 4 并给安装/接入提示；⑤ 缓存指纹加入 PDF 大小/mtime、后端、OCR 配置、`max_pages`、`printed_offset`，PDF 或参数变化自动失效；⑥ 复用缓存时保留真实 `source`（`ocr` 不被降级为 `text`）并标 `cached: true`；⑦ 输出契约保持 `_text/pNNNN.txt`、`pages.json`、`meta.json` 不变 | 修复 Windows cp936 乱码、反斜杠路径失败、缺依赖 traceback、扫描页误判、陈旧缓存；增加 PyMuPDF 后端与可替换 OCR | P0-2、P0-6、PDF 方案§三 | `test_p0_extract.py`（9 条）、`test_e2e_synthetic.py` |
| `scripts/figures.py` | ① 改为先 `list_images`（全部）与 `extract_images`（全部）按序配对，再按 `--min-px` 过滤；数量不一致直接报 `BackendError`；② 支持 `--backend auto/pymupdf/poppler`；③ 图题正则扩展支持 `图1` / `图1-2-3` / `表1-1` / `Fig. 1`；④ 写入 `figures.json` 前确保 `_index/` 目录存在；⑤ 依赖缺失/异常转为中文错误 | 修复过滤后 zip 错位导致配错图/丢图；无 Poppler 时可用 | P0-3、P0-6 | `test_p0_figures.py`（3 条） |
| `scripts/kb.py` | ① `parse_citations()` 严格解析：任何 `[引]` 行格式错误/行内 `[引]`/空引文/过短引文（默认 8 字，`--min-quote`）都记硬错误，绝不静默跳过；② 多行引文：`[引]` 行后的非空续行合并为引文直到空行/下一个 `[引]`/标题；③ `SAFE_UID` 白名单 + `unit_file_path()` 解析结果必须位于 `kb/units/` 内，阻止 `../` 等目录穿越（`get/cite/page/verify` 统一使用）；④ `unit_pages()` 改用只剥离首个 frontmatter 的 `parse_frontmatter`，正文 `---` 不再破坏页锚点；⑤ 跨页容忍只允许真的跨越页边界（`_cross_page_hit`），整段在相邻页但页码标错会失败；⑥ 覆盖率只在去掉引用块后的正文计算，且英文不区分大小写；⑦ `ocr_quality == low` 时 verify 打印核对警告；⑧ `tokens()` 英文正则支持单字母词；⑨ `search/judge` 新增 `--subject/--book/--publisher/--grade/--volume/--school-system` 过滤并在 `score()` 中生效；⑩ `page` 改用 PDF 后端、校验页码在 `source_pages` 范围内、缺依赖友好报错；⑪ 草稿不存在 → 退出 2 中文错误；⑫ 通过文案改为“仅校验引文出处，不校验正文推理”；⑬ 统一 `run_main` 错误处理 | 修复 verify 漏检/误拒/路径穿越/相邻页误放行/覆盖率口径；增加版本过滤、PyMuPDF 页面渲染与错误友好性 | P0-4、P0-5、P0-6、P1-5 | `test_p0_kb.py`（15 条）、`test_e2e_synthetic.py` |
| `scripts/segment.py` | ① frontmatter 标量统一用 `yaml_scalar`（JSON 双引号）/`yaml_list`，避免冒号/井号破坏 YAML；② 新增可选字段 `publisher/grade/volume/school_system` 写入 frontmatter 与 `units.json`；③ `ocr_quality` 重定义：统计 `ocr_pages` 与 `empty_pages`，空页 ≥50% 或 OCR ≥50% → low，全部空页不再误标 high；`units.json` 记录 `ocr_pages/empty_pages`；④ 清单校验与中文错误（`KernelError`），不再裸 traceback；⑤ `--auto` 丢弃页数给出告警 | 修复空页误标 high、元数据缺失、YAML 脆弱；支撑教材版本过滤 | P1-3 | `test_p1_metadata_build_eval.py`、`test_e2e_synthetic.py` |
| `scripts/build.py` | ① 仅索引 `_index/units.json` 登记过的单元（按 `file`/id 匹配），陈旧 md 忽略并告警、写入 `stats.stale_ignored`；② 跳过首个页锚点前的前导内容（`# 标题`），不再生成不可 verify 的 `page=0` chunk；③ chunk 新增 `subject/book/publisher/grade/volume/school_system/tags/ocr_quality`；④ 使用公共 `parse_frontmatter`（支持引号标量，兼容旧数据） | 修复陈旧索引与不可校验标题 chunk；支撑版本过滤 | P1-4、P1-3、P1-5 | `test_p1_metadata_build_eval.py`、`test_e2e_synthetic.py` |
| `scripts/fetch.py` | ① 下载结束后实际字节数必须等于 Content-Length（不等则删残片重试，最终 exit 4）；② 处理 HTTP 416：`.part` 完整则校验后转正，不完整则删除重下；③ 续传前校验 `.part` 头为 `%PDF-`，损坏则丢弃重下；④ MD5 分块读取；⑤ 捕获 `http.client.HTTPException`；⑥ `--header` 传认证类头时输出泄露警告；⑦ UA 改为 Windows 桌面版；`ascii_url` 等原逻辑保留 | 修复截断文件被误标 verified、416 死锁、损坏 .part 续传出错 | P1-1 | `test_p1_fetch_resolve.py`（6 条 fetch 相关） |
| `scripts/resolve_smartedu.py` | ① 新增 `sanitize_filename()`：正确替换 `\ / : * ? " < > |` 与控制字符、保留字母 `r`、处理结尾点/空格/超长/Windows 保留名；② `--probe` 区分 `need_login`（仅 401）与 `forbidden`（403）；③ 错误改 `KernelError` + `run_main`；公开元数据解析逻辑不变 | 修复旧正则把 `Reader` 变 `Reade_` 且漏掉 Windows 非法字符；修正 403 语义 | P1-2 | `test_p1_fetch_resolve.py` |
| `scripts/eval.py` | ① draft 相对路径按评估集目录优先解析；draft 缺失不再崩溃，按引用闸门失败计入并继续；② 阈值参数化 `--min-recall/--max-false-reject/--min-reject-accuracy`（默认 0.9/0/1.0）；③ 引用闸门未全过时 exit 1；④ 报告增加 `verdict_counts`、`thresholds`；⑤ 中文错误处理 | 修复自带样例崩溃与硬编码验收线 | P1-6 | `test_p1_metadata_build_eval.py` |

## 三、保留/移除说明

| 项 | 处理 | 原因 |
|---|---|---|
| `LICENSE` | **原样保留**（MIT，Copyright (c) 2026 Yuna） | 许可证义务与版权声明 |
| 原 `examples/vision_ocr.swift` | 保留在 `examples/`，SKILL 标注为可选、macOS 专用 | 不影响 Windows；内容未改 |
| 原 `scripts/fetch_in_page.js` | **移除**，未包含在适配版 | 审计 D 类：登录态页面注入 + 逆向签名取数，存在账号/条款/凭证风险且依赖未验证的页面注入能力 |
| 原 `docs/material/*`（7 张 PNG、`make_material.py`、`inventory.example.json`、`docs/architecture.md`） | 未纳入适配版（原仓库保持不动） | 配图与 macOS Chrome 素材脚本与内核运行无关；架构说明已并入 SKILL.md/references |
| 原三个独立 skill 目录（`skills/fetch-pdf`、`pdf-to-kb`、`ask-kb`） | 合并为一个 `k12-kb` 技能（脚本重命名保留原名） | 阶段一要求只实施 k12-kb；统一技能入口与数据契约，避免跨技能相对路径 `../ask-kb` 失效 |

## 四、已知限制（本阶段未做）

- Poppler 真实路径（`--backend poppler`）因本机未安装未做端到端实测，仅解析函数做了单元测试；`--ocr tesseract` 真实路径因未安装 Tesseract 未实测，OCR 通过自定义命令后端 + 合成扫描页验证。
- 不做表格/公式结构还原；扫描件 OCR 质量取决于外部引擎。
- 不提供增量更新（extract 有页缓存，segment/build 全量重建但会忽略陈旧单元）。
- 未安装/启用技能到 WorkBuddy 目录（尊重“独立项目目录实施”，启用命令见 README 与报告）。
- 未创建 `g5-tutor`，未开发学习档案/错题本，未导入任何真实教材。
