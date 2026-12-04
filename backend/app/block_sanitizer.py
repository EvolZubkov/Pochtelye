"""Очистка блоков шаблона от исполняемого кода.

Редактор v2 вставляет значения блоков в разметку напрямую, поэтому скрипт из шаблона
выполнился бы у каждого, кто его откроет. Те же правила повторяет
frontend/public/editor/block-guard.js для путей мимо сервера.

Правила работают по каждой строке отдельно и не рассчитывают на то, как редактор склеит поля:

1. Разметка разрешена только в полях с оформленным текстом (RICH_KEYS) и проходит через nh3.
   Кавычки в самом тексте записываются сущностями.
2. В остальных строках нет ни тегов, ни кавычек, ни угловых скобок: они заменяются похожими
   знаками, поэтому значение не может выйти из атрибута или начать тег.
3. «onчто-то=» перестаёт быть обработчиком.
4. Адреса, запускающие скрипт, убираются, в том числе записанные HTML-сущностями.
5. id попадает в код обработчиков редактора, поэтому в нём только буквы, цифры, _ . -
"""

import html
import re
from typing import Any

import nh3

ALLOWED_TAGS = {"a", "b", "br", "em", "i", "li", "ol", "p", "s", "span", "strong", "u", "ul"}
ALLOWED_ATTRIBUTES = {"a": {"href"}, "p": {"data-bullet"}}
URL_SCHEMES = {"http", "https", "mailto", "tel"}
RICH_KEYS = {"content", "text", "items", "rows", "cells", "description"}
MAX_DEPTH = 40

_MARKUP = re.compile(r"<[a-zA-Z!/?]")
_TAG_OR_QUOTE = re.compile(r"""(<(?:[^<>"']|"[^"]*"|'[^']*')*>)|(["'`])""")
_HANDLER = re.compile(r"(\bon[a-z]{3,}\s*)(?:=|&#0*61;|&#x0*3d;|&equals;)", re.IGNORECASE)
_TAG_ENTITY = re.compile(r"&lt;(?=[a-zA-Z/!?])", re.IGNORECASE)
_IGNORED_IN_SCHEME = re.compile(r"[\x00-\x20]")
_SCRIPT_SCHEMES = ("javascript:", "vbscript:")
_BASE64_IMAGE = re.compile(r"data:image/[\w.+-]+;base64,[A-Za-z0-9+/]*={0,2}")
_PLAIN_URL = re.compile(r"(?:https?|mailto|tel):[^\s\"'`<>]*", re.IGNORECASE)
_UNSAFE_ID = re.compile(r"[^\w.-]")
_QUOTE_ENTITIES = {'"': "&quot;", "'": "&#39;", "`": "&#96;"}
_LOOKALIKES = str.maketrans({"'": "\u2019", "`": "\u2018", "<": "\u2039", ">": "\u203a"})


def _runs_script(value: str) -> bool:
    # innerHTML раскроет сущности раньше, чем браузер прочитает адрес.
    # Значение читается целиком: дописанные в начало пробелы и нули не сдвигают схему за предел.
    address = _IGNORED_IN_SCHEME.sub("", html.unescape(value)).lower()
    if address.startswith("data:"):
        return not address.startswith("data:image/")
    return address.startswith(_SCRIPT_SCHEMES)


def _without_handlers(value: str) -> str:
    # Знак «=» заменяется похожим: текст читается так же, обработчиком не становится.
    return _HANDLER.sub("\\1\uff1d", value)


def _defanged(value: str) -> str:
    # «&lt;img» редактор мог бы превратить обратно в тег; невидимый знак после «<» не даёт.
    return _TAG_ENTITY.sub("&lt;\u200b", value)


def _rich_text(value: str) -> str:
    cleaned = nh3.clean(
        value,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRIBUTES,
        url_schemes=URL_SCHEMES,
        link_rel=None,
    )
    return _defanged(
        _without_handlers(
            _TAG_OR_QUOTE.sub(lambda m: m.group(1) or _QUOTE_ENTITIES[m.group(2)], cleaned)
        )
    )


def _typographic(value: str) -> str:
    parts = value.split('"')
    quoted = parts[0]
    for index, part in enumerate(parts[1:]):
        quoted += ("\u201c" if index % 2 == 0 else "\u201d") + part
    return quoted.translate(_LOOKALIKES)


def _clean_text(value: str, key: str) -> str:
    if _BASE64_IMAGE.fullmatch(value):
        return value
    if _runs_script(value):
        return ""
    if _PLAIN_URL.fullmatch(value):
        return value
    if _MARKUP.search(value):
        if key in RICH_KEYS:
            return _rich_text(value)
        value = html.unescape(nh3.clean(value, tags=set()))
    return _defanged(_without_handlers(_typographic(value)))


def _clean(value: Any, key: str, depth: int) -> Any:
    if depth > MAX_DEPTH:
        raise ValueError("слишком глубокая структура блоков")
    if isinstance(value, dict):
        return {k: _clean(v, k, depth + 1) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_clean(item, key, depth + 1) for item in value]
    if isinstance(value, str):
        return _UNSAFE_ID.sub("", value) if key == "id" else _clean_text(value, key)
    return value


def clean_blocks(blocks: list) -> list:
    """Новая очищенная копия; исходные блоки не меняются."""
    return _clean(blocks, "", 0)
