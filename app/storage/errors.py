"""对象存储错误：消息不包含 SDK 返回内容或凭据。"""


class StorageError(OSError):
    """对象存储请求失败。"""


class StorageConfigurationError(StorageError):
    """对象存储配置无效或缺少凭据。"""


class StorageNotFound(FileNotFoundError):
    """指定的对象不存在。"""
