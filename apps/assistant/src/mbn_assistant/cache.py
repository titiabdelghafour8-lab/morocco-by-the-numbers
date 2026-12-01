"""Saved answers for the demo questions, used only when every model is busy.

An entry keeps the answer text and the tool calls behind it, not the figures. Replaying it runs those tools again
on the current data and checks every number of the saved text against the fresh results, so a saved answer can
never quote a figure the data no longer supports: if one fails, the entry is not used.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from mbn_assistant import guardrails as g
from mbn_assistant.agent import TEXTS, Answer, answer_from
from mbn_assistant.providers.base import ToolCall, ToolResultMessage
from mbn_assistant.tools import Toolbox, fold

SMALL_WORDS = set(
    [
        "le",
        "la",
        "les",
        "l",
        "de",
        "des",
        "du",
        "d",
        "un",
        "une",
        "en",
        "a",
        "au",
        "aux",
        "et",
        "ou",
        "est",
        "sont",
        "ce",
        "cette",
        "ces",
        "il",
        "ils",
        "elle",
        "quel",
        "quelle",
        "quels",
        "quelles",
        "the",
        "a",
        "an",
        "of",
        "in",
        "on",
        "at",
        "to",
        "is",
        "are",
        "what",
        "which",
        "how",
        "this",
        "that",
        "for",
        "and",
        "or",
        "في",
        "من",
        "عن",
        "على",
        "الى",
        "إلى",
        "ما",
        "هي",
        "هو",
        "هل",
        "كم",
        "ذلك",
        "هذه",
        "هذا",
        "التي",
        "الذي",
        "و",
        "ف",
    ]
)
"""Words that do not change what is asked; every other word must match, so Fès never matches Rabat."""


@dataclass(frozen=True)
class CachedAnswer:
    question: str
    lang: str
    text: str
    calls: list[dict[str, Any]]
    saved: str
    """Date saved (YYYY-MM-DD)."""
    model: str


def normalise_question(q: str) -> str:
    """The meaningful words of a question, sorted: no case, accents, punctuation, plurals or small words."""
    words = {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.findall(r"\w+", fold(q))}
    return " ".join(sorted(words - SMALL_WORDS))


@dataclass
class AnswerCache:
    path: Path | None = None
    entries: list[CachedAnswer] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.path is not None and self.path.is_file() and not self.entries:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            self.entries = [CachedAnswer(**e) for e in raw["answers"]]

    def find(self, question: str) -> CachedAnswer | None:
        """The saved answer to the same question (same meaningful words), or None."""
        q = normalise_question(question)
        return next((e for e in self.entries if normalise_question(e.question) == q), None)

    def add(self, question: str, answer: Answer, today: str) -> bool:
        """Save a clean answer (not refused, nothing removed, built from tools); replace any older one."""
        if answer.refused or answer.removed or answer.removed_names or answer.cached or not answer.calls:
            return False
        q = normalise_question(question)
        self.entries = [e for e in self.entries if normalise_question(e.question) != q]
        self.entries.append(CachedAnswer(question, answer.lang, answer.text, answer.calls, today, answer.model))
        return True

    def save(self) -> None:
        if self.path is None:
            raise ValueError("no path to save the answers to")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data: dict[str, Any] = {
            "note": "Saved demo answers, replayed and re-checked only when every model is busy.",
            "answers": [asdict(e) for e in self.entries],
        }
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def replay(entry: CachedAnswer, toolbox: Toolbox) -> Answer | None:
    """Run the saved tool calls on today's data; return the answer only if every number still holds."""
    results = [
        ToolResultMessage(ToolCall(f"saved-{i}", c["name"], c["args"]), toolbox.run(c["name"], c["args"]).as_payload())
        for i, c in enumerate(entry.calls)
    ]
    if any("error" in r.payload for r in results):
        return None
    known = g.known_numbers([r.payload for r in results] + [{"question": entry.question}])
    if g.unsupported(entry.text, known) or g.person_mentions(entry.text) or g.number_words(entry.text):
        return None
    answer = answer_from(entry.text, entry.lang, results)
    answer.cached = entry.saved
    answer.model = entry.model
    answer.notice = TEXTS["cached"][entry.lang].format(date=entry.saved)
    return answer
