"""上传输入：读取 multipart 文件并做大小与格式检查。"""

from __future__ import annotations

from typing import NamedTuple

from fastapi import UploadFile

from app.core.config import Settings
from app.parsers.base import check_size, detect_format
from app.schemas.contracts import DocFormat


class UploadedFile(NamedTuple):
    """通过大小与格式检查的上传内容。"""

    filename: str
    content_type: str | None
    payload: bytes
    fmt: DocFormat


async def read_upload(file: UploadFile, settings: Settings) -> UploadedFile:
    """读入文件内容；空文件或超限报 413，扩展名、MIME 与签名不符报 422。"""
    filename = file.filename or ""
    payload = await file.read(settings.max_upload_bytes + 1)
    check_size(len(payload), settings)
    return UploadedFile(
        filename, file.content_type, payload, detect_format(filename, file.content_type, payload)
    )
