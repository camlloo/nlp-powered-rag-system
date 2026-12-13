"""上传幂等台账：同 Idempotency-Key 请求的认领、回放与完成。

协议要点（upload_idempotency 表，见 app/db/upload_guard.py）：

- **认领**：插入 pending 行（冲突则复用），在行锁下核对请求身份与摘要；
  同键不同内容直接 409，不覆盖第一次请求。
- **回放**：已完成的记录只回放结果，绝不再次执行上传或触碰对象存储。
- **不确定态**：pending 但 token 不匹配，说明另一请求仍在进行（或结果不确定），
  明确拒绝，等待人工核查；不自动重试、不抢占。
- **完成**：只有持有同一 token 的登记事务能把 pending 置为 completed。
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.errors import Conflict
from app.db.upload_guard import upload_idempotency
from app.schemas.api import DocumentUploaded


@dataclass(frozen=True)
class IdempotencyKey:
    """一次请求的幂等身份：谁、从哪个路由、用什么键、请求内容摘要。"""

    identity_hash: str
    user_id: int
    route: str
    request_key: str
    request_digest: str
    token: str


def open_ledger(session: Session, key: IdempotencyKey | None) -> IdempotencyLedger:
    """未带 Idempotency-Key（key 为空）时得到空台账：所有操作都不做任何事。"""
    return IdempotencyLedger(session, key)


class IdempotencyLedger:
    def __init__(self, session: Session, key: IdempotencyKey | None) -> None:
        self._session = session
        self._key = key

    def claim(self) -> DocumentUploaded | None:
        """登记 / 认领幂等键；已完成且内容一致时返回回放结果。"""
        if self._key is None:
            return None
        key = self._key
        self._session.execute(
            insert(upload_idempotency)
            .values(
                identity_hash=key.identity_hash,
                user_id=key.user_id,
                route=key.route,
                request_key=key.request_key,
                request_digest=key.request_digest,
                state="pending",
                token=key.token,
            )
            .on_conflict_do_nothing(index_elements=["identity_hash"])
        )
        record = self._lock()
        if (record["user_id"], record["route"], record["request_key"]) != (
            key.user_id,
            key.route,
            key.request_key,
        ) or record["request_digest"] != key.request_digest:
            raise Conflict("相同 Idempotency-Key 但请求内容不同")
        if record["state"] == "completed":
            body = DocumentUploaded(
                job_id=record["job_id"],
                document_id=record["document_id"],
                version_no=record["version_no"],
                kb_id=record["kb_id"],
            )
            self._session.rollback()
            return body
        if record["token"] != key.token:
            raise Conflict("该幂等请求尚未完成或结果不确定，需人工核查")
        return None

    def require_pending(self) -> None:
        """登记前复核：本次请求仍是 pending 且 token 未被他人取代。"""
        if self._key is None:
            return
        record = self._lock()
        if record["state"] != "pending" or record["token"] != self._key.token:
            raise Conflict("上传幂等状态已改变，无法登记")

    def complete(
        self, *, job_id: int, document_id: int, version_no: int, kb_id: int
    ) -> None:
        if self._key is None:
            return
        result = self._session.execute(
            update(upload_idempotency)
            .where(
                upload_idempotency.c.identity_hash == self._key.identity_hash,
                upload_idempotency.c.state == "pending",
                upload_idempotency.c.token == self._key.token,
            )
            .values(
                state="completed",
                token=None,
                job_id=job_id,
                document_id=document_id,
                version_no=version_no,
                kb_id=kb_id,
            )
        )
        if result.rowcount != 1:
            raise Conflict("上传幂等状态已改变，无法登记")

    def discard(self) -> None:
        """知识库在写入期间被删除：本次结果不登记，释放幂等键供后续重试。"""
        if self._key is None:
            return
        self._session.execute(
            delete(upload_idempotency).where(
                upload_idempotency.c.identity_hash == self._key.identity_hash
            )
        )

    def _lock(self):
        return (
            self._session.execute(
                select(upload_idempotency)
                .where(upload_idempotency.c.identity_hash == self._key.identity_hash)
                .with_for_update()
            )
            .mappings()
            .one()
        )
