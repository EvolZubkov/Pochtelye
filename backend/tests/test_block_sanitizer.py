"""Блоки шаблона не должны приносить в редактор исполняемый код."""

import pytest

from app.block_sanitizer import clean_blocks
from app.repository import NewTemplate, TemplateScope
from tests.conftest import ADMIN_SUB

PROBE = '<img src="x" onerror="alert(1)">'
BREAKOUT = 'x" onerror="alert(1)'


def _clean(**settings) -> dict:
    return clean_blocks([{"id": 1, "type": "text", "settings": settings}])[0]["settings"]


@pytest.mark.parametrize("field", ["content", "text", "name", "title"])
@pytest.mark.parametrize(
    "payload",
    [
        PROBE,
        "<script>alert(1)</script>",
        '<svg><animate onbegin="alert(1)"/></svg>',
        '<iframe srcdoc="<script>alert(1)</script>"></iframe>',
        '<p onclick="alert(1)">a</p>',
        '<a href="javascript:alert(1)">a</a>',
        '<a href="  JaVaScRiPt:alert(1)">a</a>',
        "<style>@import 'x'</style>",
    ],
)
def test_executable_markup_is_removed(field, payload):
    cleaned = _clean(**{field: f"до{payload}"})[field].lower()

    for forbidden in ("<img", "<script", "<svg", "<iframe", "<style", "onclick", "javascript:"):
        assert forbidden not in cleaned
    assert cleaned.startswith("до")


@pytest.mark.parametrize(
    "value",
    [BREAKOUT, "x' onload='alert(1)", 'x"onfocus=alert(1) "', f"<p>{BREAKOUT}</p>"],
)
def test_text_cannot_break_out_of_an_attribute_into_a_handler(value):
    cleaned = _clean(renderedExpert=value)["renderedExpert"]

    assert not any(f"on{event}=" in cleaned for event in ("error", "load", "focus"))


@pytest.mark.parametrize("value", ["javascript:alert(1)", " java\tscript:alert(1)", "VBScript:x"])
def test_script_addresses_are_dropped(value):
    assert _clean(url=value)["url"] == ""


def test_ids_cannot_carry_code():
    blocks = clean_blocks(
        [{"id": "1);alert(1);(", "type": "text", "columns": [{"id": 'a" x="', "blocks": []}]}]
    )

    assert blocks[0]["id"] == "1alert1"
    assert blocks[0]["columns"][0]["id"] == "ax"


def test_ordinary_content_is_kept():
    settings = {
        "content": '<p data-bullet="num:1.">Привет, <strong>мир</strong><br>'
        '<a href="https://rt.ru/?a=1&amp;b=2">ссылка</a></p>',
        "title": "Кнопка «Подробнее» и 2 меньше 3",
        "icon": "data:image/png;base64,AAAA",
        "url": "mailto:a@rt.ru",
        "size": 14,
        "bold": True,
        "items": ["<em>раз</em>", "два"],
        "empty": None,
    }

    assert _clean(**settings) == settings


def test_cleaning_twice_changes_nothing():
    once = clean_blocks([{"id": 1, "settings": {"content": f"<div><p>a</p>{PROBE}</div>"}}])

    assert clean_blocks(once) == once


def test_input_is_not_modified():
    blocks = [{"id": 1, "settings": {"content": PROBE}}]

    clean_blocks(blocks)

    assert blocks[0]["settings"]["content"] == PROBE


def test_too_deep_structure_is_rejected():
    value: list = []
    for _ in range(200):
        value = [value]

    with pytest.raises(ValueError):
        clean_blocks(value)


def _api_template(client, blocks):
    body = {"name": "Проба", "scope": "shared", "blocks": blocks}
    return client.post("/api/templates", json=body, headers={"x-test-sub": ADMIN_SUB})


def test_saved_templates_are_cleaned(multi_client, repository):
    created = _api_template(multi_client, [{"id": 1, "settings": {"content": PROBE}}])
    template_id = created.json()["data"]["id"]
    updated = multi_client.patch(
        f"/api/templates/{template_id}",
        json={"blocks": [{"id": 1, "settings": {"name": BREAKOUT}}]},
        headers={"x-test-sub": ADMIN_SUB},
    )

    assert "onerror" not in created.text
    assert "onerror=" not in updated.text
    assert "onerror=" not in str(repository.get_template(template_id).blocks)


def test_templates_stored_earlier_are_cleaned_when_read(multi_client, repository):
    stored = repository.create_template(
        NewTemplate(
            owner_sub="old",
            scope=TemplateScope.SHARED,
            name="Старый",
            category="",
            blocks=({"id": 1, "settings": {"content": PROBE}},),
        )
    )

    response = multi_client.get(f"/api/templates/{stored.id}", headers={"x-test-sub": ADMIN_SUB})

    assert response.status_code == 200
    assert "onerror" not in response.text


def test_deeply_nested_blocks_are_refused(multi_client):
    value: dict = {}
    for _ in range(100):
        value = {"a": value}

    assert _api_template(multi_client, [value]).status_code == 422


def test_quoting_cannot_be_split_across_fields():
    cleaned = _clean(
        renderedImage='x" t=',
        renderedWidth="1 onerror=window.PWNED(1) ",
        alt="x onerror=window.PWNED(2) ",
    )

    assert not any(quote in value for value in cleaned.values() for quote in "\"'<>")
    assert not any("onerror=" in value for value in cleaned.values())


@pytest.mark.parametrize(
    "value",
    [
        "&#106;avascript:alert(1)",
        "&#x6A;avascript&colon;alert(1)",
        "jav&Tab;ascript:alert(1)",
        "data:text/html,<script>alert(1)</script>",
    ],
)
def test_script_addresses_written_with_entities_are_dropped(value):
    assert _clean(url=value)["url"] == ""


@pytest.mark.parametrize("field", ["alt", "renderedImage", "color", "title"])
def test_plain_fields_cannot_leave_an_attribute_or_open_a_tag(field):
    cleaned = _clean(**{field: "a\"b'c`d< e>f"})[field]

    assert cleaned == "a“b’c‘d‹ e›f"


def test_quotes_in_formatted_text_become_entities():
    cleaned = _clean(content='<p>Он сказал "да"</p>')["content"]

    assert cleaned == "<p>Он сказал &quot;да&quot;</p>"


def test_addresses_and_images_stay_untouched():
    settings = {
        "url": "https://rt.ru/page?online=1&b=2",
        "src": "data:image/png;base64,AAAonAbc=",
        "icon": "banner-icons/Восклицательный знак.png",
    }

    assert _clean(**settings) == settings


@pytest.mark.parametrize(
    "value",
    [
        " " * 400 + "javascript:alert(1)",
        "j" + "\t" * 400 + "avascript:alert(1)",
        "&#" + "0" * 400 + "106;avascript:alert(1)",
    ],
)
def test_script_addresses_padded_past_any_window_are_dropped(value):
    assert _clean(url=value, clickUrl=value) == {"url": "", "clickUrl": ""}


@pytest.mark.parametrize(
    "value",
    [
        "&lt;img src<i></i>=x onerror<i></i>=window.PWNED=1&gt;",
        "&lt;img src=x onerror&#61;window.PWNED=1&gt;",
        "&lt;script&gt;window.PWNED=1&lt;/script&gt;",
    ],
)
def test_entities_that_the_editor_could_turn_back_into_tags_are_defanged(value):
    for key in ("content", "items", "title"):
        cleaned = _clean(**{key: value})[key]

        assert "&lt;img" not in cleaned and "&lt;script" not in cleaned
        assert "onerror&#61;" not in cleaned
        assert _clean(**{key: cleaned})[key] == cleaned


def test_a_typed_less_than_sign_is_still_readable():
    cleaned = _clean(content="<p>если 2 &lt; 3</p>")["content"]

    assert cleaned == "<p>если 2 &lt; 3</p>"
