"""MinIO 原始文件存储。

同名 PUT 是覆盖而不是原子条件创建：不能在请求失败后盲目删除 key，
否则可能删除另一个并发请求已经提交的对象；也不能用本模块恢复旧内容。

对象坐标（key / URI）的构造与校验在 keys.py，PUT / GET / DELETE 在 minio.py。
"""

from app.storage.errors import StorageConfigurationError, StorageError, StorageNotFound
from app.storage.keys import build_object_key, object_uri, parse_object_uri
from app.storage.minio import MinioStorage

__all__ = [
    "MinioStorage",
    "StorageConfigurationError",
    "StorageError",
    "StorageNotFound",
    "build_object_key",
    "object_uri",
    "parse_object_uri",
]
