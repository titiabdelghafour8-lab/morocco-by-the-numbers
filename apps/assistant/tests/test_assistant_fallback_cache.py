"""Model fallback (one model busy -> the next one answers) and saved demo answers (replayed and re-checked)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from mbn_assistant import cli
from mbn_assistant.agent import Agent, Answer
from mbn_assistant.cache import AnswerCache, CachedAnswer, normalise_question, replay
from mbn_assistant.config import Settings
from mbn_assistant.providers.base import Message, ProviderBusy, ToolCall
from mbn_assistant.providers.fake import ScriptedModel
from mbn_assistant.tools import Toolbox

ROADS = "En 2024, 4 024 personnes sont mortes sur les routes, selon la NARSA."


def _busy(_: list[Message]) -> Message:
    raise ProviderBusy("429 RESOURCE_EXHAUSTED")


def _roads_model(name: str, n: int = 1) -> ScriptedModel:
    steps: list[Any] = []
    for _ in range(n):
        steps += [Message.model(tool_calls=[ToolCall("c", "get_finding", {"id": "roads"})]), Message.model(text=ROADS)]
    return ScriptedModel(steps, name=name)


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


# --- fallback ------------------------------------------------------------------------------------
def test_a_busy_model_hands_the_whole_question_to_the_next_one() -> None:
    first = ScriptedModel([Message.model(tool_calls=[ToolCall("c", "get_finding", {"id": "roads"})]), _busy], name="a")
    second = _roads_model("b")
    ans = Agent([first, second], Toolbox()).ask("Combien de morts sur les routes ?")
    assert ans.model == "b" and ans.refused is None
    assert len(second.calls[0]) == 1  # the second model starts the question afresh, not mid-way
    assert ans.tool_calls == ["get_finding"]  # tool results of the abandoned attempt are not kept


def test_a_busy_model_rests_then_comes_back_first() -> None:
    clock = Clock()
    first = ScriptedModel([_busy, *_roads_model("a").steps], name="a")
    second = _roads_model("b", n=2)
    agent = Agent([first, second], Toolbox(), cooldown_s=60, clock=clock)
    assert agent.ask("Morts sur les routes ?").model == "b"
    clock.t += 30
    assert agent.ask("Morts sur les routes ?").model == "b"  # a is still resting
    clock.t += 31
    assert agent.ask("Morts sur les routes ?").model == "a"


def test_all_models_busy_without_a_saved_answer_says_busy_with_every_reason() -> None:
    ans = Agent([ScriptedModel([_busy], name="a"), ScriptedModel([_busy], name="b")], Toolbox()).ask("Morts sur les routes ?")
    assert ans.refused == "busy"
    assert "a:" in ans.detail and "b:" in ans.detail


def test_settings_read_a_list_of_models() -> None:
    s = Settings.from_env({"GEMINI_API_KEY": "k", "GEMINI_MODEL": "gemini-x, gemini-y-lite"})
    assert s.gemini_models == ("gemini-x", "gemini-y-lite")


# --- saved answers -------------------------------------------------------------------------------
def _saved(text: str = ROADS) -> CachedAnswer:
    return CachedAnswer(
        question="Combien de morts sur les routes en 2024 ?",
        lang="fr",
        text=text,
        calls=[{"name": "get_finding", "args": {"id": "roads"}}],
        saved="2026-12-01",
        model="gemini-test",
    )


def test_questions_match_despite_case_accents_and_punctuation() -> None:
    assert normalise_question("Combien de MORTS sur les routes en 2024 ?") == normalise_question(
        "combien de morts sur les routes en 2024"
    )
    cache = AnswerCache(entries=[_saved()])
    assert cache.find("combien de morts sur les routes en 2024") is not None
    assert cache.find("Combien de morts sur la route en 2024 ?") is not None  # close enough
    assert cache.find("Quel est le taux de chômage des jeunes ?") is None
    assert cache.find("Combien de morts sur les routes en 2023 ?") is None  # a different year is a different question


def test_a_question_about_another_city_never_gets_this_citys_answer() -> None:
    fes = CachedAnswer("Combien les prix alimentaires ont-ils augmenté à Fès ?", "fr", "x", [], "2026-12-01", "m")
    cache = AnswerCache(entries=[fes])
    assert cache.find("Combien les prix alimentaires ont-ils augmenté à Rabat ?") is None
    assert cache.find("combien les prix alimentaires ont ils augmente a fes") is fes


def test_replay_reruns_the_tools_and_rechecks_every_number() -> None:
    ans = replay(_saved(), Toolbox())
    assert ans is not None
    assert ans.cached == "2026-12-01" and ans.sources and "2026-12-01" in ans.notice
    assert ans.tool_calls == ["get_finding"]


def test_a_saved_answer_whose_number_no_longer_holds_is_not_used() -> None:
    assert replay(_saved("En 2024, 5 100 personnes sont mortes sur les routes."), Toolbox()) is None


def test_all_models_busy_falls_back_to_the_saved_answer() -> None:
    agent = Agent([ScriptedModel([_busy], name="a")], Toolbox(), cache=AnswerCache(entries=[_saved()]))
    ans = agent.ask("Combien de morts sur les routes en 2024 ?")
    assert ans.refused is None and ans.cached == "2026-12-01"
    assert "4 024" in ans.text and ans.notice


def test_save_and_load_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "answers.json"
    cache = AnswerCache(path)
    good = Answer(text=ROADS, lang="fr", sources=[], calls=[{"name": "get_finding", "args": {"id": "roads"}}], model="m")
    assert cache.add("Combien de morts ?", good, today="2026-12-01")
    cache.save()
    again = AnswerCache(path)
    assert again.find("combien de morts") == cache.entries[0]


@pytest.mark.parametrize(
    "bad",
    [
        Answer(text="x", lang="fr", refused="busy"),
        Answer(text="x", lang="fr", removed=["5"], calls=[{"name": "drought", "args": {}}]),
        Answer(text="x", lang="fr", calls=[]),
    ],
)
def test_only_clean_sourced_answers_are_saved(bad: Answer) -> None:
    assert not AnswerCache().add("q", bad, today="2026-12-01")


def test_cli_builds_the_cache_from_a_question_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    questions = tmp_path / "questions.txt"
    questions.write_text(
        "# demo\nEst-ce une année de sécheresse dans le Souss ?\nما هي نسبة البطالة عند الشباب؟\n", encoding="utf-8"
    )
    out = tmp_path / "answers.json"
    env = {"ASSISTANT_PROVIDER": "offline", "ASSISTANT_CACHE": str(out)}
    assert cli.main(["cache", "build", "--questions", str(questions), "--pause", "0"], env=env) == 0
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert [e["lang"] for e in saved["answers"]] == ["fr", "ar"]
    assert cli.main(["cache", "list"], env=env) == 0
    assert "sécheresse" in capsys.readouterr().out
