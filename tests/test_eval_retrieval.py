"""检索评测离线回归，只使用合成数据和模拟客户端。"""

from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, call

from tests.medeval import common, retrieve


def test_cmedqa_groups_once_in_query_order(monkeypatch):
    files = {
        "queries.jsonl": [{"id": i, "text": str(i)} for i in (2, 3, 1)],
        "corpus_eval.jsonl": [
            {"pid": 1, "text": "甲。"}, {"pid": 2, "text": "甲"}, {"pid": 3, "text": "乙"},
        ],
        "qrels.jsonl": iter([
            {"qid": 1, "pid": 1, "score": 1},
            {"qid": 2, "pid": 3, "score": 2},
            {"qid": 1, "pid": 2, "score": 1},
            {"qid": 1, "pid": 3, "score": 1},
            {"qid": 3, "pid": 1, "score": 0.5},
            {"qid": 3, "pid": 9, "score": 1},
        ]),
    }
    monkeypatch.setattr(common, "read_jsonl", lambda path: files[path.name])
    assert retrieve._cmedqa_tasks() == [
        {"id": 2, "question": "2", "gold": {"乙"}},
        {"id": 1, "question": "1", "gold": {"甲", "乙"}},
    ]


def test_only_evidence_matches_and_empty_content_keeps_rank():
    task = {"id": 1, "question": "问题", "gold": {"甲"}}
    other = [{"content": "甲"}]
    miss = retrieve._score(task, {"evidence": [], "fused": other, "reranked": other})
    assert miss["best_rank"] == 0
    assert "cosine_top1_mean" not in retrieve._summarize("huatuo", [miss])

    evidence = [{}, {"content": None}, {"content": " 。 "}, {"content": "甲"}]
    hit = retrieve._score(task, {"evidence": evidence})
    assert hit["best_rank"] == 4
    assert hit["recall@3"] == 0
    assert hit["recall@5"] == 1


def test_retrieve_metrics_and_output(monkeypatch):
    tasks = [
        {"id": 1, "question": "多金标", "gold": {"甲", "乙丙"}},
        {"id": 2, "question": "单金标", "gold": {"丁"}},
    ]
    login, write_json, flush = MagicMock(), Mock(), Mock()
    post = login.return_value.__enter__.return_value.timed_post
    post.side_effect = [
        {
            "evidence": [{"content": "含甲"}, {"content": "甲"}, {"content": "乙"}],
            "vector": [{"cosine": 0.6, "score": 1}, {"score": 0.8}] + [{}] * 8 + [{"cosine": 1}],
        },
        {"evidence": [{"content": "无关"}, {"content": "丁"}]},
    ]
    monkeypatch.setattr(retrieve, "_cmedqa_tasks", lambda: tasks)
    monkeypatch.setattr(retrieve, "login", login)
    monkeypatch.setattr(retrieve, "flush_perf", flush)
    monkeypatch.setattr(common, "require_kb", lambda source: 7)
    monkeypatch.setattr(common, "write_json", write_json)
    args = SimpleNamespace(source="cmedqa", limit=2, base="offline", username="", password="")
    retrieve.cmd_retrieve(args)

    assert post.call_args_list == [
        call("/retrieval/debug", "retrieve./retrieval/debug",
             json={"kb_id": 7, "question": q, "top_k": 10})
        for q in ("多金标", "单金标")
    ]
    flush.assert_called_once_with()
    path, result = write_json.call_args.args
    assert path == common.RESULTS / "retrieval_cmedqa.json"
    assert result["details"] == [
        {"id": 1, "question": "多金标", "best_rank": 1},
        {"id": 2, "question": "单金标", "best_rank": 2},
    ]
    assert result["summary"] == {
        "source": "cmedqa", "n": 2,
        "precision@1": 0.5, "recall@1": 0.25, "f1@1": 0.3333,
        "precision@3": 0.5, "recall@3": 1.0, "f1@3": 0.6667,
        "precision@5": 0.3, "recall@5": 1.0, "f1@5": 0.4615,
        "precision@10": 0.15, "recall@10": 1.0, "f1@10": 0.2609,
        "mrr@10": 0.75, "cosine_top1_mean": 0.8,
    }
