"""The ``assistant`` command: chat, ask one question, list models, run a tool, manage saved demo answers.

    assistant web [--port 8000]       the chat page in a browser, http://127.0.0.1:8000
    assistant chat                    interactive chat (Arabic, French or English)
    assistant ask "question" [--json] one answer, with sources
    assistant models                  the Gemini models your key can use (set them in GEMINI_MODEL)
    assistant tools                   the data tools
    assistant tool NAME '{"arg": 1}'  run one tool and print its JSON result
    assistant cache build             ask the demo questions and save the clean answers (uses the API)
    assistant cache list              the saved answers

Settings come from the environment or ``.env``: GEMINI_API_KEY, GEMINI_MODEL (one model or a comma-separated
list, preferred first), ASSISTANT_PROVIDER (gemini or offline), ASSISTANT_CACHE (saved answers file).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
from collections.abc import MutableMapping, Sequence
from dataclasses import asdict, replace
from pathlib import Path

from mbn_assistant.agent import Agent, Answer, ModelPool
from mbn_assistant.cache import AnswerCache
from mbn_assistant.config import Settings, load_dotenv
from mbn_assistant.providers.base import ChatModel
from mbn_assistant.providers.fake import OfflineModel
from mbn_assistant.tools import Toolbox

DEMO_QUESTIONS = Path(__file__).resolve().parents[2] / "demo" / "questions.txt"


def make_models(s: Settings) -> list[ChatModel]:
    if s.provider == "offline":
        return [OfflineModel()]
    if s.provider == "gemini":
        from mbn_assistant.providers.gemini import GeminiModel

        s.require_gemini(need_model=True)
        attempts = 1 if len(s.gemini_models) > 1 else 2  # with fallback, the next model is the retry
        return [GeminiModel(model=m, api_key=s.gemini_api_key, attempts=attempts) for m in s.gemini_models]
    raise SystemExit(f"unknown ASSISTANT_PROVIDER {s.provider!r}: use gemini or offline")


def _print_answer(a: Answer, as_json: bool) -> None:
    if as_json:
        d = asdict(a)
        d.pop("tool_payloads")
        print(json.dumps(d, ensure_ascii=False, indent=2))
    else:
        print(a.render())


def _questions(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [q.strip() for q in lines if q.strip() and not q.lstrip().startswith("#")]


def run_evaluation(s: Settings, cases_path: Path | None, only: str, pause_s: float) -> int:
    """Ask the evaluation questions with fresh conversations (no saved answers), print and save the scores."""
    from mbn_assistant.evaluate import CASES, load_cases, run_eval, summary

    cases = load_cases(cases_path or CASES)
    if only:
        wanted = [w.strip() for w in only.split(",") if w.strip()]
        cases = [c for c in cases if any(c.id == w or c.id.startswith(w) for w in wanted)]
    toolbox = Toolbox()
    pool = ModelPool(make_models(s))

    def show(r: dict[str, object]) -> None:
        checks = r["checks"]
        failed = [k for k, ok in checks.items() if not ok] if isinstance(checks, dict) else []
        print(f"{r['status']:<5} {r['id']:<18} {r['model']!s:<24} {', '.join(failed)}", flush=True)

    results = run_eval(lambda: Agent(pool, toolbox), cases, toolbox, pause_s=pause_s, on_result=show)
    out = (cases_path or CASES).parent / "results" / f"{dt.date.today().isoformat()}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in results), encoding="utf-8", newline="\n")
    print(summary(results))
    print(f"details: {out}")
    return 0


def build_cache(s: Settings, questions: Path, pause_s: float) -> int:
    """Ask every demo question (spaced out for the free tier's per-minute limit) and save the clean answers."""
    cache = AnswerCache(s.cache_path)
    agent = Agent(make_models(s), cache=None)
    today = dt.date.today().isoformat()
    saved = 0
    for i, q in enumerate(_questions(questions)):
        if i and pause_s:
            time.sleep(pause_s)
        agent.history.clear()
        a = agent.ask(q)
        ok = cache.add(q, a, today)
        saved += ok
        why = "saved" if ok else f"not saved ({a.refused or ('numbers removed' if a.removed else 'no tool used')})"
        print(f"{why:<32} {a.model:<24} {q}")
    cache.save()
    print(f"{saved} answers saved in {s.cache_path}")
    return 0


def serve(s: Settings, host: str, port: int) -> int:
    """Run the web app; every browser session gets its own Agent over the same models and saved answers."""
    import logging

    import uvicorn

    from mbn_assistant.web import create_app

    models = make_models(s)
    cache = AnswerCache(s.cache_path)
    toolbox = Toolbox()
    pool = ModelPool(models)  # one for every visitor: a model found busy is skipped for everyone
    info = {"provider": s.provider, "models": len(models), "saved_answers": len(cache.entries)}
    app = create_app(
        lambda: Agent(pool, toolbox, cache=cache),
        per_client_per_min=s.rate_per_min,
        global_per_min=s.rate_global_per_min,
        info=info,
    )
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    print(f"Assistant: http://{host}:{port}  ({s})", flush=True)
    # Behind a host's proxy, set FORWARDED_ALLOW_IPS (uvicorn reads it) so the rate limit sees each visitor's address.
    uvicorn.run(app, host=host, port=port, log_level="warning", proxy_headers=True)
    return 0


def main(argv: Sequence[str] | None = None, env: MutableMapping[str, str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    if env is None:
        load_dotenv()
        env = os.environ
    p = argparse.ArgumentParser(prog="assistant", description="Answers questions from data.gov.ma, citing every source.")
    sub = p.add_subparsers(dest="cmd", required=True)
    web = sub.add_parser("web", help="serve the chat page (local only by default)")
    web.add_argument("--host", default="127.0.0.1", help="127.0.0.1 keeps it on this computer; 0.0.0.0 in a container")
    web.add_argument("--port", type=int, default=int(env.get("PORT", "8000")), help="default: $PORT, else 8000")
    web.add_argument("--offline", action="store_true", help="no API: keyword routing (for checks and demos)")
    sub.add_parser("chat", help="interactive chat")
    ask = sub.add_parser("ask", help="answer one question")
    ask.add_argument("question")
    ask.add_argument("--json", action="store_true", help="print the answer, sources and checks as JSON")
    sub.add_parser("models", help="list the Gemini models your key can use")
    sub.add_parser("tools", help="list the data tools")
    tool = sub.add_parser("tool", help="run one data tool")
    tool.add_argument("name")
    tool.add_argument("args", nargs="?", default="{}", help="JSON object of arguments")
    ev = sub.add_parser("eval", help="run the evaluation set (uses the API) and score every answer")
    ev.add_argument("--cases", type=Path, default=None, help="cases file (default: eval/cases.jsonl)")
    ev.add_argument("--only", default="", help="comma-separated case ids, or a prefix such as ar-")
    ev.add_argument("--pause", type=float, default=20.0, help="seconds between questions (free-tier limits)")
    cache = sub.add_parser("cache", help="saved demo answers")
    cache.add_argument("action", choices=["build", "list"])
    cache.add_argument("--questions", type=Path, default=DEMO_QUESTIONS, help="one question per line")
    cache.add_argument("--pause", type=float, default=30.0, help="seconds between questions (free-tier limits)")
    a = p.parse_args(argv)
    s = Settings.from_env(env)

    if a.cmd == "tools":
        for spec in Toolbox().specs():
            print(f"{spec.name}: {spec.description}")
        return 0
    if a.cmd == "tool":
        r = Toolbox().run(a.name, json.loads(a.args))
        print(json.dumps(r.as_payload(), ensure_ascii=False, indent=2))
        return 1 if r.error else 0
    if a.cmd == "models":
        from mbn_assistant.providers.gemini import list_models

        s.require_gemini()
        for m in list_models(api_key=s.gemini_api_key):
            print(f"{m.name}\t{m.display_name}\t{m.input_token_limit or ''}")
        return 0
    if a.cmd == "eval":
        return run_evaluation(s, a.cases, a.only, a.pause)
    if a.cmd == "cache":
        if a.action == "build":
            return build_cache(s, a.questions, a.pause)
        for e in AnswerCache(s.cache_path).entries:
            print(f"{e.saved}  {e.lang}  {e.model:<24} {e.question}")
        return 0

    if a.cmd == "web":
        return serve(replace(s, provider="offline") if a.offline else s, a.host, a.port)

    agent = Agent(make_models(s), cache=AnswerCache(s.cache_path))
    if a.cmd == "ask":
        _print_answer(agent.ask(a.question), a.json)
        return 0
    print("Posez votre question · اطرح سؤالك · Ask a question (Ctrl+C to quit)")
    while True:
        try:
            q = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if q:
            print(agent.ask(q).render())


if __name__ == "__main__":
    raise SystemExit(main())
