"""打印单题的检索排名和回答。用法见 python tests/debug_question.py --help。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.medeval.client import login
from tests.medeval.common import DEFAULT_BASE, DEFAULT_PASS, DEFAULT_USER, require_kb


def main() -> None:
    parser = argparse.ArgumentParser(description="查看单题的检索排名和回答")
    parser.add_argument("question")
    parser.add_argument("--kb", default="huatuo")
    parser.add_argument("--base", default=DEFAULT_BASE)
    parser.add_argument("--top-k", type=int, default=6)
    parser.add_argument("--username", default=DEFAULT_USER)
    parser.add_argument("--password", default=DEFAULT_PASS)
    parser.add_argument("--skip-qa", action="store_true")
    args = parser.parse_args()

    payload = {"kb_id": require_kb(args.kb), "question": args.question}
    with login(args.base, args.username, args.password) as client:
        debug = client.post("/retrieval/debug", json={**payload, "top_k": args.top_k})
        expanded = debug["query_expanded"][:60]
        print(f"mode={debug['mode']} status={debug['status']} 查询扩展: {expanded}")
        for channel in ("lexical", "vector", "fused", "reranked", "evidence"):
            hits = debug.get(channel) or []
            print(f"\n== {channel} ({len(hits)}) ==")
            for hit in hits[:args.top_k]:
                title = hit.get("title_path", "")[-30:]
                content = hit.get("content", "").replace("\n", " ")[:70]
                score = hit.get("score", "")
                print(f"  {hit['chunk_id']}  {score:<8} {title} | {content}")

        if not args.skip_qa:
            qa = client.post("/qa", json=payload)
            print(f"\n== /qa status={qa['status']} ==")
            print((qa.get("answer") or "")[:1200])


if __name__ == "__main__":
    main()
