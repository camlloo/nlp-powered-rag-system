"""索引快照构建：parse → manifest → chunk → embed → validate → publish。

索引以「快照」为单位整体重建，任一步失败都不影响现有索引：

    parse（新文件）→ 固定清单 → chunk（逐文件 NLP 流水线）→ embed（批量向量，
    缓存复用未变化文件）→ validate → publish（短事务）

一致性红线：
- 解析状态变化与 data_revision 同事务更新；解析后固定文件清单并记录修订号，
  发布前锁定知识库行复核，修订号变化或快照被替代则放弃发布；
- needs_review 不进入清单；远程模型调用不持有数据库锁；提交阶段校验租约所有者。

清单的固定与快照行创建见 snapshot_manifest.py，校验与发布见 snapshot_publish.py。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import NoReturn

from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.core.errors import AppError
from app.db.models import KbCollection, KbDocumentVersion
from app.gateways.client import TokenUsage
from app.gateways.embedding import EmbeddingGateway
from app.gateways.mock import MockEmbeddingGateway
from app.indexing.chunk_store import DraftRow, insert_chunks
from app.indexing.file_input import (
    PARSE_FAILED,
    PARSE_NEEDS_REVIEW,
    PARSE_SUCCEEDED,
    VersionFile,
    load_verified,
    mark_parse_status,
)
from app.indexing.jobs import LeaseKeeper
from app.indexing.snapshot_manifest import (
    FileUnit,
    RevisionChanged,
    create_index_row,
    freeze_manifest,
)
from app.indexing.snapshot_publish import (
    publish_snapshot,
    store_manifest,
    validate_snapshot,
)
from app.nlp.pipeline import run_pipeline
from app.parsers.intake import parse_upload

logger = logging.getLogger(__name__)

STAGE_PARSE = "parse"
STAGE_CHUNK = "chunk"
STAGE_EMBED = "embed"
STAGE_VALIDATE = "validate"
STAGE_PUBLISH = "publish"

__all__ = [
    "BuildReport",
    "IndexBuilder",
    "RevisionChanged",
    "STAGE_CHUNK",
    "STAGE_EMBED",
    "STAGE_PARSE",
    "STAGE_PUBLISH",
    "STAGE_VALIDATE",
]


@dataclass
class BuildReport:
    index_id: int
    files: int
    chunks: int
    usage: TokenUsage = field(default_factory=TokenUsage)
    cache_hits: int = 0


class IndexBuilder:
    def __init__(
        self,
        session_factory: sessionmaker,
        embedding: EmbeddingGateway | MockEmbeddingGateway,
        settings: Settings,
        *,
        worker_id: str = "builder",
    ) -> None:
        self._sessions = session_factory
        self._embedding = embedding
        self._settings = settings
        self._worker_id = worker_id

    async def build(
        self,
        *,
        kb_id: int,
        new_doc_version_id: int | None = None,
        lease: LeaseKeeper | None = None,
    ) -> BuildReport:
        """构建并发布一个完整快照；任一步失败都不影响现有索引。"""
        lease = lease or LeaseKeeper.detached()
        tenant_id = self._kb_tenant(kb_id)

        # parse：仅新上传文件；失败则任务失败，旧索引持续服务
        self._enter_stage(lease, STAGE_PARSE)
        if new_doc_version_id is not None:
            self._parse_and_mark(kb_id, new_doc_version_id)

        # manifest：固定本次快照的文件清单与修订号（此后不再接受新变化）
        manifest = freeze_manifest(self._sessions, kb_id, self._settings)
        index_id = create_index_row(self._sessions, self._settings, kb_id, manifest, tenant_id)

        # chunk：逐文件跑传统 NLP 流水线（确定性，可重复，不调用模型）
        self._enter_stage(lease, STAGE_CHUNK)
        draft_rows, per_file_counts = self._chunk_units(manifest.units, lease)

        # embed：批量向量；未变化文件经输入哈希命中缓存复用
        self._enter_stage(lease, STAGE_EMBED)
        usage, cache_hits = await self._embed_units(index_id, tenant_id, draft_rows, lease)

        # validate：块数、向量数、向量维度
        self._enter_stage(lease, STAGE_VALIDATE)
        validate_snapshot(self._sessions, index_id, len(draft_rows), self._settings.embedding_dim)
        store_manifest(self._sessions, index_id, per_file_counts, usage, cache_hits)

        # publish：短事务，锁定知识库行核对修订号
        self._enter_stage(lease, STAGE_PUBLISH)
        lease.renew()
        publish_snapshot(self._sessions, kb_id, index_id, manifest.revision, manifest.acl_revision)

        logger.info(
            "snapshot published: kb=%s index=%s files=%s chunks=%s cache_hits=%s",
            kb_id, index_id, len(manifest.units), len(draft_rows), cache_hits,
        )
        return BuildReport(
            index_id=index_id,
            files=len(manifest.units),
            chunks=len(draft_rows),
            usage=usage,
            cache_hits=cache_hits,
        )

    # ------------------------------------------------------------ 构建阶段

    def _parse_and_mark(self, kb_id: int, doc_version_id: int) -> None:
        """解析新文件并落 parse_status；needs_review 不进入清单，失败则任务失败。"""
        target = self._version_file(kb_id, doc_version_id)
        try:
            filename = target.filename(self._settings)
            payload = self._load_verified(target)
            parsed = parse_upload(filename, None, payload, self._settings)
        except AppError as exc:
            self._fail_parse(doc_version_id, exc.message, exc)
        except Exception as exc:  # noqa: BLE001  解析器未捕获异常统一转为失败状态
            self._fail_parse(doc_version_id, exc.__class__.__name__, exc)
        quality = parsed.quality
        status = PARSE_NEEDS_REVIEW if quality and quality.needs_review else PARSE_SUCCEEDED
        mark_parse_status(self._sessions, doc_version_id, status)

    def _chunk_units(
        self, units: list[FileUnit], lease: LeaseKeeper
    ) -> tuple[list[DraftRow], dict[int, int]]:
        """逐文件解析并切块；块级权限随文档冗余，检索期零 JOIN 过滤。"""
        draft_rows: list[DraftRow] = []
        per_file_counts: dict[int, int] = {}
        for unit in units:
            payload = self._load_verified(unit.file)
            parsed = parse_upload(unit.filename, None, payload, self._settings)
            result = run_pipeline(parsed, self._settings)
            draft_rows.extend(_draft_rows(unit, result.chunks))
            per_file_counts[unit.file.doc_version_id] = len(result.chunks)
            lease.renew()
        return draft_rows, per_file_counts

    async def _embed_units(
        self, index_id: int, tenant_id: int, draft_rows: list[DraftRow], lease: LeaseKeeper
    ) -> tuple[TokenUsage, int]:
        """批量嵌入并入库；embedding_input 未变化的块直接复用缓存向量。"""
        if not draft_rows:
            return TokenUsage(), 0
        result = await self._embedding.embed_texts(
            [row.draft.embedding_input for row in draft_rows],
            tenant_id=tenant_id,
            budget_scope_id=f"index-{index_id}",
        )
        insert_chunks(self._sessions, index_id, draft_rows, result.vectors, lease)
        return result.usage, result.cache_hits

    def _enter_stage(self, lease: LeaseKeeper, stage: str) -> None:
        lease.set_stage(stage)

    # ------------------------------------------------------------ 文件读取

    def _kb_tenant(self, kb_id: int) -> int:
        with self._sessions() as session:
            kb = session.get(KbCollection, kb_id)
            if kb is None:
                raise AppError("知识库不存在", code="not_found", status_code=404)
            return kb.tenant_id

    def _version_file(self, kb_id: int, doc_version_id: int) -> VersionFile:
        with self._sessions() as session:
            row = session.get(KbDocumentVersion, doc_version_id)
            if row is None or row.kb_id != kb_id:
                raise AppError("文件版本不存在", code="not_found", status_code=404)
            return VersionFile(
                kb_id, row.document_id, doc_version_id, row.title, row.storage_uri,
                bytes(row.file_sha256),
            )

    def _load_verified(self, target: VersionFile) -> bytes:
        """读取并校验对象内容；保留为实例方法，便于测试替换读取实现。"""
        return load_verified(self._sessions, self._settings, target)

    def _fail_parse(self, doc_version_id: int, detail: str, cause: Exception) -> NoReturn:
        """记录解析失败，并转为可解释的错误。"""
        mark_parse_status(self._sessions, doc_version_id, PARSE_FAILED)
        raise AppError(f"文件解析失败：{detail}", code="parse_failed", status_code=422) from cause


def _draft_rows(unit: FileUnit, chunks: list) -> list[DraftRow]:
    """一个文件的块草稿，带上该文档的权限冗余列。"""
    return [
        DraftRow(
            unit.file.doc_version_id,
            unit.file.document_id,
            draft,
            uploader_user_id=unit.uploader_user_id,
            visibility=unit.visibility,
            org_tag_id=unit.org_tag_id,
        )
        for draft in chunks
    ]
