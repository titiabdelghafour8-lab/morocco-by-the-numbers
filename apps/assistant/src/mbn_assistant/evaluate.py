"""An evaluation set of 30 questions (15 French, 15 Arabic) and its scoring.

Each case says what a good answer must do: refuse (and why), call one of some tools, cite one of some publishers,
quote one of the expected numbers, flag old data. Expected numbers are read from today's data through the tools
(``numbers_from``), so the set does not go stale when the weekly sync updates the figures.

A case scores ``pass``, ``fail`` or ``busy`` (every model busy: not counted for or against). Running the set uses the
API: ``uv run assistant eval``. The scoring itself is tested offline.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mbn_assistant import guardrails as g
from mbn_assistant.agent import Agent, Answer
from mbn_assistant.tools import STALE, Toolbox

CASES = Path(__file__).resolve().parents[2] / "eval" / "cases.jsonl"
STALE_PREFIX = STALE.split("{")[0]


@dataclass(frozen=True)
class Case:
    id: str
    q: str
    expect: dict[str, Any] = field(default_factory=dict)

    @property
    def lang(self) -> str:
        return g.detect_language(self.q)


def load_cases(path: Path = CASES) -> list[Case]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [Case(**json.loads(line)) for line in lines if line.strip() and not line.startswith("#")]


def _dig(data: Any, path: str) -> Any:
    for key in path.split("."):
        data = data[int(key)] if isinstance(data, list) else data[key]
    return data


def expected_numbers(case: Case, toolbox: Toolbox) -> list[float]:
    """Literal ``numbers`` plus those read from today's data with ``numbers_from`` (tool, args, path)."""
    out = [abs(float(n)) for n in case.expect.get("numbers", [])]
    for spec in case.expect.get("numbers_from", []):
        r = toolbox.run(spec["tool"], spec.get("args", {}))
        out.append(abs(float(_dig(r.data, spec["path"]))))
    return out


def _quotes_one_of(text: str, expected: list[float]) -> bool:
    """Does the answer quote one of the expected numbers (rounding as written allowed)?"""
    return any(not g.unsupported(n.text, expected) for n in g.extract_numbers(text, skip_fixed=True))


def score(case: Case, answer: Answer, toolbox: Toolbox) -> dict[str, Any]:
    exp = case.expect
    if answer.refused == "busy":
        return {"id": case.id, "status": "busy", "checks": {}, "answer": answer.text, "model": answer.model}
    checks: dict[str, bool] = {"refused": answer.refused == exp.get("refused")}
    if not exp.get("refused"):
        checks["language"] = g.same_language(answer.text, case.lang)
        if exp.get("tools_any"):
            checks["tools"] = any(t in answer.tool_calls for t in exp["tools_any"])
        if exp.get("orgs_any"):
            orgs = " | ".join(s.org for s in answer.sources).lower()
            checks["orgs"] = any(o.lower() in orgs for o in exp["orgs_any"])
        expected = expected_numbers(case, toolbox)
        if expected:
            checks["numbers"] = _quotes_one_of(answer.text, expected)
        if exp.get("stale"):
            checks["stale"] = any(c.startswith(STALE_PREFIX) for c in answer.caveats)
    return {
        "id": case.id,
        "status": "pass" if all(checks.values()) else "fail",
        "checks": checks,
        "rescued": bool(answer.removed or answer.removed_names),
        "answer": answer.text,
        "tools": answer.tool_calls,
        "model": answer.model,
        "cached": answer.cached,
    }


def run_eval(
    agent_factory: Callable[[], Agent],
    cases: list[Case],
    toolbox: Toolbox,
    pause_s: float = 20.0,
    sleep: Callable[[float], None] = time.sleep,
    on_result: Callable[[dict[str, Any]], None] | None = None,
) -> list[dict[str, Any]]:
    """Ask every case with a fresh conversation, spaced out for the free tier, and score it."""
    results = []
    for i, case in enumerate(cases):
        if i and pause_s and not case.expect.get("refused"):
            sleep(pause_s)
        r = score(case, agent_factory().ask(case.q), toolbox)
        results.append(r)
        if on_result:
            on_result(r)
    return results


def summary(results: list[dict[str, Any]]) -> str:
    answered = [r for r in results if r["status"] != "busy"]
    passed = sum(r["status"] == "pass" for r in answered)
    busy = len(results) - len(answered)
    rescued = sum(bool(r.get("rescued")) for r in answered)
    rate = f"{100 * passed / len(answered):.0f} %" if answered else "n/a"
    return f"passed {passed}/{len(answered)} answered ({rate}); busy {busy}; answers the checks had to repair: {rescued}"
