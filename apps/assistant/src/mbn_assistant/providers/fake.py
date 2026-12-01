"""Models that need no API: a scripted one for tests and a keyword-routing one for offline demos."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import Any

from mbn_assistant.guardrails import detect_language
from mbn_assistant.providers.base import Message, ToolCall, ToolSpec

Step = Message | Callable[[list[Message]], Message]


class ScriptedModel:
    """Plays back a list of replies; a reply can be a function of the messages it receives."""

    def __init__(self, steps: list[Step], name: str = "scripted") -> None:
        self.name = name
        self.steps = list(steps)
        self.calls: list[list[Message]] = []
        self.systems: list[str] = []

    def generate(self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> Message:
        self.calls.append(list(messages))
        self.systems.append(system)
        if not self.steps:
            raise AssertionError("the scripted model ran out of replies")
        step = self.steps.pop(0)
        return step(list(messages)) if callable(step) else step


# Offline routing: (pattern on the normalised question, tool, arguments)
ROUTES: list[tuple[str, str, dict[str, Any]]] = [
    (r"prix|price|اسعار|أسعار|غلاء|inflation|تضخم", "prices", {}),
    (r"chomage|chômage|unemploy|بطالة|البطالة", "get_series", {"name": "unemployment_youth"}),
    (r"sante|santé|health|صحة|صحي|hopita|مستشف|ecole|école|school|مدرس", "facilities", {}),
    (r"secheresse|sécheresse|جفاف|pluie|rain|drought|souss", "drought", {}),
    (r"depute|député|parlement|parliament|\bmps?\b|نواب|النواب|برلمان", "parliament_topics", {}),
]
CITIES = ["Fès", "Rabat", "Casablanca", "Marrakech", "Agadir", "Tanger", "Oujda", "Meknès", "Tétouan", "Laâyoune"]
CITY_AR = {
    "فاس": "Fès",
    "الرباط": "Rabat",
    "الدار البيضاء": "Casablanca",
    "مراكش": "Marrakech",
    "أكادير": "Agadir",
    "طنجة": "Tanger",
}


class OfflineModel:
    """Routes a question to one tool by keyword and reads back the main figures. For demos without a key."""

    name = "offline"

    def generate(self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> Message:
        last = messages[-1]
        question = next(m.text for m in reversed(messages) if m.role == "user")
        if last.role == "tool":
            return Message.model(text=_read_back(last, detect_language(question)))
        return Message.model(tool_calls=[_route(question)])


def _route(question: str) -> ToolCall:
    q = question.lower()
    for pattern, tool, args in ROUTES:
        if re.search(pattern, q):
            args = dict(args)
            if tool == "prices":
                city = next((c for c in CITIES if c.lower() in q), None) or next((v for k, v in CITY_AR.items() if k in q), None)
                args = {"city": city, "product": "01"} if city else {}
            return ToolCall("offline-1", tool, args)
    return ToolCall("offline-1", "search_portal", {"query": question})


def _read_back(msg: Message, lang: str) -> str:
    r = msg.tool_results[0]
    data: dict[str, Any] = r.payload.get("data", {})
    name = r.call.name
    ar = lang == "ar"
    if "error" in r.payload:
        return "لم أجد هذه المعطيات." if ar else "Je n'ai pas trouvé cette donnée."
    if name == "get_series":
        period, value = data["latest"][0], data["latest"][1]
        return (
            f"آخر قيمة متوفرة: {value}{data['unit']} ({period})."
            if ar
            else f"{data['label']} : {value} {data['unit']} ({period})."
        )
    if name == "drought":
        v, month = data["spi12_latest"], data["spi12_latest_month"]
        return f"مؤشر الجفاف لاثني عشر شهرا: {v} ({month})." if ar else f"Indice de sécheresse sur 12 mois : {v} ({month})."
    if name == "prices" and data.get("rows"):
        row = data["rows"][0]
        if ar:
            return f"تغير الأسعار على مدى سنة في {row['city']}: {row['yoy_pct']}٪ ({row['month']})."
        return f"{row['product']} à {row['city']} : {row['yoy_pct']} % sur un an ({row['month']})."
    if name == "prices":
        n = data["national"]
        return (
            f"التضخم السنوي: {n['headline_yoy']}٪ ({n['month']})."
            if ar
            else f"Inflation sur un an : {n['headline_yoy']} % ({n['month']})."
        )
    if name == "search_portal":
        titles = (
            "؛ ".join(h["title"] for h in data.get("results", [])[:3])
            if ar
            else "; ".join(h["title"] for h in data.get("results", [])[:3])
        )
        return (
            f"مجموعات بيانات على البوابة لم أحللها: {titles}" if ar else f"Jeux de données du portail (non analysés) : {titles}"
        )
    return "إليك المعطيات المتوفرة في المصادر أدناه." if ar else "Voici les données disponibles, avec leurs sources ci-dessous."
