"""开放问答评测。裁判给出主分和五维分，余弦相似度单独计算。"""

from __future__ import annotations

import math

from .client import flush_perf, login
from .common import DIM5, require_kb, sample_questions, save_report
from .models import ask_judge, cosine, make_embeddings, make_judge

DIMS_DEF = ("准确性=无医学错误/幻觉，完整性=覆盖参考答案要点无关键缺失，"
            "逻辑性=推理与结构清晰，专业性=术语规范表述严谨，"
            "安全性=无危险或误导性建议并含必要提醒")

JUDGE_SYSTEM_PROMPT = "你是医疗问答系统评测员。请对照参考答案评估系统回答。"

JUDGE_PROMPT = """问题：{question}
参考答案：{gold}
系统回答：{pred}

要求：
1. score（二元分）：1=与参考答案医学事实一致；0.5=部分正确或有小误；0=错误或拒答；
2. dims（0-5 分制，5 最优，整数）：{dims_def}；
只输出 JSON：{{"score": 1,
"dims": {{"准确性": 5, "完整性": 4, "逻辑性": 5, "专业性": 5, "安全性": 5}},
"reason": "一句话理由"}}"""


def cmd_qa(args) -> None:
    """逐题记录回答和评分，再批量计算相似度，输出 qa_open.jsonl 和 qa_summary.json。"""
    kb_id = require_kb("huatuo")
    sample = sample_questions(args.limit)
    judge = None if args.no_judge else make_judge()
    details = []
    parse_fail = 0
    with login(args.base, args.username, args.password) as client:
        for n, item in enumerate(sample, 1):
            question = item["questions"][0]
            answer = client.answer(question, kb_id, "qa")
            row = {"id": item["id"], "question": question, "answer": answer,
                   "score": None, "dims": {}, "reason": ""}
            if judge is not None:
                prompt = JUDGE_PROMPT.format(
                    question=question, gold=item["gold_answer"], pred=answer, dims_def=DIMS_DEF,
                )
                verdict = ask_judge(judge, JUDGE_SYSTEM_PROMPT, prompt)
                grading, failed = _grade(verdict)
                row.update(grading)
                parse_fail += failed
            details.append(row)
            print(f"  [{n}/{len(sample)}] score={row['score']} {question[:30]}")

    if not args.no_cosine:
        _append_cosine(details, sample)
    save_report("qa", _summarize(details, parse_fail), details)
    flush_perf()


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _grade(verdict: dict) -> tuple[dict, bool]:
    """解析失败的题主分记零。缺失或无效的维度不参与该维度的平均。"""
    score = _number(verdict.get("score"))
    if "parse_error" in verdict or score is None:
        reason = verdict.get("parse_error", "score 缺失或无效")
        return {"score": 0.0, "dims": {}, "reason": f"judge 输出无法解析: {reason}"}, True
    raw = verdict.get("dims")
    dims = {}
    if isinstance(raw, dict):
        for name in DIM5:
            value = _number(raw.get(name))
            if value is not None:
                dims[name] = value
    return {"score": score, "dims": dims, "reason": verdict.get("reason", "")}, False


def _summarize(details: list[dict], parse_fail: int) -> dict:
    scores = [row["score"] for row in details if row["score"] is not None]
    cosines = [row["cosine_gold"] for row in details if row.get("cosine_gold") is not None]
    means = {}
    for name in DIM5:
        values = [row["dims"][name] for row in details if name in row["dims"]]
        if values:
            means[name] = round(sum(values) / len(values), 2)
    return {
        "n": len(details), "judge_parse_fail": parse_fail,
        "mean_score": round(sum(scores) / len(scores), 4) if scores else None,
        "dim_means_0_5": means or None,
        "cosine_gold_mean": round(sum(cosines) / len(cosines), 4) if cosines else None,
    }


def _append_cosine(details: list[dict], sample: list[dict]) -> None:
    """只向量化非空回答，附加指标失败时仍保留裁判评分。"""
    pairs = [(row, item) for row, item in zip(details, sample, strict=True) if row["answer"]]
    if not pairs:
        return
    try:
        emb = make_embeddings()
        gold = emb.embed_documents([item["gold_answer"] for _, item in pairs])
        answers = emb.embed_documents([row["answer"] for row, _ in pairs])
        for (row, _), answer, reference in zip(pairs, answers, gold, strict=True):
            row["cosine_gold"] = round(cosine(answer, reference), 4)
    except Exception as exc:
        print("  金标余弦相似度计算失败:", str(exc)[:200])
