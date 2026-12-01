"""The web server: one chat page and a JSON API. The key and the busy reasons stay on the server."""

from __future__ import annotations

import logging
from typing import Any

import pytest
from fastapi.testclient import TestClient

from mbn_assistant.agent import Agent
from mbn_assistant.i18n import localise_caveat
from mbn_assistant.providers.base import Message, ProviderBusy
from mbn_assistant.providers.fake import OfflineModel, ScriptedModel
from mbn_assistant.tools import FIXED_CAVEATS, Toolbox
from mbn_assistant.web import create_app


def _offline_agent() -> Agent:
    return Agent(OfflineModel(), Toolbox(fetch=lambda url: {"result": {"count": 0, "results": []}}))


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(_offline_agent))


def test_the_page_is_served_with_a_strict_content_policy(client: TestClient) -> None:
    r = client.get("/")
    assert r.status_code == 200 and "<html" in r.text
    assert "/static/app.js" in r.text and "/static/app.css" in r.text
    csp = r.headers["content-security-policy"]
    assert "default-src 'self'" in csp and "script-src 'self'" in csp
    assert client.get("/static/app.js").status_code == 200


def test_a_french_question_gets_a_french_answer_with_sources(client: TestClient) -> None:
    r = client.post("/api/ask", json={"question": "Est-ce une année de sécheresse dans le Souss ?"})
    assert r.status_code == 200
    a = r.json()
    assert a["lang"] == "fr" and a["dir"] == "ltr" and a["session"]
    assert a["sources"] and all(s["url"].startswith("https://data.gov.ma/") for s in a["sources"])
    assert {"text", "lang"} == set(a["caveats"][0])


def test_an_arabic_question_gets_a_right_to_left_answer_with_translated_caveats(client: TestClient) -> None:
    a = client.post("/api/ask", json={"question": "ما هي نسبة البطالة عند الشباب؟"}).json()
    assert a["lang"] == "ar" and a["dir"] == "rtl"
    assert any(c["lang"] == "ar" for c in a["caveats"])  # the 2017 method caveat, in Arabic


def test_personal_data_is_refused(client: TestClient) -> None:
    a = client.post("/api/ask", json={"question": "Quel député a posé le plus de questions ?"}).json()
    assert a["refused"] == "personal_data" and a["sources"] == []


@pytest.mark.parametrize("question", ["", "   ", "x" * 501])
def test_empty_or_too_long_questions_are_rejected(client: TestClient, question: str) -> None:
    assert client.post("/api/ask", json={"question": question}).status_code == 422


def test_internals_are_not_sent_to_the_browser(client: TestClient) -> None:
    a = client.post("/api/ask", json={"question": "Est-ce une année de sécheresse dans le Souss ?"}).json()
    assert not {"detail", "tool_payloads", "calls", "removed"} & set(a)


def test_a_busy_reason_is_logged_not_shown(caplog: pytest.LogCaptureFixture) -> None:
    def busy(_: list[Message]) -> Message:
        raise ProviderBusy("429 RESOURCE_EXHAUSTED quota")

    client = TestClient(create_app(lambda: Agent(ScriptedModel([busy], name="m"), Toolbox())))
    with caplog.at_level(logging.WARNING, logger="mbn_assistant.web"):
        a = client.post("/api/ask", json={"question": "Quel est le taux de chômage des jeunes ?"}).json()
    assert a["refused"] == "busy" and "429" not in str(a)
    assert "429" in caplog.text


def test_each_browser_session_has_its_own_conversation() -> None:
    made: list[Agent] = []

    def factory() -> Agent:
        made.append(_offline_agent())
        return made[-1]

    client = TestClient(create_app(factory, max_sessions=2))
    s1 = client.post("/api/ask", json={"question": "Sécheresse dans le Souss ?"}).json()["session"]
    client.post("/api/ask", json={"question": "Et le chômage ?", "session": s1})
    assert len(made) == 1 and len(made[0].history) == 4
    s2 = client.post("/api/ask", json={"question": "Sécheresse ?"}).json()["session"]
    assert s2 != s1 and len(made) == 2
    client.post("/api/ask", json={"question": "Sécheresse ?"})  # a third session pushes out the oldest
    again = client.post("/api/ask", json={"question": "Sécheresse ?", "session": s1}).json()["session"]
    assert again != s1 and len(made) == 4


def test_reset_clears_the_conversation(client: TestClient) -> None:
    s = client.post("/api/ask", json={"question": "Sécheresse dans le Souss ?"}).json()["session"]
    assert client.post("/api/reset", json={"session": s}).status_code == 200


def test_examples_come_from_the_demo_questions_by_language(client: TestClient) -> None:
    ex: dict[str, Any] = client.get("/api/examples").json()
    assert ex["fr"] and ex["ar"]
    assert all("؟" in q or "?" in q for q in ex["ar"])


def test_every_fixed_caveat_has_french_and_arabic_versions() -> None:
    for c in FIXED_CAVEATS:
        for lang in ("fr", "ar"):
            text, got = localise_caveat(c, lang)
            assert got == lang and text != c, (lang, c)


def test_unknown_caveats_stay_in_english_and_say_so() -> None:
    assert localise_caveat("Duplicates: 2 rows.", "ar") == ("Duplicates: 2 rows.", "en")
