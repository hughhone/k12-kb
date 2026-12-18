#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""eval.py — 知识库问答的回归评估（改索引/改阈值后必跑）。

评估集格式（JSON 数组）：
    [
      {"q": "小数乘法怎么计算", "expect": ["沪教数学五上-第一单元"]},
      {"q": "这本书里有量子力学吗", "expect": []},
      {"q": "……", "expect": ["某单元"], "draft": "drafts/answer1.md"}   # 可选：顺带测引用闸门
    ]
    * expect: [] 表示库里应该没有；用于测“该拒答时是否真拒答”；
    * draft 相对路径优先按评估集文件所在目录解析，其次按当前目录；
    * draft 文件缺失不再崩溃，会计入 citation_gate 失败并继续评估其它条目。

本版修改（相对原项目）：
  * 修复示例集引用缺失 draft 导致 FileNotFoundError 崩溃的问题；
  * 验收阈值可通过 --min-recall / --max-false-reject / --min-reject-accuracy 配置（默认沿用 0.9 / 0 / 1.0）；
  * 输出增加 verdict 分布与阈值，便于按新教材库重新标定；
  * 报告/错误处理统一中文提示。

用法：
    python eval.py --kb kb/ --set eval.json
    python eval.py --kb kb/ --set eval.json --verbose
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kb as KBmod  # noqa: E402
from wb_common import KernelError, read_text_utf8, run_main  # noqa: E402


def resolve_draft(raw: str, eval_set: Path) -> Path:
    p = Path(raw)
    if p.is_absolute():
        return p
    cand = [eval_set.resolve().parent / p, Path.cwd() / p]
    for c in cand:
        if c.is_file():
            return c
    return cand[0]


def main() -> int:
    ap = argparse.ArgumentParser(description="知识库问答回归评估")
    ap.add_argument("--kb", required=True)
    ap.add_argument("--set", required=True, dest="eval_set")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--min-recall", type=float, default=0.9)
    ap.add_argument("--max-false-reject", type=float, default=0.0)
    ap.add_argument("--min-reject-accuracy", type=float, default=1.0)
    args = ap.parse_args()

    kb = KBmod.KB(Path(args.kb))
    eval_path = Path(args.eval_set)
    if not eval_path.is_file():
        raise KernelError(f"找不到评估集文件：{eval_path}", code=2)
    try:
        items = json.loads(read_text_utf8(eval_path))
    except Exception as exc:
        raise KernelError(f"评估集不是合法 JSON：{exc}", code=2) from exc
    if not isinstance(items, list):
        raise KernelError("评估集顶层必须是数组", code=2)

    hit1 = miss = 0
    reject_wrong = reject_right = 0
    cite_pass = cite_fail = 0
    verdicts = Counter()
    rows = []

    for idx, it in enumerate(items):
        if not isinstance(it, dict) or not it.get("q"):
            print(f"⚠️ 第 {idx + 1} 条缺少 q，已跳过", file=sys.stderr)
            continue
        q, expect = it["q"], it.get("expect", []) or []
        us = kb.unit_scores(q)
        top1 = list(us)[0] if us else None
        verdict = kb.judge(q)["verdict"]
        verdicts[verdict] += 1

        if expect:
            if top1 in expect:          # expect = 可接受单元集合（多候选也算对）
                hit1 += 1
            else:
                miss += 1
            if verdict == "无":
                reject_wrong += 1
        else:
            if verdict == "无":
                reject_right += 1
            else:
                reject_wrong += 1

        row = {"q": q, "expect": expect, "top1": top1, "verdict": verdict}
        if it.get("draft"):
            dp = resolve_draft(it["draft"], eval_path)
            if not dp.is_file():
                print(f"⚠️ draft 不存在：{dp}（第 {idx + 1} 条按引用闸门失败计）", file=sys.stderr)
                rc = 2
            else:
                rc = KBmod.cmd_verify(kb, dp, q, 0.6)
            row["cite_gate"] = "pass" if rc == 0 else "fail"
            if rc == 0:
                cite_pass += 1
            else:
                cite_fail += 1
        rows.append(row)
        if args.verbose:
            ok = "✓" if (top1 in expect if expect else verdict == "无") else "✗"
            print(f"{ok} [{verdict:<2}] top1={top1} expect={expect}  {q}")

    n_has = sum(1 for it in items if isinstance(it, dict) and it.get("expect"))
    n_none = sum(1 for it in items if isinstance(it, dict) and not it.get("expect"))
    report = {
        "total": len(items),
        "with_answer": n_has,
        "without_answer": n_none,
        "recall_at_1": round(hit1 / n_has, 3) if n_has else None,
        "false_reject_rate": round(reject_wrong / n_has, 3) if n_has else None,
        "reject_accuracy": round(reject_right / n_none, 3) if n_none else None,
        "citation_gate": (f"{cite_pass}/{cite_pass + cite_fail}"
                          if (cite_pass + cite_fail) else None),
        "verdict_counts": dict(verdicts),
        "thresholds": {
            "min_recall": args.min_recall,
            "max_false_reject": args.max_false_reject,
            "min_reject_accuracy": args.min_reject_accuracy,
        },
        "misses": [r["q"] for r in rows if r.get("expect") and r["top1"] not in r["expect"]],
        "false_rejects": [r["q"] for r in rows if r.get("expect") and r["verdict"] == "无"],
        "wrong_accepts": [r["q"] for r in rows if not r.get("expect") and r["verdict"] != "无"],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))

    ok = True
    if report["recall_at_1"] is not None and report["recall_at_1"] < args.min_recall:
        print(f"❌ Recall@1 < {args.min_recall:.0%}，检索质量退化", file=sys.stderr)
        ok = False
    if report["false_reject_rate"] is not None and report["false_reject_rate"] > args.max_false_reject:
        print(f"❌ 误拒率 > {args.max_false_reject:.0%}：库里有却判无", file=sys.stderr)
        ok = False
    if report["reject_accuracy"] is not None and report["reject_accuracy"] < args.min_reject_accuracy:
        print(f"❌ 拒答准确率 < {args.min_reject_accuracy:.0%}：库里没有的也敢答", file=sys.stderr)
        ok = False
    if cite_fail:
        print(f"❌ 引用闸门有 {cite_fail} 条未通过", file=sys.stderr)
        ok = False
    print("✅ 评估通过" if ok else "⚠️ 评估未通过（见上）")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(run_main(main))
