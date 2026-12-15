"""ragas 评测维度：RAGAS 框架的四项指标化评测。

样本来源两种：huatuo 真实管线（/retrieval/debug 取上下文 + /qa 取回答）；
synthetic 用参考答案构造样本，跳过后端，仍调用真实模型评分。
embedding 复用系统网关适配器；LLM 因 RAGAS 框架接口限制保留 ChatOpenAI 直连。

四个指标的白话含义：

- faithfulness（忠实度）：答案里每句话在检索到的上下文里有没有依据。
  框架把答案拆成一条条断言，逐条核对——分低就是幻觉多。
- answer_relevancy（答案相关性）：回答是否切题。框架从答案反向猜几个
  问题，和原问题做向量相似度——答非所问分就低。
- context_precision（上下文精确率）：检回来的资料有没有用、有没有排得
  靠前——对着参考答案判每条上下文是否真被需要。
- context_recall（上下文召回率）：参考答案需要的要点，检索上下文覆盖
  了几成——低说明该找的资料没找回来。
"""

from __future__ import annotations

import json
import sys

from .client import flush_perf, login, timed_post_retry
from .common import RESULTS, require_kb, sample_questions, write_json
from .models import make_embeddings


def cmd_ragas(args) -> None:
    """RAGAS 指标化评测：faithfulness / answer_relevancy /
    context_precision / context_recall 四指标。

    样本采集（--source huatuo，真实管线）：逐题调 /retrieval/debug 取 evidence
    作上下文、调 /qa 取回答，金标答案作 reference；重试后仍失败的样本跳过并计数。
    自检模式（--source synthetic）：金标答案同时充当上下文与回答，四项应接近
    满分，只验证模型/端点配置而非系统能力，不需要后端。
    输出：stdout 逐样本得分表 + results/ragas_summary.json（各指标列均值）
          + results/ragas_details.json（逐样本明细）。
    """
    import warnings

    warnings.filterwarnings("ignore", category=DeprecationWarning)
    _ragas_shim()
    from ragas.dataset_schema import EvaluationDataset
    from ragas.evaluation import evaluate
    from ragas.metrics import (
        Faithfulness,
        LLMContextPrecisionWithReference,
        LLMContextRecall,
        ResponseRelevancy,
    )
    from ragas.run_config import RunConfig

    items = sample_questions(args.limit)
    if args.source == "synthetic":
        rows = _synthetic_rows(items)
    else:
        kb_id = require_kb("huatuo")
        with login(args.base, args.username, args.password) as client:
            rows = _pipeline_rows(client, kb_id, items, args.top_k)
        flush_perf()
        if not rows:
            raise SystemExit("没有采集到完整的问答样本，已保留上次的 RAGAS 结果")

    llm, embeddings = _ragas_models()
    dataset = EvaluationDataset.from_list(rows)  # 0.4.3：from_list 直接吃 dict 行
    # 四个指标由 RAGAS 内部对每个样本做多次 LLM 拆解与核对，
    # 超时/并发都交给 RunConfig 控制
    result = evaluate(
        dataset=dataset,
        metrics=[Faithfulness(), ResponseRelevancy(),
                 LLMContextPrecisionWithReference(), LLMContextRecall()],
        llm=llm, embeddings=embeddings,
        run_config=RunConfig(timeout=args.timeout, max_workers=args.concurrency),
    )
    df = result.to_pandas()
    # 不同 RAGAS 版本里 context_precision 的列名有变体（with_reference 后缀），
    # 按实际返回的列收集，缺哪个算哪个
    metric_cols = [c for c in ("faithfulness", "answer_relevancy",
                               "context_precision", "llm_context_precision_with_reference",
                               "context_recall") if c in df.columns]
    # 每个指标 = 全部样本该列的均值（0~1）；n 是成功采集的样本数，
    # 接口失败被跳过的题不计入分母，看结果时对照 skipped 判断覆盖度
    summary = {"source": args.source, "n": len(rows),
               **{c: round(float(df[c].mean()), 4) for c in metric_cols}}
    print(df[metric_cols].to_string())
    print(json.dumps(summary, ensure_ascii=False, indent=2))

    write_json(RESULTS / "ragas_summary.json", summary)
    df.to_json(RESULTS / "ragas_details.json", orient="records", force_ascii=False, indent=2)
    print("明细写入", RESULTS / "ragas_details.json")


def _synthetic_rows(items: list[dict]) -> list[dict]:
    """用参考答案同时充当上下文和回答，供模型评分自检。"""
    return [{"user_input": it["questions"][0],
             "retrieved_contexts": [it["gold_answer"]],
             "response": it["gold_answer"],
             "reference": it["gold_answer"]} for it in items]


def _pipeline_rows(client, kb_id: int, items: list[dict], top_k: int) -> list[dict]:
    """只有检索和问答都返回结果的样本才能参与 RAGAS 评分。"""
    rows, skipped = [], 0
    for n, it in enumerate(items, 1):
        question = it["questions"][0]
        payload = {"kb_id": kb_id, "question": question}
        dbg, err1 = timed_post_retry(
            client, "/retrieval/debug", "ragas./retrieval/debug", json={**payload, "top_k": top_k}
        )
        qa, err2 = timed_post_retry(client, "/qa", "ragas./qa", json=payload)
        if dbg is None or qa is None:
            # 样本必须同时有上下文和回答才能算 RAGAS 四指标，
            # 重试后仍缺任何一个就整条跳过，不拿残缺样本污染得分
            skipped += 1
            print(f"  跳过样本[{n}/{len(items)}] 接口失败 {question[:24]} {err1}{err2}")
            continue
        contexts = [h["content"] for h in (dbg.get("evidence") or []) if h.get("content")]
        rows.append({"user_input": question, "retrieved_contexts": contexts,
                     "response": qa.get("answer") or "",
                     "reference": it["gold_answer"]})
        print(f"  采集样本 [{n}/{len(items)}] {question[:26]}… 上下文 {len(contexts)} 块")
    if skipped:
        print(f"接口重试后仍失败跳过 {skipped} 条")
    return rows


def _ragas_shim() -> None:
    """ragas 0.4.3 启动时 import langchain_community.chat_models.vertexai，
    该模块在 langchain-community 0.4 中已被移除；VertexAI 分支百炼场景永远走不到，
    补一个惰性 stub 即可复用其余全部功能（不改第三方包源码）。"""
    import types

    name = "langchain_community.chat_models.vertexai"
    try:
        import importlib

        importlib.import_module(name)
        return  # 旧版 langchain-community 自带，无需处理
    except ImportError:
        pass
    stub = types.ModuleType(name)

    class ChatVertexAI:
        def __init__(self, *a, **kw):
            raise RuntimeError("VertexAI 模型在本环境不可用（评测走百炼，不涉及）")

    stub.ChatVertexAI = ChatVertexAI  # type: ignore[attr-defined]
    sys.modules[name] = stub
    import langchain_community.llms as lc_llms

    if not hasattr(lc_llms, "VertexAI"):
        lc_llms.VertexAI = ChatVertexAI


def _ragas_models():
    """RAGAS 所需的模型对象。

    向量化：包系统向量网关的适配器（make_embeddings）——RAGAS 只要
    embed_documents / embed_query 两个方法，真实生成仍是系统实现。
    LLM：RAGAS 框架强依赖 LangChain 的 ChatModel 接口（内部自行组装消息、
    answer_relevancy 还要 n>1 采样），系统 ChatGateway 是 async 单轮接口
    无法直接套用，这里保留 ChatOpenAI 直连（同一套 get_settings 配置），
    是脚本里唯一不走系统网关的模型调用。
    enable_thinking=False：qwen3 思考模式会拖慢裁判调用，且与 RAGAS
    answer_relevancy 的 n>1 采样请求冲突（百炼端点 400）。
    """
    from langchain_openai import ChatOpenAI
    from ragas.embeddings import LangchainEmbeddingsWrapper
    from ragas.llms import LangchainLLMWrapper

    from app.core.config import get_settings

    s = get_settings()
    chat = ChatOpenAI(model=s.chat_model, base_url=s.model_base_url,
                      api_key=s.dashscope_api_key,
                      extra_body={"enable_thinking": False})
    return LangchainLLMWrapper(chat), LangchainEmbeddingsWrapper(make_embeddings())
