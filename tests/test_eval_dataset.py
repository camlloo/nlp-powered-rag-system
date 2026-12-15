from tests import build_medical_evalset as dataset
from tests.medeval.common import read_jsonl, write_jsonl


def test_kb_parts_cleanup(tmp_path, monkeypatch):
    monkeypatch.setattr(dataset, "OUT", tmp_path)
    directory = tmp_path / "kb" / "demo"
    docs = [("甲", "第一行\n第二行"), ("乙", "正文")]
    assert dataset._write_kb_parts("demo", "示例", docs, 2) == 1
    part = directory / "demo-part-000.md"
    assert part.read_bytes() == "# 示例-000\n\n## 甲\n\n第一行\n第二行\n\n## 乙\n\n正文\n".encode()

    keep = directory / "notes.txt"
    keep.touch()
    assert dataset._write_kb_parts("demo", "示例", [], 2) == 0
    assert list(directory.iterdir()) == [keep]


def test_retrieval_and_kb(tmp_path, monkeypatch):
    raw, out = tmp_path / "raw", tmp_path / "out"
    monkeypatch.setattr(dataset, "RAW", raw)
    monkeypatch.setattr(dataset, "OUT", out)
    monkeypatch.setattr(dataset, "CORPUS_EVAL_SIZE", 4)
    monkeypatch.setattr(dataset, "DOCS_PER_KB_FILE", 3)
    tables = {
        "cmedqa_corpus": [{"id": pid, "text": f" 文{pid} "} for pid in "zyabcd"],
        "cmedqa_queries": [{"id": 1, "text": " 问 "}, {"id": 2, "text": " "}],
        "cmedqa_qrels": [{"qid": 1, "pid": pid, "score": "1"} for pid in "zy"],
    }
    monkeypatch.setattr(dataset, "_read_parquet", lambda path: tables[path.stem])
    write_jsonl(raw / "huatuo_enc_test.jsonl", [
        {"questions": [[f"问题{i}", "改写"]], "answers": [[f" 答案{i} "]]}
        for i in range(101)
    ])

    assert dataset.build_retrieval_and_kb() == {
        "retrieval_queries": 2, "qrels": 2, "gold_docs": 2, "corpus_eval": 4,
        "kb_cmedqa_files": 2, "kb_huatuo_items": 101, "kb_huatuo_files": 2,
    }
    retrieval = out / "retrieval"
    assert read_jsonl(retrieval / "queries.jsonl") == [{"id": 1, "text": "问"}]
    assert read_jsonl(retrieval / "corpus_eval.jsonl") == [
        {"pid": pid, "text": f"文{pid}"} for pid in "yzcb"
    ]
    cmedqa = out / "kb" / "cmedqa"
    assert (cmedqa / "cmedqa-part-001.md").read_bytes() == (
        "# 医疗问答语料库-cMedQA-001\n\n## b\n\n文b\n".encode()
    )
    huatuo = out / "kb" / "huatuo"
    assert (huatuo / "huatuo-part-001.md").read_bytes() == (
        "# 医疗百科知识库-001\n\n## 问题100\n\n答案100\n".encode()
    )
