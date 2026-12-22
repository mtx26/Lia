"""The loop alone: order of the calls, ends of the turn, budget (a turn in memory)."""

import asyncio
from typing import Any

import pytest

from lia.loop import (
    CONVERSATION_BUDGET_SECONDS,
    MIN_CALL_SECONDS,
    LLMUnavailableError,
    ModelTurn,
    ToolCall,
    ToolLoopAssistant,
)
from tests.scripted import ScriptedChat, calls, says


class MemoryTurn:
    """A turn that records what the loop asks; ``ends`` names a call that ends the turn."""

    def __init__(self, ends: str = "") -> None:
        self.asked: list[tuple[str, Any]] = []
        self.answers: list[int] = []
        self.ends = ends
        self.done = False

    def prompt(self) -> str:
        return "[mardi] message"

    def ended(self) -> bool:
        return self.done

    async def act(self, call: ToolCall, calls: int, answer: int) -> dict[str, Any]:
        self.asked.append((call.name, calls))
        self.answers.append(answer)
        if call.name == self.ends:
            self.done = True
            return {"reply": "en pause", "status": "clarification"}
        return {"ok": True, "result": call.name}

    async def finish(self, text: str, said: list[str]) -> dict[str, Any]:
        self.asked.append(("finish", (text, said)))
        return {"reply": text, "status": "informative"}

    async def abort(self, reason: str) -> dict[str, Any]:
        self.asked.append(("abort", reason))
        return {"reply": reason, "status": "interrupted"}


def run(chat: ScriptedChat, turn: MemoryTurn, **options: Any) -> dict[str, Any]:
    history = [{"role": "user", "content": "avant"}, {"role": "assistant", "content": "ok"}]
    loop = ToolLoopAssistant(chat, first=frozenset({"decide_proposal"}), **options)
    return asyncio.run(loop.reply(turn, history))


def test_decisions_first_then_the_answer_ends_the_turn() -> None:
    chat = ScriptedChat(
        calls(("upsert_place", {}), ("decide_proposal", {})), says("  C'est prêt.  ")
    )
    turn = MemoryTurn()
    reply = run(chat, turn)
    assert reply == {"reply": "C'est prêt.", "status": "informative"}
    assert turn.asked == [
        ("decide_proposal", 2),
        ("upsert_place", 2),
        ("finish", ("C'est prêt.", ["avant", "ok"])),
    ]
    assert [[call.name for call, _ in step] for step in chat.results] == [
        ["decide_proposal", "upsert_place"]
    ]
    assert chat.opened == [
        (
            [{"role": "user", "content": "avant"}, {"role": "assistant", "content": "ok"}],
            "[mardi] message",
        )
    ]


def test_a_call_that_ends_the_turn_is_the_answer() -> None:
    chat = ScriptedChat(calls(("clarify_request", {"question": "Où ?"})), says("jamais lu"))
    turn = MemoryTurn(ends="clarify_request")
    assert run(chat, turn)["status"] == "clarification"
    assert len(chat.steps) == 1  # the model is not asked again


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (ModelTurn([], truncated=True), "réponse du modèle tronquée"),
        (ModelTurn([], "   "), "le modèle n'a pas formulé de réponse"),
    ],
)
def test_an_unusable_answer_interrupts(answer: ModelTurn, reason: str) -> None:
    turn = MemoryTurn()
    assert run(ScriptedChat(answer), turn)["reply"] == reason
    assert turn.asked == [("abort", reason)]


def test_out_of_time_interrupts_without_asking_the_model() -> None:
    times = iter([0.0, 0.0, CONVERSATION_BUDGET_SECONDS - MIN_CALL_SECONDS + 1])
    chat = ScriptedChat(calls(("list_places", {})))
    turn = MemoryTurn()
    reply = run(chat, turn, clock=lambda: next(times))
    assert reply["reply"] == "je manque de temps pour finir"
    assert turn.asked == [("list_places", 1), ("abort", "je manque de temps pour finir")]


def test_a_model_call_cut_by_the_budget_interrupts() -> None:
    """10 s left: the call gets them and takes longer. The person hears that time ran out, not
    that Claude is out of reach."""
    times = iter([0.0, CONVERSATION_BUDGET_SECONDS - 10])
    turn = MemoryTurn()
    reply = run(ScriptedChat(TimeoutError()), turn, clock=lambda: next(times))
    assert reply["reply"] == "je manque de temps pour finir"
    assert turn.asked == [("abort", "je manque de temps pour finir")]


def test_a_refusal_or_an_outage_leaves_the_turn_unfinished() -> None:
    for step in (ModelTurn([], refused=True), LLMUnavailableError("LLM injoignable")):
        turn = MemoryTurn()
        with pytest.raises(LLMUnavailableError):
            run(ScriptedChat(step), turn)
        assert turn.asked == []


def test_the_person_hears_why_in_their_language() -> None:
    turn = MemoryTurn()
    reply = run(ScriptedChat(ModelTurn([], truncated=True)), turn, language="en")
    assert reply["reply"] == "the model's answer was cut off"
    with pytest.raises(LLMUnavailableError, match=r"^request declined by the model$"):
        run(ScriptedChat(ModelTurn([], refused=True)), MemoryTurn(), language="en")


def test_each_call_knows_its_answer_in_the_turn() -> None:
    # Tempo refuses a decision that does not come in the model's first answer (Tempo#44).
    chat = ScriptedChat(
        calls(("list_places", {})), calls(("decide_proposal", {}), ("get_agenda", {})), says("ok")
    )
    turn = MemoryTurn()
    run(chat, turn)
    assert turn.answers == [1, 2, 2]
