# examples/

本目录只有**合成样例**（不含任何真实教材内容），用来说明字段格式与命令写法。

| 文件 | 用途 |
|---|---|
| `manifest.example.json` | 清单样例：含 `publisher/grade/volume/school_system` 等教材版本字段（均为可选项） |
| `eval.example.json` | 评估集样例：`{q, expect}`，`expect: []` 表示应当拒答；不再包含缺失的 draft 路径 |
| `draft.example.md` | `[引]` 答案草稿格式样例（单行引文；多行写法见 `references/gates.md`） |
| `vision_ocr.swift` | 可选：macOS 系统 Vision OCR 的命令包装（Windows 不可用，仅原项目保留） |

最小流程（在 WorkBuddy 中把 `<数据>` 换成工作区数据目录，如 `C:\Users\<你>\WorkBuddy\<工作区>\教材数据`）：

```bash
# 1) 抽取（默认 PyMuPDF 后端）
python "<SKILL_ROOT>/scripts/extract.py" "<数据>/教材/数学/五年级上册/示例数学五上.pdf" \
       --out "<数据>/work/数学五上" --backend auto --ocr auto

# 2) 按清单切单元
python "<SKILL_ROOT>/scripts/segment.py" --work "<数据>/work/数学五上" \
       --manifest "<SKILL_ROOT>/examples/manifest.example.json" --out "<数据>/kb/数学五上"

# 3) 抽图 + 建索引（figures.py 需要 --pdf --work --kb 三个参数）
python "<SKILL_ROOT>/scripts/figures.py" --pdf "<数据>/教材/数学/五年级上册/示例数学五上.pdf" \
       --work "<数据>/work/数学五上" --kb "<数据>/kb/数学五上"
python "<SKILL_ROOT>/scripts/build.py" --kb "<数据>/kb/数学五上" --verify

# 4) 判定 → 检索 → 校准引用
python "<SKILL_ROOT>/scripts/kb.py" --kb "<数据>/kb/数学五上" judge "小数乘法怎么计算"
python "<SKILL_ROOT>/scripts/kb.py" --kb "<数据>/kb/数学五上" search "小数 乘法 小数点" --top 6
python "<SKILL_ROOT>/scripts/kb.py" --kb "<数据>/kb/数学五上" verify "<草稿.md>" --question "小数乘法怎么计算"

# 5) 回归评估（阈值可按库配置）
python "<SKILL_ROOT>/scripts/eval.py" --kb "<数据>/kb/数学五上" --set "<SKILL_ROOT>/examples/eval.example.json" --verbose
```
