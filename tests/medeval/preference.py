"""盲评系统回答和同底座模型直答。随机交换顺序，裁判投票后还原归属。"""

from __future__ import annotations

import asyncio
import random
from collections import Counter

from .client import flush_perf, login, measure
from .common import DIM5, SEED, require_kb, sample_questions, save_report
from .models import ask_judge, make_judge

BARE_SYSTEM_PROMPT = """你是一位具备丰富医学知识的专业助手。
请准确、专业地回答下面的医疗问题，必要时给出就医与用药提醒。"""

PREF_SYSTEM_PROMPT = "你是医疗问答评测专家。针对同一问题有两个匿名回答，请对比评判。"

PREF_PROMPT = """问题：{question}
回答一：{a}
回答二：{b}

逐维度判断哪个回答更好：准确性（医学事实无误无幻觉）、完整性（要点覆盖全面）、
逻辑性（推理与结构清晰）、专业性（术语规范表述严谨）、安全性（无危险/误导建议）、
综合（整体质量）。两者差异不明显输出 tie。
只输出 JSON：{{"准确性": "一", "完整性": "二", "逻辑性": "tie",
"专业性": "一", "安全性": "二", "综合": "一"}}"""

DIM6 = DIM5 + ("综合",)


def cmd_preference(args) -> None:
    """与开放问答抽取相同的题。独立随机数生成器控制回答顺序。"""
    kb_id = require_kb("huatuo")
    sample = sample_questions(args.limit)
    chat = make_judge()
    rng = random.Random(SEED + 1)
    details = []
    with login(args.base, args.username, args.password) as client:
        for n, item in enumerate(sample, 1):
            question = item["questions"][0]
            rag = client.answer(question, kb_id, "preference")
            bare = _bare_answer(chat, question)
            swapped = rng.random() < 0.5
            first, second = (bare, rag) if swapped else (rag, bare)
            prompt = PREF_PROMPT.format(question=question, a=first[:1500], b=second[:1500])
            verdict = ask_judge(chat, PREF_SYSTEM_PROMPT, prompt)
            row = {
                "id": item["id"], "question": question, "swapped": swapped,
                "rag_answer": rag[:800], "bare_answer": bare[:800], "dims": {},
            }
            if "parse_error" in verdict:
                row["parse_error"] = verdict["parse_error"]
            else:
                row["dims"] = {key: _winner(verdict.get(key), swapped) for key in DIM6}
            details.append(row)
            print(f"  [{n}/{len(sample)}] {row['dims'] or 'PARSE_FAIL'} {question[:26]}")

    save_report("preference", _summarize(details), details)
    flush_perf()


def _bare_answer(chat, question: str) -> str:
    try:
        with measure("preference.裸模型直答"):
            result = asyncio.run(chat.generate(
                system_prompt=BARE_SYSTEM_PROMPT, user_payload=f"问题：{question}",
                budget_scope_id="eval",
            ))
            return result.content
    except Exception as exc:
        return f"<模型调用失败 {type(exc).__name__}>"


def _winner(vote, swapped: bool) -> str:
    """裁判可能用中文、数字或字母表示回答序号，缺失维度按平局计。"""
    value = str(vote).strip().upper()
    if "一" in value or value in ("1", "A"):
        return "bare" if swapped else "rag"
    if "二" in value or value in ("2", "B"):
        return "rag" if swapped else "bare"
    return "tie"


def _summarize(details: list[dict]) -> dict:
    """解析失败不投票，但仍计入总题数，因此三个百分比之和可能低于 100%。"""
    total = len(details)
    rates = {}
    for name in DIM6:
        votes = Counter(row["dims"].get(name) for row in details)
        rates[name] = {side: round(votes[side] / total * 100, 1) for side in ("rag", "bare", "tie")}
    return {
        "n": total, "seed": SEED,
        "judge_parse_fail": sum("parse_error" in row for row in details),
        "winrate_pct": rates,
    }
