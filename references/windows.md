# Windows / WorkBuddy 运行说明

## PDF 后端（二选一，输出契约相同）

| 后端 | 需要 | 何时使用 |
|---|---|---|
| `pymupdf` | Python 包 `pymupdf`（WorkBuddy 自带 2.2，已实测可用） | 默认 `--backend auto` 优先使用；可用于文本抽取、页面渲染 PNG、提取内嵌位图 |
| `poppler` | `pdfinfo`、`pdftotext`、`pdftoppm`、`pdfimages` 在 PATH 中 | 原项目路径；本机未安装，未经实测；装了 Poppler 可 `--backend poppler` |

- `auto` 的顺序：有 `pymupdf` 用 `pymupdf`；否则若有 `poppler` 用 `poppler`；都没有 → 退出码 5，中文提示两条解决路径。
- `extract.py`、`figures.py`、`kb.py page` 均支持 `--backend auto|pymupdf|poppler`。
- 不要把 PDF 路径/中文放入要求 shell 的 OCR 模板；普通命令模板（`tesseract {img} {out} -l chi_sim` 或带引号的 Windows 反斜杠路径）现在由 `wb_common.split_cmd()` 正确拆分，不会吞反斜杠。

## OCR（可替换、可选）

- `--ocr auto`（默认）：有 `--ocr-cmd` 用自定义；否则 PATH 中有 `tesseract` 就用；都没有 → 不可用。
- `--ocr tesseract`：强制用 Tesseract（`--ocr-lang` 默认 `chi_sim+eng`，需要安装中文包）。
- `--ocr none`：不 OCR，只抽文字层。
- `--ocr-cmd "<命令> {img} {out}"`：任意引擎，约定写 `<out>.txt`（或用 `> {out}` 重定向）。模板只允许 `{img}` 与 `{out}` 两个占位符。
- **没有 OCR 引擎不会崩溃**：需要 OCR 的页在 `pages.json` 里标 `"ocr_pending": true`，`meta.json` 记录 `ocr_pending_pages` 与 `counts.pending_ocr`；若全书目都没有可用文字，退出码 4 并提示安装/接入方式。安装好 Tesseract 或提供 `--ocr-cmd` 后**重跑同一条 extract 命令**，缓存指纹变化会自动重抽（已有文字页也会重新抽取，之后可复用缓存）。
- 本机审查时**未安装** Tesseract，因此真实扫描件的 Tesseract 识别质量未在本项目实测；OCR 后端通过“自定义命令后端 + 合成扫描页 PDF”做了自动化测试。

## 编码与路径

- `wb_common.run_cmd()` 对所有外部命令固定 `encoding="utf-8", errors="replace"`，不再受 Windows 默认 cp936 影响；脚本读写文件统一 UTF-8。
- 中文目录/中文文件名已在合成数据上实测通过（`知识库/数学五上`、`沪教数学五上-第一单元.md`）。
- 子进程超时默认 300 秒；超时/缺命令 → 中文错误、退出码 5。
- `.part` 续传、PDF 路径等均支持中文；`fetch.py` 输出路径含中文已验证。

## 退出码约定

| 脚本 | 退出码 |
|---|---|
| `extract.py` | 0 成功；2 文件/参数问题；4 没有可用文字（含全部待 OCR）；5 依赖/后端/超时 |
| `segment.py` | 0 成功；2 清单/输入格式问题；5 可选依赖（PyYAML）缺失 |
| `figures.py` | 0 成功；2 输入问题；5 后端/依赖错误 |
| `build.py` | 0 成功；2 输入问题；3 `--verify` 发现 frontmatter 缺字段 |
| `kb.py` | verify 0/1；其余 0 成功、2 参数/文件错、3 找不到、5 依赖错误 |
| `fetch.py` | 0 成功；2 参数错；3 下载失败/401/403；4 校验不通过（含字节数不符） |
| `eval.py` | 0 通过；1 指标/引用闸门不达标；2 输入问题 |

## WorkBuddy 运行注意

- 使用 WorkBuddy 自带 `python`（3.13+），不要依赖系统 `python3`/`py`。
- 单次 Bash 工具调用默认 300 秒内可能被工具层超时打断（工具默认 120 秒、最长可设 600 秒）；整册 OCR 属长任务，建议先 `--max-pages 10` 试跑，或分批/后台执行，断点续跑依靠 `_text` 缓存。
- 数据目录放工作区（如 `教材数据/`），不要放技能目录；技能升级/重装不影响数据。
