"""医疗问答系统测试集构建脚本（数据来源 data/medical/raw/，输出 tests/data/medical/）。

原始数据来源（均走 hf-mirror.com，获取命令见 tests/data/medical/README.md）：
- FreedomIntelligence/huatuo_encyclopedia_qa  华佗百科问答（开放问答，长答案）
- C-MTEB/CmedqaRetrieval(+qrels)              cMedQA 医疗检索评测三元组（10w 语料/3999 查询/qrels）
- lmlmcat/cmmlu                                CMMLU 医学子集（中文选择题）

用法：
    uv run python tests/build_medical_evalset.py
"""

from __future__ import annotations

import ast
import csv
import json
import random
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.medeval.common import DATA, ROOT, SEED, read_jsonl, write_jsonl

RAW = ROOT / "data" / "medical" / "raw"
OUT = DATA

# CMMLU 中医学相关子集（解剖/临床知识/医学统计/预防营养/内科学/中医等）
CMMLU_MEDICAL_SUBJECTS = [
    "anatomy",
    "clinical_knowledge",
    "college_medicine",
    "college_medical_statistics",
    "genetics",
    "nutrition",
    "professional_medicine",
    "traditional_chinese_medicine",
]

CORPUS_EVAL_SIZE = 10000  # 检索评测语料抽样规模（全部金标文档 + 随机干扰）
DOCS_PER_KB_FILE = 250   # 知识库 md 分片：每文件文档数（控制单文件在几 MB 内）


def _read_parquet(path: Path) -> list[dict]:
    import pyarrow.parquet as pq

    return pq.read_table(path).to_pylist()


def _py(value):
    """字段可能是真 JSON 数组，也可能是字符串化的 Python 列表。"""
    return ast.literal_eval(value) if isinstance(value, str) else value


def load_huatuo(path: Path) -> list[dict]:
    """华佗百科问答：questions 是“同义改写组”的列表，answers 是百科式长答案。"""
    items = []
    for obj in read_jsonl(path):
        q_groups = _py(obj["questions"])
        answers = _py(obj["answers"])
        for i, qg in enumerate(q_groups):
            variants = qg if isinstance(qg, list) else [qg]
            ans = answers[i] if i < len(answers) else ""
            if isinstance(ans, list):
                ans = ans[0] if ans else ""
            if variants and ans.strip():
                items.append({"questions": variants, "gold_answer": ans.strip()})
    return items


def build_open_qa() -> dict[str, int]:
    counts = {}
    # dev 供管线调试；test 才是报分口径，报告/评测只取 qa_open_test
    for split, src in [("test", "huatuo_enc_test.jsonl"), ("dev", "huatuo_enc_val.jsonl")]:
        items = load_huatuo(RAW / src)
        rows = [
            {"id": f"huatuo-enc-{split}-{i:05d}", "questions": it["questions"],
             "gold_answer": it["gold_answer"],
             "source": "FreedomIntelligence/huatuo_encyclopedia_qa"}
            for i, it in enumerate(items)
        ]
        write_jsonl(OUT / f"qa_open_{split}.jsonl", rows)
        counts[f"qa_open_{split}"] = len(rows)
    return counts


def build_mcq() -> int:
    rows = []
    for subject in CMMLU_MEDICAL_SUBJECTS:
        path = RAW / "cmmlu" / "test" / f"{subject}.csv"
        if not path.exists():
            continue
        with path.open(encoding="utf-8", newline="") as f:
            for i, rec in enumerate(csv.DictReader(f)):
                rec = {k.lower().strip(): v for k, v in rec.items() if k}
                options = {K: rec[K.lower()] for K in "ABCD" if rec.get(K.lower())}
                answer = (rec.get("answer") or "").strip().upper()
                # 题干选项残缺、答案不是 A-D 字母的题直接丢弃：
                # 保证进入评测的每一题都有唯一可判定的标准答案
                if not rec.get("question") or answer not in "ABCD":
                    continue
                rows.append({"id": f"cmmlu-{subject}-{i:04d}", "subject": subject,
                             "question": rec["question"].strip(), "options": options,
                             "answer": answer, "source": "lmlmcat/cmmlu"})
    write_jsonl(OUT / "mcq_zh.jsonl", rows)
    return len(rows)


def _write_kb_parts(source: str, title: str, docs: list[tuple[str, str]], size: int) -> int:
    directory = OUT / "kb" / source
    directory.mkdir(parents=True, exist_ok=True)
    for old in directory.glob("*.md"):
        old.unlink()
    # 文件名带源前缀：对象 key 是（日期,用户,文件名）粒度，跨库同名同日上传会冲突
    starts = range(0, len(docs), size)
    for part, start in enumerate(starts):
        block = docs[start:start + size]
        body = "\n".join(f"## {heading}\n\n{text}\n" for heading, text in block)
        path = directory / f"{source}-part-{part:03d}.md"
        path.write_text(f"# {title}-{part:03d}\n\n{body}", encoding="utf-8", newline="\n")
    return len(starts)


def build_retrieval_and_kb() -> dict:
    corpus = _read_parquet(RAW / "cmedqa_corpus.parquet")
    queries = _read_parquet(RAW / "cmedqa_queries.parquet")
    qrels = [
        {"qid": r["qid"], "pid": r["pid"], "score": int(r["score"])}
        for r in _read_parquet(RAW / "cmedqa_qrels.parquet")
    ]

    text_of = {c["id"]: c["text"].strip() for c in corpus}
    gold_pids = {r["pid"] for r in qrels if r["score"] >= 1 and r["pid"] in text_of}

    # 评测语料 = 全部金标文档 + 随机干扰文档（固定种子，可复现）。
    # 干扰文档越多检索越难，recall@k 越接近真实使用水平；
    # 金标文档必须全量在库，否则系统找对了也会因"库里根本没有"记成漏检
    # 全局统一随机种子：数据集重建多少次都一模一样，
    # 不同代码版本跑出的分数才可直接对比——指标差异只来自系统本身
    rng = random.Random(SEED)
    distractors = [pid for pid in text_of if pid not in gold_pids]
    rng.shuffle(distractors)
    eval_pids = sorted(gold_pids) + distractors[: max(0, CORPUS_EVAL_SIZE - len(gold_pids))]

    retrieval = OUT / "retrieval"
    write_jsonl(retrieval / "queries.jsonl",
                [{"id": q["id"], "text": q["text"].strip()} for q in queries if q["text"].strip()])
    write_jsonl(retrieval / "qrels.jsonl", qrels)
    docs = [(pid, text_of[pid]) for pid in eval_pids]
    write_jsonl(retrieval / "corpus_eval.jsonl", ({"pid": pid, "text": text} for pid, text in docs))

    # 知识库分片 md：cMedQA 语料（按 pid 标题分块，金标可经文本包含关系回判）
    cmedqa_files = _write_kb_parts("cmedqa", "医疗问答语料库-cMedQA", docs, DOCS_PER_KB_FILE)

    # 知识库分片 md：华佗百科答案（开放问答端到端用，金标文档=百科条目答案）
    items = load_huatuo(RAW / "huatuo_enc_test.jsonl")
    huatuo_files = _write_kb_parts(
        "huatuo", "医疗百科知识库", [(it["questions"][0], it["gold_answer"]) for it in items], 100
    )

    return {"retrieval_queries": len(queries), "qrels": len(qrels),
            "gold_docs": len(gold_pids), "corpus_eval": len(eval_pids),
            "kb_cmedqa_files": cmedqa_files, "kb_huatuo_items": len(items),
            "kb_huatuo_files": huatuo_files}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = {}
    manifest.update(build_open_qa())
    manifest["mcq_zh"] = build_mcq()
    manifest.update(build_retrieval_and_kb())
    (OUT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                       encoding="utf-8", newline="\n")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    print(f"\n已输出到 {OUT}")


if __name__ == "__main__":
    main()
