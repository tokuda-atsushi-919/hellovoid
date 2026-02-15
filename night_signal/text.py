import re
from datetime import datetime, timezone
from typing import Iterable


_JP_REGEX = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")
_TERM_REGEX = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]{2,6}")


def is_japanese(text: str) -> bool:
    return bool(_JP_REGEX.search(text))


def extract_terms(text: str) -> Iterable[str]:
    cleaned = re.sub(r"https?://\\S+", "", text)
    cleaned = re.sub(r"[#@][\\w_]+", "", cleaned)
    return _TERM_REGEX.findall(cleaned)


def safe_parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        if value.endswith("Z"):
            value = value.replace("Z", "+00:00")
        return datetime.fromisoformat(value)
    except ValueError:
        return None
