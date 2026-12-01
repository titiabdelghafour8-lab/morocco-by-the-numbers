"""The tool loop with a scripted fake model: tool calls, checks, retries, refusals and a busy provider."""

from __future__ import annotations

from typing import Any

import pytest

from mbn_assistant.agent import Agent
from mbn_assistant.providers.base import Message, ProviderBusy, ToolCall, with_retries
from mbn_assistant.providers.fake import ScriptedModel
from mbn_assistant.tools import Toolbox


def _offline(url: str) -> dict[str, Any]:
    raise OSError("offline")


def agent(*steps: Any, **kw: Any) -> tuple[Agent, ScriptedModel]:
    m = ScriptedModel(list(steps))
    return Agent(m, Toolbox(fetch=_offline), **kw), m


def test_tool_results_go_back_to_the_model_with_their_sources() -> None:
    a, m = agent(
        Message.model(tool_calls=[ToolCall("c1", "get_finding", {"id": "roads"})]),
        Message.model(text="En 2024, 4 024 personnes sont mortes sur les routes."),
    )
    ans = a.ask("Combien de morts sur les routes ?")
    (result,) = m.calls[1][-1].tool_results
    assert result.call.id == "c1"
    assert result.payload["sources"][0]["url"].startswith("https://data.gov.ma/")
    assert ans.removed == [] and ans.sources
    assert ans.tool_calls == ["get_finding"]


def test_the_system_prompt_states_the_rules_and_the_answer_language() -> None:
    a, m = agent(Message.model(text="مرحبا"))
    a.ask("ما هي البيانات المتوفرة؟")
    assert "ar" in m.systems[0] and "source" in m.systems[0].lower()


def test_a_wrong_number_triggers_one_retry_with_feedback() -> None:
    a, m = agent(
        Message.model(tool_calls=[ToolCall("c1", "get_finding", {"id": "roads"})]),
        Message.model(text="En 2024, 5 000 personnes sont mortes."),
        Message.model(text="En 2024, 4 024 personnes sont mortes."),
    )
    ans = a.ask("Combien de morts sur les routes ?")
    assert "5 000" in m.calls[2][-1].text  # the feedback names the unsupported number
    assert "4 024" in ans.text and ans.removed == []


def test_tool_errors_are_returned_to_the_model_not_raised() -> None:
    a, m = agent(
        Message.model(tool_calls=[ToolCall("c1", "get_series", {"name": "bananas"})]),
        Message.model(text="Je n'ai pas cette série."),
    )
    ans = a.ask("Prix des bananes ?")
    assert "error" in m.calls[1][-1].tool_results[0].payload
    assert ans.text == "Je n'ai pas cette série."


def test_too_many_tool_rounds_end_with_a_plain_message() -> None:
    loop = Message.model(tool_calls=[ToolCall("c", "list_findings", {})])
    a, _ = agent(*[loop] * 10, max_steps=3)
    ans = a.ask("Combien ?")
    assert ans.text and ans.refused == "too_many_steps"


def test_prediction_requests_are_refused_politely() -> None:
    a, m = agent()
    ans = a.ask("Quel sera le taux de chômage en 2030 ?")
    assert ans.refused == "prediction" and m.calls == []


def test_a_busy_provider_gives_a_try_again_message() -> None:
    def busy(_: list[Message]) -> Message:
        raise ProviderBusy("429")

    a, _ = agent(busy)
    ans = a.ask("Quel est le taux de chômage des jeunes ?")
    assert ans.refused == "busy" and "réessayer" in ans.text
    assert ans.detail == "scripted: 429" and "429" not in ans.render()


def test_history_is_kept_between_questions() -> None:
    a, m = agent(Message.model(text="Bonjour."), Message.model(text="Encore bonjour."))
    a.ask("Bonjour")
    a.ask("Et encore ?")
    assert [x.text for x in m.calls[1] if x.role == "user"] == ["Bonjour", "Et encore ?"]


def test_with_retries_backs_off_then_gives_up() -> None:
    sleeps: list[float] = []
    attempts = {"n": 0}

    def flaky() -> str:
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise ProviderBusy("503")
        return "ok"

    assert with_retries(flaky, attempts=4, sleep=sleeps.append) == "ok"
    assert sleeps == [2.0, 4.0]

    def always() -> str:
        raise ProviderBusy("429")

    with pytest.raises(ProviderBusy):
        with_retries(always, attempts=2, sleep=sleeps.append)


def test_render_puts_sources_and_caveats_under_the_answer() -> None:
    a, _ = agent(
        Message.model(tool_calls=[ToolCall("c1", "drought", {})]),
        Message.model(text="L'indice de sécheresse était de −0,58 en 2024-08."),
    )
    out = a.ask("Est-ce une année de sécheresse dans le Souss ?").render()
    assert "Sources" in out and "data.gov.ma" in out and "ODbL" in out
