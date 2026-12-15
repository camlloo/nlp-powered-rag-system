"""两个文档上传入口共用的文件读取、校验和登记。"""

from __future__ import annotations

from typing import NamedTuple

from fastapi import UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.auth import Principal
from app.core.config import Settings
from app.db.models import KbCollection
from app.indexing.upload import create_document_record
from app.parsers.base import check_size, detect_format
from app.schemas.api import DocumentUploaded
from app.schemas.contracts import DocFormat


class UploadedFile(NamedTuple):
    """通过大小与格式检查的上传内容。"""

    filename: str
    content_type: str | None
    payload: bytes
    fmt: DocFormat


async def read_upload(file: UploadFile, settings: Settings) -> UploadedFile:
    """只多读一个字节就能判定是否超限，避免把过大的文件整个载入内存。"""
    filename = file.filename or ""
    payload = await file.read(settings.max_upload_bytes + 1)
    check_size(len(payload), settings)
    return UploadedFile(
        filename, file.content_type, payload, detect_format(filename, file.content_type, payload)
    )


async def submit_upload(
    session: Session,
    principal: Principal,
    settings: Settings,
    uploaded: UploadedFile,
    *,
    kb: KbCollection,
    org_tag_id: int | None,
    visibility: str,
    idempotency_key: str | None,
    route: str,
) -> DocumentUploaded | JSONResponse:
    """路由确定归属和幂等范围，文件登记和对象写入在线程池中完成。"""
    return await run_in_threadpool(
        create_document_record,
        session=session,
        principal=principal,
        settings=settings,
        kb=kb,
        org_tag_id=org_tag_id,
        filename=uploaded.filename,
        content_type=uploaded.content_type,
        payload=uploaded.payload,
        fmt=uploaded.fmt,
        visibility=visibility,
        idempotency_key=idempotency_key,
        route=route,
    )
