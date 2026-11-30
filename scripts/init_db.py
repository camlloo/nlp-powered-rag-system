"""首次部署初始化：创建 pgvector 扩展、业务表与 MinIO 存储桶。

用法（项目根目录）：
    uv run python scripts/init_db.py

幂等可重复执行；数据库账号需要具备创建扩展与建表的权限。
已有数据库的字段/索引/约束升级不在本脚本范围，由部署方按 ORM 定义核对。
"""

# ruff: noqa: E402  —— 引导脚本：需先补 sys.path 再导入 app 包

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from minio import Minio
from sqlalchemy import text

import app.db.models  # noqa: F401  注册 ORM 元数据
import app.db.upload_guard  # noqa: F401
from app.core.config import get_settings
from app.db.base import Base
from app.db.session import engine


def main() -> None:
    with engine.begin() as connection:
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        Base.metadata.create_all(connection)
        print("数据库表结构就绪。")

    settings = get_settings()
    storage = Minio(
        settings.minio_endpoint,
        access_key=settings.minio_access_key,
        secret_key=settings.minio_secret_key,
        secure=settings.minio_secure,
    )
    if not storage.bucket_exists(settings.minio_bucket):
        storage.make_bucket(settings.minio_bucket)
        print(f"存储桶已创建：{settings.minio_bucket}")
    else:
        print(f"存储桶已存在：{settings.minio_bucket}")
    print("初始化完成。")


if __name__ == "__main__":
    main()
    engine.dispose()
