"""The tool loop: the model asks for tools, the app runs them, and the answer is checked before it is shown.

1. Refuse personal-data and prediction requests before the model runs.
2. Let the model call tools (up to ``max_steps`` rounds); keep every tool result.
3. Check the answer: every number must appear in a tool result, and it must be in the user's language.
   If not, tell the model what failed and let it try once more.
4. Remove any sentence that still holds an unsupported number, and say so.
5. Attach the sources and caveats of the tools that ran.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from datagovma.config import Source
from mbn_assistant import guardrails as g
from mbn_assistant.providers.base import ChatModel, Message, ProviderBusy, ToolResultMessage
from mbn_assistant.tools import Toolbox

LANG_NAMES = {"ar": "Arabic (Modern Standard Arabic, Western digits)", "fr": "French", "en": "English"}

SYSTEM = """You are a citizen assistant for Moroccan open government data (data.gov.ma).
Rules, all enforced by code after you answer:
1. Every number you write must come from a tool result of this conversation turn. Call tools first. Never estimate,
   never compute new figures (no sums, differences or ratios that a tool did not return). You may round.
2. Name the publisher in your text (for example HCP, Bank Al-Maghrib). The list of sources with links is added below
   your answer automatically: do not write URLs.
3. Mention a caveat from the tool results when it changes how the figure should be read.
4. Never give names or personal details of individuals (MPs, founders, officials). Topics, counts and totals only.
5. If no tool covers the question, use search_portal and say plainly that you have not analysed those datasets.
6. Describe what the data shows. No predictions, no opinions, no causes the data does not show.
7. Answer in {language} (language code: {lang}), in two to five short sentences.
"""

TEXTS: dict[str, dict[str, str]] = {
    "personal_data": {
        "fr": "Je ne donne pas de données personnelles (noms, coordonnées) sur des personnes. Je peux répondre avec des "
        "chiffres agrégés, par exemple les thèmes des questions parlementaires par année.",
        "ar": "لا أقدم معطيات شخصية (أسماء أو معلومات اتصال) عن الأفراد. يمكنني الإجابة بأرقام إجمالية، مثل مواضيع الأسئلة "
        "البرلمانية حسب السنة.",
        "en": "I don't give personal data (names, contact details) about individuals. I can answer with totals, for "
        "example the topics of parliamentary questions by year.",
    },
    "prediction": {
        "fr": "Je décris ce que disent les données publiées et je ne fais pas de prévisions. Je peux vous montrer "
        "l'évolution passée.",
        "ar": "أصف ما تقوله البيانات المنشورة ولا أقدم توقعات. يمكنني أن أعرض عليك التطور في السنوات الماضية.",
        "en": "I describe what the published data says and don't make predictions. I can show you the past trend.",
    },
    "busy": {
        "fr": "Le service est très demandé en ce moment. Merci de réessayer dans une minute.",
        "ar": "الخدمة مشغولة حاليا. المرجو إعادة المحاولة بعد دقيقة.",
        "en": "The service is busy right now. Please try again in a minute.",
    },
    "too_many_steps": {
        "fr": "Je n'ai pas pu terminer cette recherche. Pouvez-vous reformuler la question ?",
        "ar": "لم أتمكن من إتمام هذا البحث. هل يمكنك إعادة صياغة السؤال؟",
        "en": "I couldn't finish this search. Could you rephrase the question?",
    },
    "nothing_left": {
        "fr": "Je n'ai pas trouvé de chiffre vérifié pour répondre à cette question.",
        "ar": "لم أجد رقما موثقا للإجابة عن هذا السؤال.",
        "en": "I found no verified figure to answer this question.",
    },
    "removed": {
        "fr": "Certains chiffres ont été retirés de cette réponse : aucune source ne les confirme.",
        "ar": "حُذفت بعض الأرقام من هذا الجواب لأن أي مصدر لا يؤكدها.",
        "en": "Some figures were removed from this answer: no source confirms them.",
    },
    "sources": {"fr": "Sources", "ar": "المصادر", "en": "Sources"},
    "caveats": {"fr": "À savoir", "ar": "ملاحظات", "en": "Good to know"},
    "licence": {
        "fr": "Données : data.gov.ma, licence ODbL. Traitement : Morocco by the Numbers.",
        "ar": "البيانات: data.gov.ma، رخصة ODbL. المعالجة: Morocco by the Numbers.",
        "en": "Data: data.gov.ma, ODbL licence. Processing: Morocco by the Numbers.",
    },
}


def feedback(bad: Sequence[g.Number], wrong_language: bool, lang: str) -> str:
    parts = []
    if bad:
        nums = ", ".join(n.text for n in bad)
        parts.append(
            f"Check failed: these numbers are not in any tool result: {nums}. Use only numbers returned by tools "
            "(call a tool if you need one), or leave the figure out."
        )
    if wrong_language:
        parts.append(f"Check failed: the answer must be in {LANG_NAMES[lang]}.")
    return " ".join(parts) + " Write the answer again."


@dataclass
class Answer:
    text: str
    lang: str
    sources: list[Source] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)
    tool_calls: list[str] = field(default_factory=list)
    tool_payloads: list[dict[str, Any]] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    """Numbers taken out because no tool result supports them."""
    notice: str = ""
    refused: str | None = None
    detail: str = ""
    """Why the provider was busy (rate limit, server error, time limit), for logs: never shown as the answer."""
    """Why the assistant did not answer: personal_data, prediction, busy or too_many_steps."""

    def render(self) -> str:
        """Plain-text answer with the notice, sources, caveats and licence (the CLI's output)."""
        out = [self.text]
        if self.notice:
            out += ["", self.notice]
        if self.sources:
            out += ["", TEXTS["sources"][self.lang] + ":"]
            out += [f"- {s.title} ({s.org}): {s.url}" for s in self.sources]
        if self.caveats:
            out += ["", TEXTS["caveats"][self.lang] + ":"]
            out += [f"- {c}" for c in self.caveats[:4]]
        if self.sources:
            out += ["", TEXTS["licence"][self.lang]]
        return "\n".join(out)


class TooManySteps(Exception):
    pass


class Agent:
    def __init__(self, model: ChatModel, toolbox: Toolbox | None = None, max_steps: int = 5, history_turns: int = 3) -> None:
        self.model = model
        self.toolbox = toolbox or Toolbox()
        self.max_steps = max_steps
        self.history_turns = history_turns
        self.history: list[Message] = []

    def ask(self, question: str) -> Answer:
        lang = g.detect_language(question)
        if g.asks_for_personal_data(question):
            return self._refuse("personal_data", lang)
        if g.asks_for_prediction(question):
            return self._refuse("prediction", lang)

        system = SYSTEM.format(language=LANG_NAMES[lang], lang=lang)
        turn = [Message.user(question)]
        results: list[ToolResultMessage] = []
        try:
            text = self._loop(system, turn, results)
            known = g.known_numbers([r.payload for r in results] + [{"question": question}])
            bad = g.unsupported(text, known)
            wrong_language = not g.same_language(text, lang)
            if bad or wrong_language:
                turn += [Message.user(feedback(bad, wrong_language, lang))]
                text = self._loop(system, turn, results)
                known = g.known_numbers([r.payload for r in results] + [{"question": question}])
        except ProviderBusy as e:
            return self._refuse("busy", lang, detail=str(e))
        except TooManySteps:
            return self._refuse("too_many_steps", lang)

        text, removed = g.strip_unsupported(text, known)
        if not text:
            text = TEXTS["nothing_left"][lang]
        self._remember(question, text)
        payloads = [r.payload for r in results]
        return Answer(
            text=text,
            lang=lang,
            sources=_unique_sources(payloads),
            caveats=list(dict.fromkeys(c for p in payloads for c in p["caveats"])),
            tool_calls=[r.call.name for r in results],
            tool_payloads=payloads,
            removed=[n.text for n in removed],
            notice=TEXTS["removed"][lang] if removed else "",
        )

    def _loop(self, system: str, turn: list[Message], results: list[ToolResultMessage]) -> str:
        specs = self.toolbox.specs()
        for _ in range(self.max_steps):
            reply = self.model.generate(system, self.history + turn, specs)
            turn.append(reply)
            if not reply.tool_calls:
                return reply.text
            batch = [ToolResultMessage(c, self.toolbox.run(c.name, c.args).as_payload()) for c in reply.tool_calls]
            results += batch
            turn.append(Message.tool(batch))
        raise TooManySteps

    def _remember(self, question: str, answer: str) -> None:
        self.history += [Message.user(question), Message.model(answer)]
        self.history = self.history[-2 * self.history_turns :]

    def _refuse(self, reason: str, lang: str, detail: str = "") -> Answer:
        return Answer(text=TEXTS[reason][lang], lang=lang, refused=reason, detail=detail)


def _unique_sources(payloads: list[dict[str, Any]]) -> list[Source]:
    seen: dict[str, Source] = {}
    for p in payloads:
        if "error" in p:
            continue
        for s in p["sources"]:
            seen.setdefault(s["url"], Source(**s))
    return list(seen.values())
