"""CMMLU 医学选择题。未给出选项的回答按错误计入总准确率。"""

from __future__ import annotations

import json
import re

from app.core.eval_metrics import mcq_stats

from .client import flush_perf, login
from .common import DATA, RESULTS, load_state, read_jsonl, sample_items, write_jsonl

_QUESTION_SUFFIX = "请先从 A/B/C/D 中给出唯一答案选项，再简要说明理由。"


def cmd_mcq(args) -> None:
    """逐题调用 /qa，写入 mcq.jsonl。命令行保留原有的分科展示格式。"""
    sample = sample_items(read_jsonl(DATA / "mcq_zh.jsonl"), args.limit)
    kb_id = None if args.kb_source == "none" else load_state().get(f"{args.kb_source}_kb_id")
    details = []
    correct = 0
    with login(args.base, args.username, args.password) as client:
        for n, item in enumerate(sample, 1):
            answer = client.answer(_render_question(item), kb_id, "mcq")
            picked = _pick_option(answer)
            ok = picked == item["answer"]
            details.append({
                "id": item["id"], "subject": item["subject"], "picked": picked,
                "gold": item["answer"], "ok": ok, "answer": answer[:400],
            })
            correct += ok
            if n % 10 == 0:
                print(f"  [{n}/{len(sample)}] acc={correct}/{n}")

    stats = mcq_stats(details)
    summary = {
        "n": stats["n"], "overall_acc": stats["overall_acc"],
        "by_subject": {
            name: f"{counts['correct']}/{counts['total']}"
            for name, counts in stats["by_subject"].items()
        },
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    write_jsonl(RESULTS / "mcq.jsonl", details)
    flush_perf()


def _render_question(item: dict) -> str:
    options = "\n".join(f"{key}. {text}" for key, text in item["options"].items())
    return f"{item['question']}\n{options}\n{_QUESTION_SUFFIX}"


def _pick_option(answer: str) -> str:
    """优先提取明确给出的答案，其次取第一个独立的选项字母。"""
    match = re.search(r"答案\s*[是为：:]*\s*([ABCD])", answer) or re.search(r"\b([ABCD])\b", answer)
    return match.group(1) if match else ""
