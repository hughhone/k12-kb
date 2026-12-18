#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wb_common.py — WorkBuddy / Windows 适配公共层（新增文件）。

职责：
  1. 统一 UTF-8 文本读写与子进程解码（修复 Windows 默认 cp936 导致的乱码/解码异常）；
  2. 统一子进程调用：超时、缺失外部命令时给出中文 KernelError 而不是 traceback；
  3. Windows 命令模板拆分：保留反斜杠路径（不再用 POSIX shlex.split）；
  4. frontmatter 解析/输出的公共实现（支持 JSON 引号标量、列表，兼容原项目未加引号的旧数据）；
  5. 路径白名单判断工具。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

DEFAULT_TIMEOUT = 300  # 秒；单条外部命令（pdfinfo/pdftotext/tesseract 等）超时上限
SHELL_CHARS = set("|&;<>()$`*?[]~\n")


class KernelError(RuntimeError):
    """可预期的用户态错误：由 run_main 捕获，打印中文提示并返回退出码。"""

    def __init__(self, message: str, code: int = 5):
        super().__init__(message)
        self.code = code


def setup_stdio() -> None:
    """尽量把标准输出/错误切到 UTF-8，避免 GBK 控制台无法输出符号/中文。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def run_main(fn) -> int:
    """脚本统一入口：把 KernelError 转成中文错误 + 退出码。"""
    setup_stdio()
    try:
        rc = fn()
        return int(rc) if isinstance(rc, int) else 0
    except KernelError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return exc.code
    except KeyboardInterrupt:
        print("\n已中断", file=sys.stderr)
        return 130
    except BrokenPipeError:
        return 0


def which(name: str) -> str | None:
    return shutil.which(name)


def require_tool(name: str, hint: str = "") -> str:
    """确认外部命令存在；缺失时抛出带安装提示的 KernelError(code=5)。"""
    found = which(name)
    if not found:
        suffix = f"\n  → {hint}" if hint else ""
        raise KernelError(
            f"找不到外部命令 {name!r}（PATH 中没有）。{suffix}".rstrip(), code=5
        )
    return found


def run_cmd(cmd: list[str], timeout: int | None = None, cwd: str | None = None,
            env: dict | None = None, stdin_data: str | None = None) -> subprocess.CompletedProcess:
    """执行参数数组命令：强制 UTF-8 解码、带超时、缺命令/超时转 KernelError。"""
    try:
        return subprocess.run(
            [str(x) for x in cmd],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout if timeout is not None else DEFAULT_TIMEOUT,
            cwd=cwd,
            env=env,
            input=stdin_data,
        )
    except FileNotFoundError as exc:
        raise KernelError(f"找不到外部命令：{cmd[0]!r}（{exc}）", code=5) from exc
    except PermissionError as exc:
        raise KernelError(f"无法执行外部命令：{cmd[0]!r}（{exc}）", code=5) from exc
    except subprocess.TimeoutExpired as exc:
        raise KernelError(f"外部命令超时（{exc.timeout} 秒）：{cmd[0]!r}", code=5) from exc
    except OSError as exc:
        raise KernelError(f"执行外部命令失败：{cmd[0]!r}（{exc}）", code=5) from exc


def split_cmd(cmd: str) -> list[str]:
    """拆分命令模板为参数数组，保留 Windows 反斜杠与引号内的空格。

    与 shlex.split(posix=True) 的区别：`C:\\tools\\ocr.exe` 不会被拆成 `C:toolsocr.exe`；
    支持单/双引号包裹含空格的路径；双引号内可用 \\" 表示引号本身。
    """
    tokens: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    i = 0
    n = len(cmd)
    while i < n:
        ch = cmd[i]
        if quote:
            if ch == quote:
                quote = None
            elif ch == "\\" and quote == '"' and i + 1 < n and cmd[i + 1] in ('"', "\\"):
                buf.append(cmd[i + 1])
                i += 1
            else:
                buf.append(ch)
        elif ch in ("'", '"'):
            quote = ch
        elif ch.isspace():
            if buf:
                tokens.append("".join(buf))
                buf = []
        else:
            buf.append(ch)
        i += 1
    if quote:
        raise KernelError("命令模板中的引号未闭合", code=2)
    if buf:
        tokens.append("".join(buf))
    return tokens


def run_shell(cmd: str, timeout: int | None = None) -> subprocess.CompletedProcess:
    """执行 --ocr-cmd 模板。

    ① 不含 shell 元字符：拆成参数数组直接执行（Windows 反斜杠路径安全）；
    ② 含重定向/管道等：Windows 用 shell（COMSPEC），POSIX 用 bash -lc。
    """
    if not (SHELL_CHARS & set(cmd)):
        return run_cmd(split_cmd(cmd), timeout=timeout)
    try:
        if os.name == "nt":
            return subprocess.run(
                cmd, shell=True, capture_output=True, text=True,
                encoding="utf-8", errors="replace",
                timeout=timeout if timeout is not None else DEFAULT_TIMEOUT,
            )
        return run_cmd(["bash", "-lc", cmd], timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise KernelError(f"外部命令超时（{exc.timeout} 秒）：{cmd[:60]!r}", code=5) from exc
    except OSError as exc:
        raise KernelError(f"执行 OCR 命令失败：{exc}", code=5) from exc


def read_text_utf8(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def write_text_utf8(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


# ---------- frontmatter（与 build.py / kb.py 共用） ----------

def parse_value(raw: str):
    """解析 frontmatter 的单行值：支持 JSON 双引号字符串、单引号、[a, b] 列表。"""
    v = raw.strip()
    if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
        try:
            return json.loads(v)
        except Exception:
            return v[1:-1]
    if len(v) >= 2 and v[0] == "'" and v[-1] == "'":
        return v[1:-1].replace("''", "'")
    if v.startswith("[") and v.endswith("]"):
        try:
            parsed = json.loads(v)
            if isinstance(parsed, list):
                return [str(x) for x in parsed]
        except Exception:
            pass
        inner = v[1:-1]
        return [x.strip().strip('"\'') for x in inner.split(",") if x.strip()]
    return v


def parse_frontmatter(text: str) -> tuple[dict, str]:
    """只剥离文件开头第一个 YAML frontmatter 块，正文中的 `---` 分隔线不受影响。"""
    text = text.lstrip("\ufeff")
    if not text.startswith("---"):
        return {}, text
    lines = text.splitlines(keepends=True)
    if lines[0].strip() != "---":
        return {}, text
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return {}, text
    raw = "".join(lines[1:end])
    body = "".join(lines[end + 1:])
    fm: dict = {}
    for line in raw.splitlines():
        if not line.strip() or line.strip().startswith("#") or ":" not in line:
            continue
        k, v = line.split(":", 1)
        fm[k.strip()] = parse_value(v)
    return fm, body


def yaml_scalar(v) -> str:
    """输出标准 YAML 标量：字符串一律 JSON 双引号，避免冒号/井号/括号破坏结构。"""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    return json.dumps(str(v), ensure_ascii=False)


def yaml_list(items) -> str:
    return "[" + ", ".join(yaml_scalar(x) for x in items) + "]"


def is_under(path: Path, root: Path) -> bool:
    """判断 path 解析后是否位于 root 目录（含子目录）之内。"""
    try:
        p = Path(path).resolve()
        r = Path(root).resolve()
        return p == r or r in p.parents
    except OSError:
        return False
