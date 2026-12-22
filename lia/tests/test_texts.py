"""What Lia says itself, in the person's language."""

from string import Formatter

import pytest

from lia.texts import TEXTS, language, say


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        (None, "fr"),  # an integration that does not send it: as before
        ("fr", "fr"),
        ("fr-BE", "fr"),
        ("en", "en"),
        ("EN-gb", "en"),
        ("de", "en"),  # no texts in it: English, as Home Assistant
        ("de-FR", "en"),  # the region is not the language
        ("frr", "en"),  # North Frisian, not French
    ],
)
def test_the_language_of_assist(tag: str | None, expected: str) -> None:
    assert language(tag) == expected


def test_every_text_in_every_language_with_the_same_values() -> None:
    def values(text: str) -> set[str]:
        return {name for _, name, _, _ in Formatter().parse(text) if name}

    french = TEXTS["fr"]
    for texts in TEXTS.values():
        assert texts.keys() == french.keys()
        assert all(values(texts[key]) == values(french[key]) for key in french)
    assert say("en", "llm_error", status=529) == "LLM error 529"
