"""对象坐标：key 的构造，以及 s3 URI 的生成与严格解析。

key 的固定形态是 ``YYYY/MM/DD/<user_id>/<stem>/<filename>``。kb_document_version.storage_uri
是 varchar(1000)，URI 超长直接拒绝。
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import PurePosixPath
from urllib.parse import quote, unquote_to_bytes, urlsplit

_MAX_KEY_BYTES = 1024
_MAX_URI_CHARS = 1000
_BUCKET = re.compile(r"^(?!\d+\.\d+\.\d+\.\d+$)[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
_PERCENT_ESCAPE = re.compile(r"%(?![0-9A-Fa-f]{2})")


def validate_bucket(bucket: str) -> None:
    if not _BUCKET.fullmatch(bucket) or ".." in bucket or ".-" in bucket or "-." in bucket:
        raise ValueError("非法 MinIO bucket 名称")


def _validate_filename(filename: str) -> str:
    """校验原始文件名并返回其 stem（仅移除最后一个扩展名）。"""
    if not isinstance(filename, str) or not filename or filename in {".", ".."}:
        raise ValueError("非法文件名")
    if "/" in filename or "\\" in filename or any(ord(c) < 32 or ord(c) == 127 for c in filename):
        raise ValueError("非法文件名")
    try:
        filename.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("文件名不是有效的 UTF-8") from None
    stem = PurePosixPath(filename).stem
    if not stem or stem in {".", ".."}:
        raise ValueError("非法文件名")
    return stem


def build_object_key(user_id: int, filename: str, *, local_date: date | None = None) -> str:
    """以本地日期和原始文件名构造 key；非法输入直接拒绝，不做重命名。"""
    if isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0:
        raise ValueError("用户 ID 必须是正整数")
    if local_date is None:
        local_date = date.today()
    if not isinstance(local_date, date):
        raise ValueError("日期无效")
    stem = _validate_filename(filename)
    key = (
        f"{local_date.year:04d}/{local_date.month:02d}/{local_date.day:02d}"
        f"/{user_id}/{stem}/{filename}"
    )
    if len(key.encode("utf-8")) > _MAX_KEY_BYTES:
        raise ValueError("对象 key 超过 MinIO 长度限制")
    return key


def _validate_key(key: str) -> None:
    if not isinstance(key, str):
        raise ValueError("非法对象 key")
    parts = key.split("/")
    if len(parts) != 6:
        raise ValueError("非法对象 key")
    year, month, day, user, _, filename = parts
    if not (
        re.fullmatch(r"[0-9]{4}", year)
        and re.fullmatch(r"[0-9]{2}", month)
        and re.fullmatch(r"[0-9]{2}", day)
        and re.fullmatch(r"[1-9][0-9]*", user)
    ):
        raise ValueError("非法对象 key")
    try:
        parsed_date = date(int(year), int(month), int(day))
        expected = build_object_key(int(user), filename, local_date=parsed_date)
    except (OverflowError, ValueError):
        raise ValueError("非法对象 key") from None
    if key != expected:
        raise ValueError("非法对象 key")


def object_uri(bucket: str, key: str) -> str:
    """生成无凭据、可无损解码的 s3 URI。"""
    validate_bucket(bucket)
    _validate_key(key)
    uri = f"s3://{bucket}/{quote(key, safe='/')}"
    if len(uri) > _MAX_URI_CHARS:
        raise ValueError("对象 URI 超过数据库字段长度限制")
    return uri


def parse_object_uri(uri: str, *, bucket: str) -> str:
    """严格校验 URI 与桶，并返回未解码损失的原始对象 key。"""
    validate_bucket(bucket)
    if not isinstance(uri, str) or len(uri) > _MAX_URI_CHARS or not _has_uri_shape(uri, bucket):
        raise ValueError("非法对象 URI")
    try:
        key = unquote_to_bytes(urlsplit(uri).path[1:]).decode("utf-8", "strict")
        # 只接受本模块生成的规范形式，拒绝隐藏的分隔符及畸形编码。
        if object_uri(bucket, key) != uri:
            raise ValueError("非法对象 URI")
    except (UnicodeDecodeError, UnicodeEncodeError, ValueError):
        raise ValueError("非法对象 URI") from None
    return key


def _has_uri_shape(uri: str, bucket: str) -> bool:
    """scheme、桶与路径形态的粗筛；严格的规范形式由往返校验保证。"""
    parsed = urlsplit(uri)
    return (
        parsed.scheme == "s3"
        and parsed.netloc == bucket
        and parsed.path.startswith("/")
        and not parsed.query
        and not parsed.fragment
        and not _PERCENT_ESCAPE.search(parsed.path)
    )
