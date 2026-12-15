"""ingest 评测维度：建评测知识库并上传语料，等索引任务收敛。

这是其余评测的前置步骤：语料经真实的上传协议入库、由 worker 建好快照后，
retrieve/qa/mcq/preference/ragas 才有东西可评。
"""

from __future__ import annotations

import sys
import time

import httpx

from .client import Client, login
from .common import DATA, KB_NAMES, STATE_FILE, load_state, save_state


def cmd_ingest(args) -> None:
    """建库上传语料（其余评测的前置步骤）。

    输入：tests/data/medical/kb/{cmedqa,huatuo}/ 下的分片 md。
    流程：登录 → 查找/创建评测知识库（优先复用同名活库；软删永久占名，
          创建撞名时依次试 -r2..-r9 后缀）→ 逐片 POST /kbs/{kb_id}/documents
          触发索引 → 轮询 /jobs/{jid} 等全部收敛。
    输出：kb_id 写入 .kb_state.json，供 retrieve/qa/mcq/preference/ragas 取用。
    调试：--max-files 只上传前 N 片，做小规模冒烟。
    """
    state = load_state()
    sources = KB_NAMES if args.source == "all" else [args.source]
    with login(args.base, args.username, args.password) as client:
        kbs = client.get("/kbs").get("items", [])
        for source in sources:
            kb_id = _ensure_kb(client, kbs, state, source)
            print(f"[{source}] kb_id={kb_id}")
            job_ids = _upload_parts(client, kb_id, source, args.max_files)
            failed = _wait_jobs(client, job_ids)
            print(f"[{source}] indexing done, failed_jobs={len(failed)}")
            state[f"{source}_kb_id"] = kb_id
            save_state(state)
    print("kb id 已写入", STATE_FILE)


def _ensure_kb(client: Client, kbs: list[dict], state: dict, source: str) -> int:
    """取该源可用的 kb_id：缓存的活库 → 同名/后缀活库 → 新建（后缀避让占名）。"""
    kb_id = state.get(f"{source}_kb_id")
    if kb_id and kb_id not in {kb["kb_id"] for kb in kbs}:
        kb_id = None  # 缓存的 kb 可能已在服务端被删除
    if kb_id:
        return kb_id
    name = KB_NAMES[source]
    # 优先复用已有同名/带后缀的活库；软删除会永久占用 (tenant,name)，
    # 因此创建时依次尝试基础名与 -r2..-r9 后缀（记忆坑：撞名直接 500）
    reuse = [kb for kb in kbs if kb["name"] == name or kb["name"].startswith(f"{name}-r")]
    if reuse:
        return reuse[0]["kb_id"]
    for try_name in [name] + [f"{name}-r{i}" for i in range(2, 10)]:
        try:
            return client.post("/kbs", json={"name": try_name})["kb_id"]
        except httpx.HTTPStatusError:
            continue
    sys.exit(f"创建知识库失败：{name} 及其后缀名均被占用")


def _upload_parts(client: Client, kb_id: int, source: str, max_files: int) -> list[int]:
    """逐片上传该源的分片 md，返回触发的索引任务 ID（重复内容无任务）。"""
    files = sorted((DATA / "kb" / source).glob("*.md"))
    if max_files:
        files = files[: max_files]
    job_ids = []
    for i, f in enumerate(files):
        with f.open("rb") as fh:
            body = client.post(
                f"/kbs/{kb_id}/documents",
                files={"file": (f.name, fh, "text/markdown")},
                data={"visibility": "private"},
            )
        if body.get("job_id"):
            job_ids.append(body["job_id"])
        print(f"  uploaded {i + 1}/{len(files)} {f.name} (job={body.get('job_id') or 'dup'})")
    return job_ids


def _wait_jobs(client: Client, job_ids: list[int]) -> set[int]:
    """轮询任务直到全部收敛；worker 高负载时连接可能瞬断，查询失败只重试不退出。"""
    pending, failed = set(job_ids), set()
    while pending:
        done_now = set()
        for jid in pending:
            try:
                st = client.get(f"/jobs/{jid}")["status"]
            except (httpx.HTTPError, OSError) as exc:
                print(f"  查询 job {jid} 失败，稍后重试: {type(exc).__name__}")
                continue
            if st == "succeeded":
                done_now.add(jid)
            elif st == "failed":
                failed.add(jid)
                done_now.add(jid)
        pending -= done_now
        if pending:
            time.sleep(5)
    return failed
