"""ORM 模型，按业务域拆分；业务代码统一 ``from app.db.models import ...``。

主干关系：

    kb_document ──< kb_document_version ──< kb_chunk ──1:1── kb_embedding
                        ▲
                   kb_index（快照）

一次索引构建产生一个 ``kb_index``，``kb_collection.active_index_id`` 指向当前对外服务的快照。
"""

from app.db.models.account import AppUser, OrgTag, UserOrgTag
from app.db.models.audit import Conversation, QaCitation, QaFeedback, QaRequest
from app.db.models.document import KbCollection, KbDocument, KbDocumentVersion, KbMember
from app.db.models.index import KbChunk, KbEmbedding, KbIndex
from app.db.models.job import IngestJob

__all__ = [
    "AppUser",
    "Conversation",
    "IngestJob",
    "KbChunk",
    "KbCollection",
    "KbDocument",
    "KbDocumentVersion",
    "KbEmbedding",
    "KbIndex",
    "KbMember",
    "OrgTag",
    "QaCitation",
    "QaFeedback",
    "QaRequest",
    "UserOrgTag",
]
