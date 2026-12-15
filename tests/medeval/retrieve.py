"""retrieve 评测维度：经 /retrieval/debug 评检索质量。

对每个查询取系统最终证据列表，与金标文档做"归一化后双向包含"判定，
统计 P/R/F1@{1,3,5,10} 与 MRR@10；附带观察向量通道 Top1 余弦。

指标白话版：召回率看"该找的找没找全"，准确率看"找来的里面掺了多少错的"，
MRR 看"对的东西排得靠不靠前"。
"""

from __future__ import annotations

import json
from collections import defaultdict

from . import common
from .client import flush_perf, login

Ks = (1, 3, 5, 10)


def cmd_retrieve(args) -> None:
    kb_id = common.require_kb(args.source)
    tasks = _cmedqa_tasks() if args.source == "cmedqa" else _huatuo_tasks()
    sample = common.sample_items(tasks, args.limit)
    rows = []
    with login(args.base, args.username, args.password) as client:
        for n, task in enumerate(sample, 1):
            resp = client.timed_post(
                "/retrieval/debug", "retrieve./retrieval/debug",
                json={"kb_id": kb_id, "question": task["question"], "top_k": 10},
            )
            rows.append(_score(task, resp))
            if n % 20 == 0:
                print(f"  {n}/{len(sample)} done")

    summary = _summarize(args.source, rows)
    details = [{key: row[key] for key in ("id", "question", "best_rank")} for row in rows]
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    out = common.RESULTS / f"retrieval_{args.source}.json"
    common.write_json(out, {"summary": summary, "details": details})
    print("明细写入", out)
    flush_perf()


def _cmedqa_tasks() -> list[dict]:
    """qrels（score>=1）的金标 pid 映射到语料原文，产出多金标查询任务。"""
    root = common.DATA / "retrieval"
    corpus = {
        c["pid"]: common.norm(c["text"]) for c in common.read_jsonl(root / "corpus_eval.jsonl")
    }
    by_qid = defaultdict(set)
    for rel in common.read_jsonl(root / "qrels.jsonl"):
        if rel["score"] >= 1 and rel["pid"] in corpus:
            by_qid[rel["qid"]].add(corpus[rel["pid"]])
    return [
        {"id": q["id"], "question": q["text"], "gold": by_qid[q["id"]]}
        for q in common.read_jsonl(root / "queries.jsonl")
        if q["id"] in by_qid
    ]


def _huatuo_tasks() -> list[dict]:
    """无 qrels：金标答案文本自身当唯一金标（包含判定）。"""
    return [
        {"id": it["id"], "question": it["questions"][0], "gold": {common.norm(it["gold_answer"])}}
        for it in common.read_jsonl(common.DATA / "qa_open_test.jsonl")
    ]


def _score(task: dict, resp: dict) -> dict:
    """仅匹配最终 evidence。每条金标只计首次命中，空正文占位但不匹配。"""
    evidence = [common.norm(h.get("content") or "") for h in resp.get("evidence") or []]
    ranks = []
    for gold in task["gold"]:
        for rank, text in enumerate(evidence, 1):
            if text and gold and (gold in text or text in gold):
                ranks.append(rank)
                break

    row = {"id": task["id"], "question": task["question"], "best_rank": min(ranks, default=0)}
    for k in Ks:
        hits = sum(rank <= k for rank in ranks)
        row[f"precision@{k}"] = hits / k
        row[f"recall@{k}"] = hits / len(task["gold"]) if task["gold"] else 0.0
    vector = resp.get("vector") or []
    if vector:
        row["cosine"] = max(h.get("cosine") or h.get("score") or 0.0 for h in vector[:10])
    return row


def _summarize(source: str, rows: list[dict]) -> dict:
    """先按题平均 P、R，再用未舍入的均值计算 F1。"""
    n = len(rows)
    summary = {"source": source, "n": n}
    for k in Ks:
        p = sum(row[f"precision@{k}"] for row in rows) / n
        r = sum(row[f"recall@{k}"] for row in rows) / n
        summary[f"precision@{k}"] = round(p, 4)
        summary[f"recall@{k}"] = round(r, 4)
        summary[f"f1@{k}"] = round(2 * p * r / (p + r), 4) if p + r else 0.0
    ranks = (row["best_rank"] for row in rows)
    summary["mrr@10"] = round(sum(1 / rank for rank in ranks if rank) / n, 4)
    cosines = [row["cosine"] for row in rows if "cosine" in row]
    if cosines:
        summary["cosine_top1_mean"] = round(sum(cosines) / len(cosines), 4)
    return summary
