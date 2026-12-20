"""文本与 PostgreSQL 兼容性处理。"""


def sanitize_text(value: str) -> str:
    """PostgreSQL text 字段不能含 NUL；保留可读转义而不是丢弃原文。"""
    return value.replace("\x00", r"\u0000")
