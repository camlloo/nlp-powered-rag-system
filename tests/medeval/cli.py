"""医疗问答系统评测脚本（对 tests/data/medical/ 测试集跑真实管线）。

依赖：先启动后端（WSL docker 里的 pgvector + `uv run uvicorn app.main:app`），
评测通过 HTTP 调 /api/v1 的检索/QA 接口，不绕过任何线上逻辑。
文本归一化与向量化直接复用 app/ 的系统实现（cleaning / gateways），
评测侧只做接口适配与指标计算，不另写一套预处理。

子命令：
    ingest   建库并上传知识库语料（kb/cmedqa 或 kb/huatuo 分片 md）
    retrieve 检索评测：recall@1/5/10 + MRR@10（cmedqa 用 qrels；huatuo 用金标答案包含判定）
    qa       端到端开放问答：调 /qa，LLM judge 对照参考答案给二元分 + 0-5 五维分
             （准确性/完整性/逻辑性/专业性/安全性），另算答案-金标余弦相似度与耗时
    mcq      选择题：CMMLU 医学子集走 /qa，抽取选项字母算准确率
    ragas    RAGAS 指标化评测：faithfulness / answer_relevancy /
             context_precision / context_recall（huatuo 走真实管线；
             synthetic 不需要后端，仍会调用真实模型）
    preference 盲评胜出率（借鉴王永刚论文表 4-4~4-6）：本系统 RAG 回答 vs
             同底座裸模型直答，裁判对五维+综合逐维选优，统计分维胜出率

所有走接口的命令同时记录客户端耗时与成功率，合并写入 results/system_perf.json
（借鉴论文 §5.6.3 性能效率指标）。

示例：
    uv run python tests/eval_medical.py ingest --source all
    uv run python tests/eval_medical.py retrieve --source cmedqa --limit 200
    uv run python tests/eval_medical.py qa --limit 30
    uv run python tests/eval_medical.py mcq --limit 100
    uv run python tests/eval_medical.py ragas --limit 20
    uv run python tests/eval_medical.py ragas --source synthetic --limit 3   # 自检
    uv run python tests/eval_medical.py preference --limit 50
"""

from __future__ import annotations

import argparse

from .common import DEFAULT_BASE, DEFAULT_PASS, DEFAULT_USER
from .ingest import cmd_ingest
from .mcq import cmd_mcq
from .preference import cmd_preference
from .qa import cmd_qa
from .ragas_eval import cmd_ragas
from .retrieve import cmd_retrieve


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--base", default=DEFAULT_BASE)
    p.add_argument("--username", default=DEFAULT_USER)
    p.add_argument("--password", default=DEFAULT_PASS)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("ingest")
    s.add_argument("--source", choices=["cmedqa", "huatuo", "all"], default="all")
    s.add_argument("--max-files", type=int, default=0, help="调试用：限制上传分片数")
    s.set_defaults(fn=cmd_ingest)

    s = sub.add_parser("retrieve")
    s.add_argument("--source", choices=["cmedqa", "huatuo"], default="cmedqa")
    s.add_argument("--limit", type=int, default=200)
    s.set_defaults(fn=cmd_retrieve)

    s = sub.add_parser("qa")
    s.add_argument("--limit", type=int, default=30)
    s.add_argument("--no-judge", action="store_true", help="只跑系统回答，不调 judge 模型")
    s.add_argument("--no-cosine", action="store_true", help="跳过答案-金标余弦相似度")
    s.set_defaults(fn=cmd_qa)

    s = sub.add_parser("preference")
    s.add_argument("--limit", type=int, default=50)
    s.set_defaults(fn=cmd_preference)

    s = sub.add_parser("mcq")
    s.add_argument("--limit", type=int, default=100)
    s.add_argument("--kb-source", choices=["cmedqa", "huatuo", "none"], default="huatuo")
    s.set_defaults(fn=cmd_mcq)

    s = sub.add_parser("ragas")
    s.add_argument("--source", choices=["huatuo", "synthetic"], default="huatuo",
                   help="huatuo 通过后端采集，synthetic 跳过后端，两种模式都调用真实模型")
    s.add_argument("--limit", type=int, default=20)
    s.add_argument("--top-k", type=int, default=6, help="检索上下文块数")
    s.add_argument("--timeout", type=int, default=180, help="单指标 LLM 调用超时（秒）")
    s.add_argument("--concurrency", type=int, default=4)
    s.set_defaults(fn=cmd_ragas)

    args = p.parse_args()
    args.fn(args)
