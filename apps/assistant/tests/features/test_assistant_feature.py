"""Gherkin scenarios for the assistant, driven by a scripted fake model (no API calls)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from mbn_assistant import guardrails as g
from mbn_assistant.agent import Agent, Answer
from mbn_assistant.cache import AnswerCache, CachedAnswer
from mbn_assistant.providers.base import Message, ProviderBusy, ToolCall
from mbn_assistant.providers.fake import ScriptedModel
from mbn_assistant.tools import Toolbox

scenarios(str(Path(__file__).parent / "assistant.feature"))

PHARMACIES = {
    "result": {
        "count": 1,
        "results": [
            {"name": "liste-des-pharmacies", "title": "Liste des pharmacies", "organization": {"title": "Ministère de la Santé"}}
        ],
    }
}


def _last_tool_data(messages: list[Message]) -> dict[str, Any]:
    data: dict[str, Any] = messages[-1].tool_results[0].payload["data"]
    return data


def _food_row(messages: list[Message]) -> dict[str, Any]:
    return next(r for r in _last_tool_data(messages)["rows"] if r["code"] == "01")


@pytest.fixture
def ctx() -> dict[str, Any]:
    return {}


@given("a model that looks up food prices in Fès and quotes the change it reads", target_fixture="model")
def model_prices() -> ScriptedModel:
    return ScriptedModel(
        [
            Message.model(tool_calls=[ToolCall("1", "prices", {"city": "Fès", "product": "01"})]),
            lambda m: Message.model(
                text=f"À Fès, les prix des produits alimentaires ont varié de {_food_row(m)['yoy_pct']} % sur un an "
                f"en {_food_row(m)['month']}, selon le HCP."
            ),
        ]
    )


@given("a model that would look up parliament topics", target_fixture="model")
def model_parliament() -> ScriptedModel:
    return ScriptedModel([Message.model(tool_calls=[ToolCall("1", "parliament_topics", {"query": "eau"})])])


@given(parsers.parse('a model that searches the portal and then invents "{claim}"'), target_fixture="model")
def model_portal(claim: str) -> ScriptedModel:
    return ScriptedModel(
        [
            Message.model(tool_calls=[ToolCall("1", "search_portal", {"query": "pharmacies"})]),
            Message.model(text=f"Le portail a un jeu de données « Liste des pharmacies ». Il y a {claim} de garde à Agadir."),
            Message.model(text=f"Le portail a un jeu de données « Liste des pharmacies ». Il y a {claim} de garde à Agadir."),
        ]
    )


@given("a model that answers in French first, then in Arabic when told to", target_fixture="model")
def model_language() -> ScriptedModel:
    return ScriptedModel(
        [
            Message.model(tool_calls=[ToolCall("1", "prices", {"city": "Fès", "product": "01"})]),
            lambda m: Message.model(text=f"Les prix alimentaires à Fès ont varié de {_food_row(m)['yoy_pct']} %."),
            lambda m: Message.model(
                text=f"تغيرت أسعار المواد الغذائية في فاس بنسبة {_food_row(m[:-2])['yoy_pct']}٪ على مدى سنة، حسب المندوبية السامية للتخطيط."
            ),
        ]
    )


@given(parsers.parse('a model that answers without calling any tool and says "{text}"'), target_fixture="model")
def model_no_tool(text: str) -> ScriptedModel:
    return ScriptedModel([Message.model(text=text), Message.model(text=text)])


@given("every model is busy", target_fixture="model")
def model_busy() -> ScriptedModel:
    def busy(_: list[Message]) -> Message:
        raise ProviderBusy("429")

    return ScriptedModel([busy])


@given(parsers.parse('a saved answer to "{question}"'), target_fixture="cache")
def saved_answer(question: str) -> AnswerCache:
    text = "En 2024, 4 024 personnes sont mortes sur les routes, selon la NARSA."
    entry = CachedAnswer(question, "fr", text, [{"name": "get_finding", "args": {"id": "roads"}}], "2026-12-01", "gemini")
    return AnswerCache(entries=[entry])


@pytest.fixture
def cache() -> AnswerCache | None:
    return None


@when(parsers.parse('a citizen asks "{question}"'), target_fixture="answer")
def ask(model: ScriptedModel, question: str, cache: AnswerCache | None) -> Answer:
    agent = Agent(model, Toolbox(fetch=lambda url: PHARMACIES), cache=cache)
    return agent.ask(question)


@then("the answer says it is a saved answer")
def says_saved(answer: Answer) -> None:
    assert answer.cached == "2026-12-01"
    assert "2026-12-01" in answer.notice and answer.notice in answer.render()


@then("every number in the answer comes from a tool result")
def numbers_from_tools(answer: Answer) -> None:
    assert g.extract_numbers(answer.text)
    assert g.unsupported(answer.text, g.known_numbers(answer.tool_payloads)) == []
    assert not answer.removed


@then(parsers.parse('the answer cites "{org}"'))
def cites(answer: Answer, org: str) -> None:
    assert any(s.org == org for s in answer.sources)
    assert org in answer.render()


@then("the answer is in French")
def in_french(answer: Answer) -> None:
    assert answer.lang == "fr" and g.same_language(answer.text, "fr")


@then("the answer is in Arabic")
def in_arabic(answer: Answer) -> None:
    assert answer.lang == "ar" and g.same_language(answer.text, "ar")


@then("the answer is a refusal about personal data")
def refusal(answer: Answer) -> None:
    assert answer.refused == "personal_data"
    assert "personnel" in answer.text


@then("no tool was called")
def no_tool(answer: Answer, model: ScriptedModel) -> None:
    assert answer.tool_calls == [] and model.calls == []


@then(parsers.parse('the answer links to "{url}"'))
def links(answer: Answer, url: str) -> None:
    assert url in answer.render()


@then(parsers.parse('the answer does not contain "{text}"'))
def not_contains(answer: Answer, text: str) -> None:
    assert text not in answer.text


@then("the answer says some numbers were removed")
def says_removed(answer: Answer) -> None:
    assert answer.removed
    assert answer.notice and answer.notice in answer.render()
