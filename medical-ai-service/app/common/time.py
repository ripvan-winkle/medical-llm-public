from datetime import datetime, timezone


def utc_now_naive() -> datetime:
    """DB 列语义为 naive-UTC，保持既有存储格式。"""
    return datetime.now(timezone.utc).replace(tzinfo=None)
