"""Reply templates in en / hi / hi-Latn / pa. Code fills every fact ({dock}, {start}...); the LLM never types one."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

LANGS = ("en", "hi", "hi-Latn", "pa")
_DIR = Path(__file__).parent / "i18n"


@lru_cache(maxsize=None)
def table(lang: str) -> dict:
    lang = lang if lang in LANGS else "en"
    return json.loads((_DIR / f"{lang}.json").read_text(encoding="utf-8"))


def render(key: str, lang: str, **facts) -> str:
    tpl = table(lang).get(key) or table("en")[key]
    return tpl.format(**facts)


def hhmm(ts: str | None) -> str:
    return ts[11:16] if ts else ""
