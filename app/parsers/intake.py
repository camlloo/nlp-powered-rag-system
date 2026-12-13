"""上传解析入口：一个文件从一堆字节到结构化文档的第一站。

parse_upload 按格式把活分给对应解析器（txt / markdown / docx / pdf）；
load_upload 从对象存储把文件内容读回来。两件事不在这里做：
删除对象只能走 indexing/purge 的写入屏障协议；解析超时（120 秒）
由 worker 层负责，这里只管同步解析。
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import PurePosixPath

from app.core.config import Settings, get_settings
from app.parsers.base import check_size, detect_format
from app.parsers.docx import parse_docx
from app.parsers.markdown import parse_markdown
from app.parsers.pdf import parse_pdf
from app.parsers.txt import parse_txt
from app.schemas.contracts import DocFormat, ParsedDocument
from app.storage import MinioStorage

_Parser = Callable[[bytes, str, Settings], ParsedDocument]

# 格式 -> 解析器，一一对应
_PARSERS: dict[DocFormat, _Parser] = {
    "txt": parse_txt,
    "markdown": parse_markdown,
    "docx": parse_docx,
    "pdf": parse_pdf,
}


def parse_upload(
    filename: str,
    content_type: str | None,
    payload: bytes,
    settings: Settings | None = None,
) -> ParsedDocument:
    """校验大小和格式，然后按格式分发；文件名去掉扩展名当默认标题。"""
    settings = settings or get_settings()
    check_size(len(payload), settings)
    fmt = detect_format(filename, content_type, payload)
    title = PurePosixPath(filename).stem or "未命名文档"
    return _PARSERS[fmt](payload, title, settings)


def load_upload(storage_uri: str, settings: Settings) -> bytes:
    """从对象存储读回文件内容；旧本地路径不会被当作存储回退。"""
    return MinioStorage(settings).get(storage_uri)
