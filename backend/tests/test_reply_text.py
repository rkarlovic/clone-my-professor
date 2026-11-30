"""Reading a chat reply without the model's reasoning (llm/client.py `reply_text`)."""

from types import SimpleNamespace

import pytest

from llm.client import reply_text


def _msg(content: str | None, **extra: str) -> SimpleNamespace:
    return SimpleNamespace(content=content, **extra)


def test_plain_reply_is_kept() -> None:
    assert reply_text(_msg("ODGOVARA: DA"), thinking=True) == "ODGOVARA: DA"


def test_parser_puts_reasoning_in_its_own_field() -> None:
    msg = _msg("ODGOVARA: NE", reasoning_content="The slide says something else…")
    assert reply_text(msg, thinking=True) == "ODGOVARA: NE"


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("<think>long reasoning</think>\n\nODGOVARA: DA", "ODGOVARA: DA"),
        ("reasoning without the opening tag</think>ODGOVARA: DA", "ODGOVARA: DA"),
        ("<think>cut off in the middle of the reasoning", ""),  # no reply: unreadable verdict
    ],
)
def test_inline_reasoning_is_removed(content: str, expected: str) -> None:
    assert reply_text(_msg(content), thinking=True) == expected


@pytest.mark.parametrize("field", ["reasoning_content", "reasoning"])
def test_thinking_off_reply_filed_as_reasoning_is_the_reply(field: str) -> None:
    msg = _msg(None, **{field: "Odgovor iz izvora [1]."})
    assert reply_text(msg, thinking=False) == "Odgovor iz izvora [1]."


def test_thinking_on_reasoning_is_never_the_reply() -> None:
    # the reasoning may contain verdict-like lines; with thinking on they must not count
    msg = _msg("", reasoning_content="Maybe ODGOVARA: DA? Let me check…")
    assert reply_text(msg, thinking=True) == ""
