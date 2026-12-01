"""The Gemini adapter against a fake client (no network), settings and the command line."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx2
import pytest
from google.genai import errors, types

from mbn_assistant import cli
from mbn_assistant.config import Settings, load_dotenv
from mbn_assistant.providers.base import Message, ProviderBusy, ToolCall, ToolResultMessage
from mbn_assistant.providers.gemini import GeminiModel, list_models
from mbn_assistant.tools import Toolbox


class FakeModels:
    def __init__(self, responses: list[Any]) -> None:
        self.responses = responses
        self.requests: list[dict[str, Any]] = []

    def generate_content(self, *, model: str, contents: Any, config: Any) -> types.GenerateContentResponse:
        self.requests.append({"model": model, "contents": contents, "config": config})
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        assert isinstance(r, types.GenerateContentResponse)
        return r

    def list(self) -> list[types.Model]:
        return [
            types.Model(name="models/gemini-test-flash", display_name="Flash", supported_actions=["generateContent"]),
            types.Model(name="models/text-embedding", supported_actions=["embedContent"]),
        ]


def _response(*parts: types.Part) -> types.GenerateContentResponse:
    return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(role="model", parts=list(parts)))])


def _client(models: FakeModels) -> Any:
    return SimpleNamespace(models=models)


def test_gemini_adapter_round_trip() -> None:
    call = types.Part(function_call=types.FunctionCall(id="f1", name="drought", args={}), thought_signature=b"sig")
    fake = FakeModels([_response(call), _response(types.Part.from_text(text="Réponse."))])
    gm = GeminiModel(client=_client(fake), model="gemini-test-flash")
    specs = Toolbox().specs()

    first = gm.generate("system", [Message.user("Sécheresse ?")], specs)
    assert first.tool_calls == [ToolCall("f1", "drought", {})]
    cfg = fake.requests[0]["config"]
    assert cfg.automatic_function_calling.disable is True
    assert cfg.system_instruction == "system"
    assert {d.name for d in cfg.tools[0].function_declarations} == {s.name for s in specs}

    history = [
        Message.user("Sécheresse ?"),
        first,
        Message.tool([ToolResultMessage(first.tool_calls[0], {"data": {"spi": -0.58}})]),
    ]
    second = gm.generate("system", history, specs)
    assert second.text == "Réponse." and not second.tool_calls
    sent = fake.requests[1]["contents"]
    assert sent[1].parts[0].thought_signature == b"sig"  # the model's own turn goes back unchanged
    fr = sent[2].parts[0].function_response
    assert fr.name == "drought" and fr.id == "f1" and fr.response == {"data": {"spi": -0.58}}


def test_gemini_rate_limit_becomes_provider_busy() -> None:
    fake = FakeModels([errors.ClientError(429, {"error": {"message": "quota"}})])
    with pytest.raises(ProviderBusy, match="429"):
        GeminiModel(client=_client(fake), model="m", attempts=1).generate("s", [Message.user("x")], [])


@pytest.mark.parametrize(
    "error",
    [httpx2.ConnectError("[Errno -5] No address associated with hostname"), httpx2.ReadError("connection reset")],
)
def test_a_network_failure_becomes_provider_busy_so_fallbacks_apply(error: Exception) -> None:
    fake = FakeModels([error])
    with pytest.raises(ProviderBusy, match="network"):
        GeminiModel(client=_client(fake), model="m", attempts=1).generate("s", [Message.user("x")], [])


def test_a_request_over_the_time_limit_becomes_provider_busy() -> None:
    fake = FakeModels([httpx2.ReadTimeout("slow")])
    with pytest.raises(ProviderBusy, match="time limit"):
        GeminiModel(client=_client(fake), model="m", attempts=1).generate("s", [Message.user("x")], [])


def test_unexpected_errors_are_not_hidden() -> None:
    fake = FakeModels([ValueError("bug")])
    with pytest.raises(ValueError):
        GeminiModel(client=_client(fake), model="m", attempts=1).generate("s", [Message.user("x")], [])


def test_other_client_errors_are_not_hidden() -> None:
    fake = FakeModels([errors.ClientError(400, {"error": {"message": "bad"}})])
    with pytest.raises(errors.ClientError):
        GeminiModel(client=_client(fake), model="m", attempts=1).generate("s", [Message.user("x")], [])


def test_list_models_keeps_only_text_generation_models() -> None:
    assert [m.name for m in list_models(client=_client(FakeModels([])))] == ["gemini-test-flash"]


def test_dotenv_fills_missing_variables_only(tmp_path: Path) -> None:
    f = tmp_path / ".env"
    f.write_text("# comment\nGEMINI_API_KEY=abc123\nGEMINI_MODEL='gemini-x'\nEXISTING=new\n", encoding="utf-8")
    env = {"EXISTING": "old"}
    load_dotenv(f, env)
    assert env == {"EXISTING": "old", "GEMINI_API_KEY": "abc123", "GEMINI_MODEL": "gemini-x"}


def test_settings_never_show_the_key() -> None:
    s = Settings.from_env({"GEMINI_API_KEY": "AIzaSECRETSECRET", "GEMINI_MODEL": "gemini-x"})
    assert "SECRET" not in repr(s) and "SECRET" not in str(s)
    assert s.gemini_api_key == "AIzaSECRETSECRET"


def test_missing_key_or_model_gives_a_clear_message_without_secrets() -> None:
    with pytest.raises(SystemExit, match="GEMINI_API_KEY"):
        Settings.from_env({}).require_gemini()
    with pytest.raises(SystemExit, match="assistant models"):
        Settings.from_env({"GEMINI_API_KEY": "k"}).require_gemini(need_model=True)


def test_cli_lists_tools(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["tools"], env={}) == 0
    assert "search_portal" in capsys.readouterr().out


def test_cli_runs_a_tool_directly(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["tool", "get_finding", '{"id": "roads"}'], env={}) == 0
    assert "4024" in capsys.readouterr().out


def test_cli_ask_with_the_offline_provider(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["ask", "Est-ce une année de sécheresse dans le Souss ?"], env={"ASSISTANT_PROVIDER": "offline"}) == 0
    out = capsys.readouterr().out
    assert "Sources" in out and "Souss" in out


def test_cli_ask_arabic_offline(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["ask", "ما هي نسبة البطالة عند الشباب؟"], env={"ASSISTANT_PROVIDER": "offline"}) == 0
    assert "HCP" in capsys.readouterr().out


def test_no_api_key_is_committed() -> None:
    """Fail if a tracked file holds something shaped like a Google (AIza... or AQ....) or Anthropic API key."""
    import re

    root = Path(__file__).resolve().parents[3]
    files = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True).stdout.split("\n")
    pattern = re.compile(r"AIza[0-9A-Za-z_\-]{35}|\bAQ\.[0-9A-Za-z_\-]{30,}|sk-ant-[A-Za-z0-9_\-]{20,}")
    hits = []
    for name in filter(None, files):
        p = root / name
        if p.is_file() and p.stat().st_size < 5_000_000 and pattern.search(p.read_text(encoding="utf-8", errors="ignore")):
            hits.append(name)
    assert hits == []
