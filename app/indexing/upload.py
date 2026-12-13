"""文档上传落库协议：幂等登记 → 对象写入屏障 → 版本与任务登记。

一次上传要同时满足三件事，本模块按固定顺序完成：

1. **幂等**：同 Idempotency-Key 且内容相同的已完成请求直接回放结果；
   同键不同内容、或首次请求仍处于不确定状态时明确拒绝，不自动重放。
2. **对象屏障**：固定对象 key（日期 + 用户 + 文件名）的写删共享
   ``ready → writing → ready`` 状态机（见 app/db/upload_guard.py）。
   进入 writing 的事务必须先提交，保证任何远端写都发生在"屏障已持久化"之后。
3. **数据修订号**：同库同 URI 的旧文档被替换时软删除并递增
   ``kb.data_revision``，让检索快照在下一轮构建中刷新。

事务边界（务必保持顺序）：校验只读；幂等登记 + 写入屏障同一事务提交，提交
成功后才允许碰对象存储；对象写入不持有数据库锁；版本登记 + 屏障释放同一事务
提交。远端对象请求失败或结果不确定一律 fail-closed：保留屏障等待人工核查，
不做补偿、不自动重试。writing 不是租约，超时请求可能仍在服务端运行，因此只有
持有同一 token 的登记事务能释放屏障。
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.config import Settings
from app.core.errors import AppError
from app.db.models import KbCollection
from app.indexing.upload_barrier import commit_write_barrier
from app.indexing.upload_register import register_document
from app.indexing.upload_request import UploadCommand, UploadPlan, prepare_upload
from app.schemas.api import DocumentUploaded
from app.storage import MinioStorage

BARRIER_UNCERTAIN = "无法确认上传屏障提交，未发起对象写入，请核查后重试"
REGISTER_UNCERTAIN = "对象已上传，但数据库登记结果不确定；请勿重试，需人工核查"

__all__ = ["UploadCommand", "create_document_record", "require_lockable_database"]


def require_lockable_database(session: Session) -> None:
    """上传依赖 PostgreSQL 行锁与 read committed 语义，否则拒绝服务。"""
    if session.get_bind().dialect.name != "postgresql":
        raise AppError("上传需要 PostgreSQL 行锁", status_code=503, retryable=False)
    isolation = session.scalar(text("SHOW transaction_isolation"))
    if isolation != "read committed":
        raise AppError("上传需要 read committed 事务隔离级别", status_code=503, retryable=False)


def run_upload(session: Session, command: UploadCommand) -> DocumentUploaded | JSONResponse:
    plan = prepare_upload(session, command)
    with _uncertain_on_failure(session, BARRIER_UNCERTAIN):
        replay = plan.ledger.claim()
        if replay is not None:
            # 同键同内容的已完成请求：只回放结果，绝不再次执行
            return JSONResponse(
                status_code=202,
                content=replay.model_dump(),
                headers={"Idempotent-Replay": "true"},
            )
        storage = commit_write_barrier(session, command, plan)

    write_object(storage, plan, command.payload, command.content_type)

    with _uncertain_on_failure(session, REGISTER_UNCERTAIN):
        return register_document(session, command, plan)


def write_object(
    storage: MinioStorage, plan: UploadPlan, payload: bytes, content_type: str | None
) -> None:
    """先删后写；DELETE 对不存在的 key 也有效，不依赖可能过时的存在性检查。"""
    try:
        storage.delete(plan.uri)
        returned_uri = storage.put(
            plan.key, payload, content_type=content_type or "application/octet-stream"
        )
        if returned_uri != plan.uri:
            raise ValueError("对象 URI 不一致")
    except Exception:
        # 请求可能仍在服务端运行：不补偿、不自动释放，也不尝试再次 DELETE。
        raise AppError(
            "对象存储操作失败或结果不确定；同名对象已阻断，需人工核查",
            status_code=503,
            retryable=False,
        ) from None


@contextmanager
def _uncertain_on_failure(session: Session, message: str) -> Iterator[None]:
    """业务错误回滚后原样抛出；其他错误说明提交结果不确定，转 503 且不可重试。"""
    try:
        yield
    except AppError:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise AppError(message, status_code=503, retryable=False) from None


def create_document_record(
    *,
    session: Session,
    principal: Principal,
    settings: Settings,
    kb: KbCollection,
    org_tag_id: int | None,
    filename: str,
    content_type: str | None,
    payload: bytes,
    fmt: str,
    visibility: str,
    idempotency_key: str | None,
    route: str,
) -> DocumentUploaded | JSONResponse:
    """上传入口：校验 → 幂等 → 屏障提交 → 写对象 → 登记版本。"""
    command = UploadCommand(
        principal=principal,
        settings=settings,
        kb=kb,
        org_tag_id=org_tag_id,
        filename=filename,
        content_type=content_type,
        payload=payload,
        fmt=fmt,
        visibility=visibility,
        idempotency_key=idempotency_key,
        route=route,
    )
    require_lockable_database(session)
    return run_upload(session, command)
