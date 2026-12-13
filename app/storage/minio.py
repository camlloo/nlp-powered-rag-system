"""MinIO 客户端封装：对固定桶提供同步 PUT / GET / DELETE。

不自动创建桶，也不连接本地文件系统。写入与删除必须保证"本进程内不自动
重试、不跟随重定向"：一次超时请求可能仍在服务端执行，SDK 偷偷重试会带来
迟到的 DELETE。为此客户端固定在审计过的 SDK 版本，``safe_mutation_no_retry``
供上传与清理在动手前复核。
"""

from __future__ import annotations

import io
import os

import certifi
import minio
import urllib3
from minio import Minio
from minio.error import S3Error
from urllib3 import PoolManager
from urllib3.util import Timeout

from app.core.config import Settings
from app.storage.errors import (
    StorageConfigurationError,
    StorageError,
    StorageNotFound,
)
from app.storage.keys import object_uri, parse_object_uri, validate_bucket

_AUDITED_MINIO_VERSION = "7.2.20"
_AUDITED_URLLIB3_VERSION = "2.8.0"
_MIN_PART_SIZE = 5 * 1024 * 1024
_MAX_SINGLE_PUT_SIZE = 5 * 1024 * 1024 * 1024
_MISSING_CODES = {"NoSuchKey", "NoSuchObject", "NoSuchVersion"}


class _NoRetryPoolManager(PoolManager):
    """每个请求都强制禁用 urllib3 重试及 PoolManager 的跨主机重定向。"""

    def __init__(self) -> None:
        super().__init__(
            timeout=Timeout(connect=300, read=300),
            maxsize=10,
            cert_reqs="CERT_REQUIRED",
            ca_certs=os.environ.get("SSL_CERT_FILE") or certifi.where(),
            retries=False,
        )

    def urlopen(self, method, url, **kwargs):
        # PoolManager 默认 redirect=True；即便连接池禁重试，也必须显式禁止重定向。
        kwargs["retries"] = False
        kwargs["redirect"] = False
        return super().urlopen(method, url, **kwargs)


class _NoRetryMinio(Minio):
    """跳过 7.2.20 的通用 RetryHead 重试分支，包括服务端返回的同名错误码。"""

    def _execute(
        self, method, bucket_name=None, object_name=None, body=None, headers=None,
        query_params=None, preload_content=True, no_body_trace=False,
    ):
        region = self._get_region(bucket_name)
        return self._url_open(
            method,
            region,
            bucket_name=bucket_name,
            object_name=object_name,
            body=body,
            headers=headers,
            query_params=query_params,
            preload_content=preload_content,
            no_body_trace=no_body_trace,
        )


def _build_client(
    settings: Settings, client: Minio | None
) -> tuple[Minio, _NoRetryPoolManager | None]:
    """返回 (客户端, 自建连接池)；外部注入的客户端不附带连接池。"""
    try:
        validate_bucket(settings.minio_bucket)
    except ValueError:
        raise StorageConfigurationError("MinIO bucket 配置无效") from None
    if client is not None:
        # 外部注入的实现无法验证，不对其宣称任何无重试保证。
        return client, None
    if not settings.minio_access_key or not settings.minio_secret_key:
        raise StorageConfigurationError("MinIO 访问凭据未配置")
    try:
        pool = _NoRetryPoolManager()
        owned = _NoRetryMinio(
            settings.minio_endpoint,
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            secure=settings.minio_secure,
            http_client=pool,
        )
    except Exception:
        raise StorageConfigurationError("MinIO 客户端配置无效") from None
    return owned, pool


class MinioStorage:
    def __init__(self, settings: Settings, *, client: Minio | None = None) -> None:
        self.bucket = settings.minio_bucket
        self._client, self._owned_pool = _build_client(settings, client)
        self._owns_client = client is None

    @property
    def safe_mutation_no_retry(self) -> bool:
        """仅证明当前受控客户端的单次写删不会在本进程内自动重试或跟随重定向。"""
        return (
            self._owns_client
            and minio.__version__ == _AUDITED_MINIO_VERSION
            and urllib3.__version__ == _AUDITED_URLLIB3_VERSION
            and type(self._client) is _NoRetryMinio
            and type(self._owned_pool) is _NoRetryPoolManager
            and self._client._http is self._owned_pool
        )

    def _require_safe_owned_client(self) -> None:
        # 版本变化或自有客户端被替换后，清理等未检查标志的调用也必须 fail closed。
        if self._owns_client and not self.safe_mutation_no_retry:
            raise StorageConfigurationError("MinIO SDK 或传输未通过无重试校验")

    def put(
        self, key: str, payload: bytes, *, content_type: str = "application/octet-stream"
    ) -> str:
        """覆盖写入对象并返回 URI；异常时对象可能已写入，需调用方协调。"""
        uri = object_uri(self.bucket, key)
        if not isinstance(payload, bytes):
            raise ValueError("对象内容必须为 bytes")
        if len(payload) > _MAX_SINGLE_PUT_SIZE:
            raise ValueError("对象超过单次 PUT 大小限制")
        self._require_safe_owned_client()
        try:
            # 固定一个 part，避免 SDK 默认 5 MiB 分片、并行任务及完成/中止请求。
            self._client.put_object(
                self.bucket, key, io.BytesIO(payload), len(payload), content_type=content_type,
                part_size=max(_MIN_PART_SIZE, len(payload)),
            )
        except Exception:
            raise StorageError("MinIO 对象写入失败；结果可能不确定") from None
        return uri

    def get(self, uri: str) -> bytes:
        """读取完整对象；无论读取成功或失败均关闭并释放响应连接。"""
        key = parse_object_uri(uri, bucket=self.bucket)
        try:
            response = self._client.get_object(self.bucket, key)
            try:
                return response.read()
            finally:
                try:
                    response.close()
                finally:
                    response.release_conn()
        except S3Error as exc:
            if exc.code in _MISSING_CODES:
                raise StorageNotFound("MinIO 对象不存在") from None
            raise StorageError("MinIO 对象读取失败") from None
        except Exception:
            raise StorageError("MinIO 对象读取失败") from None

    def delete(self, uri: str) -> None:
        """幂等删除对象。S3 不报告目标此前是否存在，故不返回存在性布尔值。"""
        key = parse_object_uri(uri, bucket=self.bucket)
        self._require_safe_owned_client()
        try:
            self._client.remove_object(self.bucket, key)
        except S3Error as exc:
            if exc.code in _MISSING_CODES and getattr(exc.response, "status", None) == 404:
                return
            # 不能把 5xx 或无状态的错误码当作删除成功；远端结果仍不确定。
            raise StorageError("MinIO 对象删除失败；结果可能不确定") from None
        except Exception:
            raise StorageError("MinIO 对象删除失败；结果可能不确定") from None
