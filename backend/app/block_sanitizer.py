"""Очистка блоков шаблона от исполняемого кода.

Редактор v2 вставляет значения блоков в разметку напрямую, поэтому скрипт из шаблона
выполнился бы у каждого, кто его откроет. Те же правила повторяет
frontend/public/editor/block-guard.js для путей мимо сервера.

1. Строки с разметкой проходят через nh3: остаётся только оформление текста.
2. Любая строка не может выйти из атрибута в обработчик события.
3. Адреса, запускающие скрипт, убираются.
4. id попадает в код обработчиков редактора, поэтому в нём только буквы, цифры, _ . -
"""

import re
from typing import Any

import nh3

ALLOWED_TAGS = {"a", "b", "br", "em", "i", "li", "ol", "p", "s", "span", "strong", "u", "ul"}
ALLOWED_ATTRIBUTES = {"a": {"href"}, "p": {"data-bullet"}}
URL_SCHEMES = {"http", "https", "mailto", "tel"}
MAX_DEPTH = 40

_MARKUP = re.compile(r"<[a-zA-Z!/?]")
_QUOTE = re.compile(r"[\"'`]")
_HANDLER = re.compile(r"(\bon[a-z]{3,}\s*)=", re.IGNORECASE)
_IGNORED_IN_SCHEME = re.compile(r"[\x00-\x20]")
_SCRIPT_SCHEMES = ("javascript:", "vbscript:")
_UNSAFE_ID = re.compile(r"[^\w.-]")


def _clean_text(value: str) -> str:
    if _IGNORED_IN_SCHEME.sub("", value[:100]).lower().startswith(_SCRIPT_SCHEMES):
        return ""
    if _MARKUP.search(value):
        value = nh3.clean(
            value,
            tags=ALLOWED_TAGS,
            attributes=ALLOWED_ATTRIBUTES,
            url_schemes=URL_SCHEMES,
            link_rel=None,
        )
    if _QUOTE.search(value):
        # Знак «=» заменяется похожим: текст читается так же, обработчиком не становится.
        value = _HANDLER.sub("\\1\uff1d", value)
    return value


def _clean(value: Any, key: str, depth: int) -> Any:
    if depth > MAX_DEPTH:
        raise ValueError("слишком глубокая структура блоков")
    if isinstance(value, dict):
        return {k: _clean(v, k, depth + 1) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_clean(item, key, depth + 1) for item in value]
    if isinstance(value, str):
        return _UNSAFE_ID.sub("", value) if key == "id" else _clean_text(value)
    return value


def clean_blocks(blocks: list) -> list:
    """Новая очищенная копия; исходные блоки не меняются."""
    return _clean(blocks, "", 0)
