"""评测流程离线回归。题库和结果都放在临时目录，HTTP 和模型使用替身。"""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from app.api import eval as eval_api
from app.gateways.mock import MockChatGateway
from tests.medeval import client as api
from tests.medeval import common, mcq, preference, qa, ragas_eval


@pytest.fixture
def evaluation(tmp_path, monkeypatch):
    results = tmp_path / "results"
    for module in (common, mcq):
        monkeypatch.setattr(module, "DATA", tmp_path)
    for module in (common, mcq, api):
        monkeypatch.setattr(module, "RESULTS", results)
    monkeypatch.setattr(common, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(eval_api, "_results_dir", lambda: results)
    monkeypatch.setattr(api, "_perf_times", {})
    monkeypatch.setattr(api, "_perf_fails", {})
    monkeypatch.setattr(api.time, "sleep", lambda seconds: None)
    common.save_state({"huatuo_kb_id": 7})
    common.write_jsonl(tmp_path / "qa_open_test.jsonl", [
        {"id": i, "questions": [f"问题{i}"], "gold_answer": f"参考{i}"} for i in range(3)
    ])
    return SimpleNamespace(base="https://offline.invalid/", username="test", password="test",
                           no_judge=False, no_cosine=True, limit=2, kb_source="none")


@pytest.fixture
def responses(monkeypatch):
    """拦截评测客户端的请求，保留真实的 URL 拼接、计时和重试逻辑。"""
    respond = Mock(return_value=httpx.Response(200, json={"answer": "系统回答"}))

    def send(self, request, **kwargs):
        if request.url.path == "/api/v1/auth/login":
            return httpx.Response(200, json={"access_token": "offline"}, request=request)
        response = respond(request)
        response.request = request
        return response

    monkeypatch.setattr(httpx.Client, "send", send)
    return respond


def test_qa_without_models(evaluation, responses, monkeypatch):
    evaluation.no_judge = True
    monkeypatch.setattr(qa, "make_judge", lambda: pytest.fail("已禁用裁判"))
    monkeypatch.setattr(qa, "make_embeddings", lambda: pytest.fail("已禁用余弦"))
    qa.cmd_qa(evaluation)
    overview = eval_api.eval_overview(None)
    assert overview["qa"] == {
        "n": 2, "judge_parse_fail": 0, "mean_score": None,
        "dim_means_0_5": None, "cosine_gold_mean": None,
    }
    assert overview["system_perf"]["qa./qa"]["n_ok"] == 2
    assert all(row["score"] is None for row in eval_api.eval_details("qa", None)["rows"])


def test_qa_and_blind_review_share_samples(evaluation, responses, monkeypatch):
    for module in (qa, preference):
        monkeypatch.setattr(module, "make_judge", lambda: MockChatGateway("直接回答"))
    monkeypatch.setattr(qa, "ask_judge", Mock(side_effect=[
        {"score": "1", "dims": {"准确性": "4", "安全性": "无效"}}, {"parse_error": "bad"},
    ]))
    monkeypatch.setattr(preference, "ask_judge", Mock(side_effect=[
        {"综合": "一", "准确性": "B"}, {"parse_error": "bad"},
    ]))
    qa.cmd_qa(evaluation)
    preference.cmd_preference(evaluation)
    answers = eval_api.eval_details("qa", None)["rows"]
    votes = eval_api.eval_details("preference", None)["rows"]
    assert [r["id"] for r in answers] == [r["id"] for r in votes] == [2, 0]
    assert [r["swapped"] for r in votes] == [True, False]
    overview = eval_api.eval_overview(None)
    assert overview["qa"]["mean_score"] == 0.5
    assert overview["qa"]["dim_means_0_5"] == {"准确性": 4.0}
    summary = overview["preference"]["no_reference"]
    assert summary["judge_parse_fail"] == overview["qa"]["judge_parse_fail"] == 1
    assert summary["winrate_pct"]["综合"] == {"rag": 0, "bare": 50, "tie": 0}
    assert summary["winrate_pct"]["准确性"]["rag"] == 50
    assert summary["winrate_pct"]["完整性"]["tie"] == 50
    assert set(overview["system_perf"]) == {"qa./qa", "preference./qa", "preference.裸模型直答"}


def test_mcq_strict_and_answered_accuracy(evaluation, responses, capsys):
    common.write_jsonl(common.DATA / "mcq_zh.jsonl", [
        {"id": i, "subject": "内科", "question": "选哪项", "answer": "B",
         "options": {"A": "甲", "B": "乙", "C": "丙", "D": "丁"}} for i in range(2)
    ])
    responses.side_effect = [httpx.Response(200, json={"answer": text})
                             for text in ("A 不符合，答案是 B", "依据不足")]
    mcq.cmd_mcq(evaluation)
    assert '"内科": "1/2"' in capsys.readouterr().out
    assert "kb_id" not in json.loads(responses.call_args.args[0].content)
    assert eval_api.eval_overview(None)["mcq"] == {
        "n": 2, "overall_acc": 0.5, "answered": 1, "no_option": 1, "answered_acc": 1.0,
        "by_subject": {"内科": {"correct": 1, "total": 2}},
    }


def test_ragas_skips_incomplete_pairs_and_records_retries(evaluation, responses):
    responses.side_effect = [
        httpx.Response(503), httpx.Response(200, json={"evidence": [{"content": "资料"}]}),
        httpx.Response(200, json={"answer": "回答"}), httpx.Response(200, json={}),
        httpx.ConnectError("offline"), httpx.Response(502), httpx.Response(503),
    ]
    with api.login(evaluation.base, "test", "test") as client:
        rows = ragas_eval._pipeline_rows(client, 7, common.sample_questions(2), 3)
    assert client.http.is_closed
    assert rows == [{"user_input": "问题2", "retrieved_contexts": ["资料"],
                     "response": "回答", "reference": "参考2"}]
    api.flush_perf()
    stats = eval_api.eval_overview(None)["system_perf"]
    assert stats["ragas./qa"]["success_rate"] == 0.25
    assert stats["ragas./retrieval/debug"]["n_fail"] == 1


def test_client_does_not_retry_invalid_input(evaluation, responses):
    responses.return_value = httpx.Response(422)
    with api.login(evaluation.base, "test", "test") as client, pytest.raises(httpx.HTTPStatusError):
        client.answer("问题", 7, "qa")
    assert responses.call_count == 1
