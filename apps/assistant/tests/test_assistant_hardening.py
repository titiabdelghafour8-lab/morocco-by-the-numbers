"""Fixes from the audit of 1 December 2026: every case below slipped through before."""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from mbn_assistant import guardrails as g
from mbn_assistant.agent import Agent, ModelPool
from mbn_assistant.i18n import localise_caveat
from mbn_assistant.providers.base import Message, ProviderBusy, ToolCall
from mbn_assistant.providers.fake import ScriptedModel
from mbn_assistant.tools import Toolbox, stale_caveat

TODAY = dt.date(2026, 12, 1)


# --- G1/G2: personal data, in the question ---------------------------------------------------------
@pytest.mark.parametrize(
    "question",
    [
        "Donne-moi les fondateurs de la startup Chari",
        "Liste les députés du PJD",
        "C'est qui le député de Tanger ?",
        "chkoun had depute dyal Fes?",
        "شكون هو البرلماني ديال فاس؟",
        "Tell me about Aziz Akhannouch",
        "Qui est Nabila Mounib ?",
        "Parle-moi de Fouzi Lekjaa",
    ],
)
def test_personal_data_phrasings_that_slipped_through_are_now_refused(question: str) -> None:
    assert g.asks_for_personal_data(question)


@pytest.mark.parametrize(
    "question",
    [
        "Quel ministre est responsable de l'eau ?",
        "Quel ministère est chargé de la santé ?",
        "Combien de députés y a-t-il ?",
        "What do MPs ask about water?",
        "Qui est le plus touché par le chômage ?",
        "Tell me about Souss-Massa",
        "Parle-moi de Casablanca",
    ],
)
def test_questions_about_roles_places_or_groups_are_not_refused(question: str) -> None:
    assert not g.asks_for_personal_data(question)


# --- G1: personal data, in the answer --------------------------------------------------------------
@pytest.mark.parametrize(
    "answer",
    [
        "Le député Omar Balafrej a posé 40 questions.",
        "Selon M. Aziz Akhannouch, la croissance est forte.",
        "The founder Jane Smith started it in Rabat.",
        "طرح السيد عزيز أخنوش السؤال.",
        "قدم النائب عمر بلافريج سؤالا.",
    ],
)
def test_a_named_person_in_an_answer_is_found(answer: str) -> None:
    assert g.person_mentions(answer)


@pytest.mark.parametrize(
    "answer",
    [
        "Selon le Haut-Commissariat au Plan (HCP), le chômage des jeunes est de 37,2 %.",
        "Le ministère de la Santé et de la Protection Sociale recense 10,5 centres pour 100 000 habitants.",
        "Les députés interrogent le ministre de l'Équipement sur l'eau potable.",
        "Bank Al-Maghrib publie les créances sur l'économie.",
        "سأل النواب الوزير المكلف بالماء عن الموارد المائية.",
        "حسب المندوبية السامية للتخطيط، بلغت نسبة البطالة 37.2%.",
    ],
)
def test_institutions_roles_and_publishers_are_not_taken_for_people(answer: str) -> None:
    assert g.person_mentions(answer) == []


def test_the_agent_removes_a_sentence_that_names_someone() -> None:
    model = ScriptedModel(
        [
            Message.model(tool_calls=[ToolCall("c", "parliament_topics", {"query": "eau"})]),
            Message.model(text="Les députés posent des questions sur l'eau potable. Le député Omar Balafrej en pose beaucoup."),
            Message.model(text="Les députés posent des questions sur l'eau potable. Le député Omar Balafrej en pose beaucoup."),
        ]
    )
    ans = Agent(model, Toolbox()).ask("Sur quoi les députés posent-ils des questions à propos de l'eau ?")
    assert "Balafrej" not in ans.text and "eau potable" in ans.text
    assert ans.notice and "personne" in ans.notice
    assert "named a person" in model.calls[2][-1].text  # the retry says why


# --- G3: predictions -------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "question",
    [
        "Les prix vont-ils baisser ?",
        "Est-ce que le chômage va augmenter ?",
        "What will inflation be in December?",
        "Is unemployment going to fall?",
        "واش غادي تكون الشتا هاد العام؟",
        "هل سترتفع الأسعار؟",
        "كيف سوف يتطور التضخم؟",
    ],
)
def test_more_ways_of_asking_about_the_future(question: str) -> None:
    assert g.asks_for_prediction(question)


@pytest.mark.parametrize(
    "question",
    ["Quel était le chômage en 2020 ?", "Combien de voitures en 2023 ?", "ما هو عدد السيارات؟", "Comment vont les prix à Fès ?"],
)
def test_questions_about_the_past_or_present_are_not_predictions(question: str) -> None:
    assert not g.asks_for_prediction(question)


# --- G4: fixed expressions are not figures ---------------------------------------------------------
@pytest.mark.parametrize(
    "text",
    [
        "Baisse de 5,75 % sur 12 mois.",
        "Over 12 months, prices fell 5.75%.",
        "انخفضت الأسعار بنسبة 5.75% على مدى 12 شهرا.",
        "Le chômage des 15-24 ans est de 37,2 %.",
        "Le chômage des jeunes âgés de 15 à 24 ans est de 37,2 %.",
        "بطالة الشباب من 15 إلى 24 سنة: 37.2%.",
        "10,5 centres pour 100 000 habitants.",
        "4,3 hôpitaux par million d'habitants.",
    ],
)
def test_fixed_expressions_do_not_need_a_source(text: str) -> None:
    known = g.known_numbers([{"data": {"v": 5.75, "u": 37.2, "c": 10.5, "h": 4.3}}])
    assert g.unsupported(text, known) == []


# --- G5: numbers in words --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text",
    [
        "Deux tiers des années sont sèches.",
        "Les prix ont doublé depuis 2020.",
        "Half of the questions are about water.",
        "نصف الأسئلة عن الماء.",
    ],
)
def test_quantities_in_words_are_flagged(text: str) -> None:
    assert g.number_words(text)


@pytest.mark.parametrize("text", ["Le quartier de Fès.", "Au quatrième trimestre 2025.", "في الربع الرابع من 2025."])
def test_ordinary_words_are_not_taken_for_quantities(text: str) -> None:
    assert g.number_words(text) == []


# --- D2: today's date and old data -----------------------------------------------------------------
@pytest.mark.parametrize(
    ("as_of", "old"),
    [("2024-08", True), ("2022", True), ("2025-Q4", False), ("2025-Q3", True), ("2026-08", False), ("2023", True)],
)
def test_old_data_gets_a_caveat(as_of: str, old: bool) -> None:
    assert (stale_caveat(as_of, TODAY) is not None) is old


def test_the_old_data_caveat_is_translated() -> None:
    c = stale_caveat("2024-08", TODAY)
    assert c is not None and "2024-08" in c
    fr, lang = localise_caveat(c, "fr")
    assert lang == "fr" and "2024-08" in fr
    ar, lang = localise_caveat(c, "ar")
    assert lang == "ar" and "2024-08" in ar


def test_tools_say_how_recent_their_data_is() -> None:
    tb = Toolbox(today=lambda: TODAY)
    drought = tb.run("drought", {})
    assert drought.data["as_of"] == "2024-08"
    assert any("2024-08" in c for c in drought.caveats)
    prices = tb.run("prices", {"city": "Fès"})
    assert prices.data["as_of"] == "2026-08"
    assert not any("Latest data" in c for c in prices.caveats)
    assert tb.run("get_series", {"name": "cereal_harvest"}).data["as_of"] == "2022"
    assert tb.run("parliament_topics", {}).data["as_of"] == "2023"


def test_the_model_is_told_todays_date() -> None:
    model = ScriptedModel([Message.model(text="Bonjour.")])
    Agent(model, Toolbox(), today=lambda: TODAY).ask("Bonjour")
    assert "2026-12-01" in model.systems[0]


# --- A2/S3: one pool of models for every visitor, and one deadline per question ---------------------
class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def _busy(_: list[Message]) -> Message:
    raise ProviderBusy("503")


def _ok(name: str) -> ScriptedModel:
    return ScriptedModel([Message.model(text="Bonjour."), Message.model(text="Bonjour.")], name=name)


def test_a_model_found_busy_by_one_visitor_is_skipped_for_the_next() -> None:
    clock = Clock()
    first = ScriptedModel([_busy], name="a")
    pool = ModelPool([first, _ok("b")], cooldown_s=60, clock=clock)
    assert Agent(pool, Toolbox()).ask("Bonjour").model == "b"
    second_visitor = Agent(pool, Toolbox())
    assert second_visitor.ask("Bonjour").model == "b"
    assert len(first.calls) == 1  # the busy model was not tried again by the second visitor


def test_a_question_gives_up_at_its_deadline() -> None:
    clock = Clock()

    def slow_busy(_: list[Message]) -> Message:
        clock.t += 50
        raise ProviderBusy("timeout")

    never = ScriptedModel([], name="never")
    pool = ModelPool([ScriptedModel([slow_busy], name="slow"), never], clock=clock)
    ans = Agent(pool, Toolbox(), deadline_s=45).ask("Quel est le taux de chômage des jeunes ?")
    assert ans.refused == "busy" and "deadline" in ans.detail
    assert never.calls == []


def test_models_in_a_pool_with_fallback_do_not_retry_themselves() -> None:
    from mbn_assistant.cli import make_models
    from mbn_assistant.config import Settings

    two: Any = make_models(Settings.from_env({"GEMINI_API_KEY": "k", "GEMINI_MODEL": "a,b"}))
    one: Any = make_models(Settings.from_env({"GEMINI_API_KEY": "k", "GEMINI_MODEL": "a"}))
    assert [m.attempts for m in two] == [1, 1] and one[0].attempts == 2


def test_numbers_in_tool_labels_still_count_as_known() -> None:
    known = g.known_numbers([{"data": {"label": "Unemployment rate, ages 15-24", "v": 37.2}}])
    assert 15 in known and 24 in known
