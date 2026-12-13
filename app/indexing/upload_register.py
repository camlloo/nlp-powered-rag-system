"""版本登记：对象已写入后，登记文档 / 版本 / 任务并释放屏障。

与准备事务按相同顺序持锁（幂等行 → 屏障 → 知识库），避免重试请求与完成
事务反向死锁。登记与屏障释放在同一事务提交。
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.errors import AppError, Conflict
from app.db.kb_state import bump_data_revision
from app.db.models import IngestJob, KbDocument, KbDocumentVersion
from app.db.upload_guard import finish_writing, lock_guard
from app.indexing.jobs import enqueue_job
from app.indexing.upload_request import UploadCommand, UploadPlan
from app.indexing.upload_targets import lock_live_kb
from app.schemas.api import DocumentUploaded


def register_document(
    session: Session, command: UploadCommand, plan: UploadPlan
) -> DocumentUploaded:
    """对象已就位：登记文档 / 版本 / 任务，释放屏障，完成幂等记录。"""
    plan.ledger.require_pending()
    _require_owned_guard(session, plan)
    _require_live_kb(session, command, plan)

    document, version, job = _insert_rows(session, command, plan)
    bump_data_revision(session, command.kb.id)
    if finish_writing(session, plan.uri_hash, plan.token) != 1:
        raise Conflict("对象写入屏障已改变，无法登记")
    body = DocumentUploaded(
        job_id=job.id,
        document_id=document.id,
        version_no=version.version_no,
        kb_id=command.kb.id,
    )
    plan.ledger.complete(
        job_id=job.id,
        document_id=document.id,
        version_no=version.version_no,
        kb_id=command.kb.id,
    )
    session.commit()
    return body


def _require_owned_guard(session: Session, plan: UploadPlan) -> None:
    """屏障必须仍处于本次上传的 writing 状态。"""
    guard = lock_guard(session, plan.uri_hash)
    if (
        guard is None
        or guard["uri"] != plan.uri
        or guard["state"] != "writing"
        or guard["token"] != plan.token
    ):
        raise Conflict("对象写入屏障已改变，无法登记")


def _require_live_kb(session: Session, command: UploadCommand, plan: UploadPlan) -> None:
    """PUT 成功与目标知识库删除并发时不能登记。

    此分支状态完全已知：对象已在桶中但无文档引用，属可重复触发的同键先删后传
    语义；释放屏障供运维 / 后续同名上传清理。
    """
    try:
        lock_live_kb(session, command.kb.id)
    except Conflict:
        finish_writing(session, plan.uri_hash, plan.token)
        plan.ledger.discard()
        session.commit()
        raise AppError(
            "知识库已在上传期间删除：对象已写入但未登记，同键后续上传将先删除它",
            status_code=409,
            retryable=False,
        ) from None


def _insert_rows(
    session: Session, command: UploadCommand, plan: UploadPlan
) -> tuple[KbDocument, KbDocumentVersion, IngestJob]:
    document = KbDocument(
        kb_id=command.kb.id,
        title=plan.title,
        uploader_user_id=command.principal.user_id,
        visibility=command.visibility,
        org_tag_id=command.org_tag_id,
    )
    session.add(document)
    session.flush()
    version = KbDocumentVersion(
        kb_id=command.kb.id,
        document_id=document.id,
        version_no=1,
        title=plan.title,
        file_sha256=plan.file_digest,
        storage_uri=plan.uri,
        parse_status="pending",
    )
    session.add(version)
    session.flush()
    job = enqueue_job(
        session,
        command.kb.id,
        "ingest_file",
        {
            "filename": command.filename,
            "content_type": command.content_type,
            "format": command.fmt,
            "uploader_user_id": command.principal.user_id,
        },
        doc_version_id=version.id,
    )
    return document, version, job
