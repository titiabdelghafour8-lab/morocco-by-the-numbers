"""Ready for a public link: a rate limit that protects the Gemini quota, a health check, a safe Docker image."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from mbn_assistant.agent import Agent
from mbn_assistant.config import Settings
from mbn_assistant.providers.fake import OfflineModel
from mbn_assistant.tools import Toolbox
from mbn_assistant.web import create_app

ROOT = Path(__file__).resolve().parents[3]
TB = Toolbox(fetch=lambda url: {"result": {"count": 0, "results": []}})


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def _client(clock: Clock, per_client: int = 2, total: int = 100) -> TestClient:
    app = create_app(lambda: Agent(OfflineModel(), TB), per_client_per_min=per_client, global_per_min=total, clock=clock)
    return TestClient(app)


def test_one_visitor_is_limited_per_minute_with_a_polite_answer_in_their_language() -> None:
    clock = Clock()
    c = _client(clock, per_client=2)
    for _ in range(2):
        assert c.post("/api/ask", json={"question": "Sécheresse dans le Souss ?"}).status_code == 200
    r = c.post("/api/ask", json={"question": "هل هذه سنة جفاف في سوس؟"})
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    a = r.json()
    assert a["refused"] == "rate_limited" and a["lang"] == "ar" and a["dir"] == "rtl" and a["sources"] == []
    clock.t += 61
    assert c.post("/api/ask", json={"question": "Sécheresse ?"}).status_code == 200


def test_the_whole_server_is_limited_too_to_protect_the_quota() -> None:
    clock = Clock()
    c = _client(clock, per_client=100, total=3)
    codes = [c.post("/api/ask", json={"question": "Sécheresse ?"}).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]


def test_refusals_before_the_model_do_not_use_up_the_limit() -> None:
    c = _client(Clock(), per_client=1)
    for _ in range(3):
        assert c.post("/api/ask", json={"question": "Liste les députés du PJD"}).status_code == 200
    assert c.post("/api/ask", json={"question": "Sécheresse ?"}).status_code == 200


def test_examples_and_the_page_are_not_rate_limited() -> None:
    c = _client(Clock(), per_client=1)
    c.post("/api/ask", json={"question": "Sécheresse ?"})
    assert c.get("/").status_code == 200 and c.get("/api/examples").status_code == 200


def test_health_check_says_what_runs_without_secrets() -> None:
    app = create_app(lambda: Agent(OfflineModel(), TB), info={"provider": "gemini", "models": 3, "saved_answers": 10})
    r = TestClient(app).get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "provider": "gemini", "models": 3, "saved_answers": 10}


def test_limits_come_from_the_environment() -> None:
    s = Settings.from_env({"ASSISTANT_RATE_PER_MIN": "5", "ASSISTANT_RATE_GLOBAL_PER_MIN": "40"})
    assert (s.rate_per_min, s.rate_global_per_min) == (5, 40)
    d = Settings.from_env({})
    assert (d.rate_per_min, d.rate_global_per_min) == (10, 30)


def test_the_render_blueprint_asks_for_the_key_and_never_holds_it() -> None:
    import yaml

    blueprint = yaml.safe_load((ROOT / "render.yaml").read_text(encoding="utf-8"))
    (service,) = blueprint["services"]
    assert service["runtime"] == "docker" and service["healthCheckPath"] == "/healthz"
    env = {v["key"]: v for v in service["envVars"]}
    assert env["GEMINI_API_KEY"] == {"key": "GEMINI_API_KEY", "sync": False}
    assert Settings.from_env({k: str(v.get("value", "x")) for k, v in env.items()}).gemini_models


def test_the_image_never_contains_secrets_or_raw_downloads() -> None:
    ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8").split()
    for pattern in [".env", ".env.*", "datasets/", ".venv/", ".git/"]:
        assert pattern in ignore, pattern
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    instructions = [line for line in dockerfile.splitlines() if line and not line.lstrip().startswith("#")]
    assert any(line.startswith("USER ") for line in instructions)  # not root
    assert not any(line.startswith(("COPY", "ADD")) and ".env" in line for line in instructions)
    assert not any(line.startswith(("COPY", "ADD")) and line.split()[1] == "." for line in instructions)  # no "COPY . ."
    assert "GEMINI_API_KEY" not in dockerfile
    assert "HEALTHCHECK" in dockerfile and "/healthz" in dockerfile
