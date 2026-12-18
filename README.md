# k12-kb — 中小学教材本地知识库内核（WorkBuddy 适配版）

基于开源项目 [`yuna78/cn-k12-textbook-skills`](https://github.com/yuna78/cn-k12-textbook-skills)（commit `e263ddd`，MIT）修改而来。**原项目 MIT 许可证与版权声明完整保留在 `LICENSE`**（Copyright (c) 2026 Yuna）。本仓库不是原项目的官方分支，所有修改与问题由本适配版负责。

本阶段只实施 `k12-kb`（教材获取、PDF 解析、知识库构建、检索、引用验证）；教学与学习管理（`g5-tutor`）后续独立创建。

## 目录结构

```
k12-kb/
├── SKILL.md                  # WorkBuddy 技能入口（单行 description、agent_created: true）
├── LICENSE                   # 原项目 MIT 许可证（未改动）
├── README.md
├── CHANGELOG.md              # 每个文件的修改记录与原因（逐项对应审计报告）
├── scripts/
│   ├── wb_common.py          # 新增：UTF-8/子进程超时/命令拆分/frontmatter/路径校验公共层
│   ├── pdf_backend.py        # 新增：PyMuPDF 与 Poppler 双后端（同接口）
│   ├── ocr_backends.py       # 新增：可替换 OCR 后端（Tesseract / 自定义命令 / 不可用占位）
│   ├── fetch.py              # 修改：Content-Length 校验、416、损坏 .part、分块 MD5
│   ├── resolve_smartedu.py   # 修改：文件名清洗修复、probe 语义
│   ├── extract.py            # 修改：PyMuPDF 后端、编码/反斜杠路径、pending OCR、缓存指纹
│   ├── segment.py            # 修改：版本元数据、ocr_quality 规则、YAML 引号标量
│   ├── figures.py            # 修改：图文配对修复、双后端、图题正则扩展
│   ├── build.py              # 修改：只索引登记单元、跳过标题前导、chunk 携带元数据
│   ├── kb.py                 # 修改：verify 漏洞修复、路径白名单、版本过滤、页面后端
│   └── eval.py               # 修改：示例缺失 draft 容错、可配置阈值、引用闸门计入结果
├── references/
│   ├── schema.md             # 清单/单元/chunks 契约（含新增字段与 ocr_quality 规则）
│   ├── gates.md              # judge 矩阵与 verify 硬规则（修复后口径）
│   ├── sources.md            # smartedu 公开元数据与下载边界（已移除登录态注入）
│   └── windows.md            # Windows / WorkBuddy 后端、OCR、编码与退出码说明
├── examples/
│   ├── README.md
│   ├── manifest.example.json # 合成样例（含 publisher/grade/volume/school_system）
│   ├── eval.example.json     # 不再引用缺失的 draft
│   ├── draft.example.md
│   └── vision_ocr.swift      # 原项目 macOS Vision 包装（可选保留）
└── tests/                    # 46 条 unittest 自动化测试（合成 PDF/合成知识库，不碰真实教材）
    ├── helpers.py
    ├── test_skill_config.py
    ├── test_p0_extract.py
    ├── test_p0_figures.py
    ├── test_p0_kb.py
    ├── test_p1_fetch_resolve.py
    ├── test_p1_metadata_build_eval.py
    └── test_e2e_synthetic.py
```

## 运行依赖

- **必需**：WorkBuddy 自带 Python（已实测 3.13.14）与 `pymupdf`（已实测 2.2）。无需安装 Poppler 即可完成文字层 PDF 的抽取、切分、索引、检索、引用校验和原页渲染。
- **可选**：Poppler（`--backend poppler`，原项目路径）、Tesseract + `chi_sim`（扫描件 OCR）、自定义 `--ocr-cmd`。本机均未安装，**不要擅自安装系统软件**；扫描页会被标记为 `ocr_pending` 并给出安装提示。
- 可选 YAML 清单需要 PyYAML（WorkBuddy 已带 6.0.4）；用 JSON 清单不需要。

## 数据目录（不要放进技能目录）

```
<工作区>/教材数据/
├── 教材/<学科>/<年级册次>/book.pdf
├── manifests/<book>.json
├── work/<book>/     # extract 中间产物
└── kb/<book>/       # units + _index + figures + _cache
```

## 运行测试

```bash
cd k12-kb
python -B -m unittest discover -s tests -v
```

测试使用运行时生成的合成 PDF（PyMuPDF 写入中文文本/位图）与合成知识库，不下载、不处理任何真实教材。

## 在 WorkBuddy 中启用

**推荐安装到用户级技能目录** `%USERPROFILE%\.workbuddy\skills\k12-kb`（WorkBuddy 界面「设置 → 技能」列表与本机已有技能都来自这里；项目级 `.workbuddy\skills` 只被当前工作区的 Agent 读取，界面列表不一定显示）：

```powershell
$Src = "C:\Users\palw2\WorkBuddy\2026-12-18-16-20-29\k12-kb"
$Dst = "$env:USERPROFILE\.workbuddy\skills\k12-kb"
New-Item -ItemType Directory -Path $Dst -Force | Out-Null
Copy-Item "$Src\SKILL.md","$Src\LICENSE","$Src\README.md","$Src\CHANGELOG.md" $Dst -Force
Copy-Item "$Src\scripts","$Src\references","$Src\examples" $Dst -Recurse -Force
```

- 工作区 `k12-kb\` 仍是源码与测试的唯一来源；安装到用户级的是运行副本（不含 `tests/`，不含任何教材数据）。修改源码后重新执行上面的复制命令同步即可。
- 安装后在 WorkBuddy「设置 → 技能」页点刷新（或完全退出重开 / 新建对话），列表里会出现小写的 `k12-kb`，`/` 菜单里也可手动选择。
- 如不想在界面显示、只想让某个工作区的 Agent 使用，可改在 `<工作区>\.workbuddy\skills\k12-kb` 建 Junction 指向源码目录（注意：此方式在界面技能列表里可能不可见）。

## 导入第一本教材（简版）

1. 把合法取得的教材 PDF 放到 `<工作区>\教材数据\教材\<学科>\<年级册次>\`。
2. 写 `manifests\<book>.json`（照 `examples/manifest.example.json`，按 PDF 物理页填写每个单元的 `pdf_pages`，校准 `printed_offset`）。
3. 依次执行 `extract.py → segment.py → figures.py → build.py --verify`（命令见 `SKILL.md`）。
4. 先用 `kb.py judge/search` 抽查 20~30 个问题，再建立自己的评估集跑 `eval.py` 标定阈值。
5. 回答教材问题时按 `[引] <unit_id> @p页码 :: 逐字原文` 写草稿，交付前跑 `kb.py verify`。
