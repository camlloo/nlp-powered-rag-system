"""持久化的对象写入状态与上传幂等状态（由 0006 迁移创建）。

所有对固定对象 key 的修改者必须遵循同一协议：在数据库行锁下将 ready
切换为 writing 并提交，完成对象请求及登记后才转回 ready。writing 不是
租约，不能超时释放：一次超时的远程请求可能仍在运行。

本模块同时提供协议的最小读写原语，上传（app/indexing/upload.py）与
清理（app/indexing/purge.py）复用同一组 SQL，避免两处各自拼装：
``ready --start_writing--> writing --finish_writing--> ready``。
"""

import hashlib

from sqlalchemy import BigInteger, CheckConstraint, Column, String, Table, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.base import Base

metadata = Base.metadata

upload_object_guard = Table(
    "upload_object_guard",
    metadata,
    Column("uri_hash", String(64), primary_key=True),
    Column("uri", String(1000), nullable=False),
    Column("state", String(16), nullable=False),
    Column("token", String(32), nullable=True),
    CheckConstraint("state IN ('ready','writing')", name="ck_upload_object_guard_state"),
    CheckConstraint(
        "(state = 'ready' AND token IS NULL) OR (state = 'writing' AND token IS NOT NULL)",
        name="ck_upload_object_guard_token",
    ),
)

upload_idempotency = Table(
    "upload_idempotency",
    metadata,
    Column("identity_hash", String(64), primary_key=True),
    Column("user_id", BigInteger, nullable=False),
    Column("route", String(200), nullable=False),
    Column("request_key", String(512), nullable=False),
    Column("request_digest", String(64), nullable=False),
    Column("state", String(16), nullable=False),
    Column("token", String(32), nullable=True),
    Column("job_id", BigInteger, nullable=True),
    Column("document_id", BigInteger, nullable=True),
    Column("version_no", BigInteger, nullable=True),
    Column("kb_id", BigInteger, nullable=True),
    CheckConstraint("state IN ('pending','completed')", name="ck_upload_idempotency_state"),
    CheckConstraint(
        "(state = 'pending' AND token IS NOT NULL) OR "
        "(state = 'completed' AND token IS NULL AND job_id IS NOT NULL "
        "AND document_id IS NOT NULL AND version_no IS NOT NULL AND kb_id IS NOT NULL)",
        name="ck_upload_idempotency_result",
    ),
)


def object_uri_hash(uri: str) -> str:
    """屏障表主键：对象 URI 的 SHA-256（定长，避免把长 URI 当主键）。"""
    return hashlib.sha256(uri.encode("utf-8")).hexdigest()


def ensure_guard_row(session: Session, *, uri: str) -> None:
    """确保屏障行存在（迁移后首次接触该 URI 时创建 ready 行）。"""
    session.execute(
        insert(upload_object_guard)
        .values(uri_hash=object_uri_hash(uri), uri=uri, state="ready", token=None)
        .on_conflict_do_nothing(index_elements=["uri_hash"])
    )


def lock_guard(session: Session, uri_hash: str):
    """行锁读取屏障行；调用方持有锁直至事务结束。缺行返回 None。"""
    return (
        session.execute(
            select(upload_object_guard)
            .where(upload_object_guard.c.uri_hash == uri_hash)
            .with_for_update()
        )
        .mappings()
        .one_or_none()
    )


def start_writing(session: Session, uri_hash: str, token: str) -> None:
    """ready → writing：调用方必须先校验行状态并持有行锁，再提交事务。"""
    session.execute(
        update(upload_object_guard)
        .where(upload_object_guard.c.uri_hash == uri_hash)
        .values(state="writing", token=token)
    )


def finish_writing(session: Session, uri_hash: str, token: str) -> int:
    """writing → ready：只有持有同一 token 的写入者能释放屏障，返回受影响行数。"""
    return session.execute(
        update(upload_object_guard)
        .where(
            upload_object_guard.c.uri_hash == uri_hash,
            upload_object_guard.c.state == "writing",
            upload_object_guard.c.token == token,
        )
        .values(state="ready", token=None)
    ).rowcount
