"""The ``assistant`` command: chat, ask one question, list models, or run a tool directly.

    assistant chat                    interactive chat (Arabic, French or English)
    assistant ask "question" [--json] one answer, with sources
    assistant models                  the Gemini models your key can use (set one as GEMINI_MODEL)
    assistant tools                   the data tools
    assistant tool NAME '{"arg": 1}'  run one tool and print its JSON result

Settings come from the environment or ``.env``: GEMINI_API_KEY, GEMINI_MODEL, ASSISTANT_PROVIDER (gemini or offline).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import MutableMapping, Sequence
from dataclasses import asdict

from mbn_assistant.agent import Agent, Answer
from mbn_assistant.config import Settings, load_dotenv
from mbn_assistant.providers.base import ChatModel
from mbn_assistant.providers.fake import OfflineModel
from mbn_assistant.tools import Toolbox


def make_model(s: Settings) -> ChatModel:
    if s.provider == "offline":
        return OfflineModel()
    if s.provider == "gemini":
        from mbn_assistant.providers.gemini import GeminiModel

        s.require_gemini(need_model=True)
        return GeminiModel(model=s.gemini_model, api_key=s.gemini_api_key)
    raise SystemExit(f"unknown ASSISTANT_PROVIDER {s.provider!r}: use gemini or offline")


def _print_answer(a: Answer, as_json: bool) -> None:
    if as_json:
        d = asdict(a)
        d.pop("tool_payloads")
        print(json.dumps(d, ensure_ascii=False, indent=2))
    else:
        print(a.render())


def main(argv: Sequence[str] | None = None, env: MutableMapping[str, str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    if env is None:
        load_dotenv()
        env = os.environ
    p = argparse.ArgumentParser(prog="assistant", description="Answers questions from data.gov.ma, citing every source.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("chat", help="interactive chat")
    ask = sub.add_parser("ask", help="answer one question")
    ask.add_argument("question")
    ask.add_argument("--json", action="store_true", help="print the answer, sources and checks as JSON")
    sub.add_parser("models", help="list the Gemini models your key can use")
    sub.add_parser("tools", help="list the data tools")
    tool = sub.add_parser("tool", help="run one data tool")
    tool.add_argument("name")
    tool.add_argument("args", nargs="?", default="{}", help="JSON object of arguments")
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

    agent = Agent(make_model(s))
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
