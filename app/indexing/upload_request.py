"""上传请求校验：把一次上传请求的输入整理成全流程只读的 UploadPlan。

校验只读、不写库；幂等台账在这一步打开，未带 Idempotency-Key 时是空台账。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import PurePosixPath
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.config import Settings
from app.core.errors import ValidationFailed
from app.db.models import KbCollection
from app.db.upload_guard import object_uri_hash
from app.indexing.upload_idempotency import IdempotencyKey, IdempotencyLedger, open_ledger
from app.storage import build_object_key, object_uri


@dataclass(frozen=True)
class UploadCommand:
    """一次上传请求的输入：权限主体、目标库、文件内容与幂等语义。"""

    principal: Principal
    settings: Settings
    kb: KbCollection
    org_tag_id: int | None
    filename: str
    content_type: str | None
    payload: bytes
    fmt: str
    visibility: str
    idempotency_key: str | None
    route: str


@dataclass(frozen=True)
class UploadPlan:
    """由请求推导出的对象坐标、摘要与幂等台账；校验通过后全流程只读。"""

    key: str
    uri: str
    uri_hash: str
    title: str
    file_digest: bytes
    token: str
    ledger: IdempotencyLedger


def prepare_upload(session: Session, command: UploadCommand) -> UploadPlan:
    """校验请求并推导对象坐标与幂等身份；只读，不写库。"""
    _validate_request(command)
    try:
        key = build_object_key(command.principal.user_id, command.filename)
        uri = object_uri(command.settings.minio_bucket, key)
    except ValueError as exc:
        raise ValidationFailed(str(exc)) from None
    title = PurePosixPath(command.filename).stem
    if len(title) > 300:
        raise ValidationFailed("文件名不含扩展名部分超过 300 个字符")

    file_digest = hashlib.sha256(command.payload).digest()
    token = uuid4().hex
    # 幂等身份只看"谁、哪个路由、哪个键"；请求摘要还要覆盖目标、权限与文件内容
    request_digest = _hash_json([
        command.principal.tenant_id,
        command.principal.user_id,
        command.kb.id,
        command.org_tag_id,
        command.visibility,
        command.filename,
        command.content_type,
        command.fmt,
        file_digest.hex(),
    ])
    ledger = open_ledger(session, _idempotency_key(command, request_digest, token))
    return UploadPlan(
        key=key,
        uri=uri,
        uri_hash=object_uri_hash(uri),
        title=title,
        file_digest=file_digest,
        token=token,
        ledger=ledger,
    )


def _validate_request(command: UploadCommand) -> None:
    if command.visibility not in ("private", "public"):
        raise ValidationFailed("visibility 仅支持 private / public")
    key = command.idempotency_key
    if key is not None and (not key or len(key) > 512):
        raise ValidationFailed("Idempotency-Key 长度须为 1 至 512 个字符")
    if len(command.route) > 200:
        raise ValidationFailed("上传路由无效")


def _idempotency_key(
    command: UploadCommand, request_digest: str, token: str
) -> IdempotencyKey | None:
    """未带 Idempotency-Key 时返回 None。"""
    request_key = command.idempotency_key
    if request_key is None:
        return None
    return IdempotencyKey(
        identity_hash=_hash_json([command.principal.user_id, command.route, request_key]),
        user_id=command.principal.user_id,
        route=command.route,
        request_key=request_key,
        request_digest=request_digest,
        token=token,
    )


def _hash_json(value: list) -> str:
    """避免拼接分隔符歧义，并保持 Unicode 原文不变。"""
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
