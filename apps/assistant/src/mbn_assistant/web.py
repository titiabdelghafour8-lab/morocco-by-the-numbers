"""The web app: one chat page and a small JSON API, run locally for the demo.

The API key stays in the server process. The browser gets the answer, its sources, its caveats in the reader's
language and the notices; never the tool payloads, the saved calls or why the provider was busy (that is logged).
Each browser session has its own conversation (an Agent), kept in memory, oldest dropped first.
"""

from __future__ import annotations

import logging
import math
import secrets
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, StringConstraints

from mbn_assistant import guardrails as g
from mbn_assistant.agent import TEXTS, Agent, Answer
from mbn_assistant.i18n import localise_caveat

log = logging.getLogger("mbn_assistant.web")

STATIC = Path(__file__).parent / "static"
DEMO_QUESTIONS = Path(__file__).resolve().parents[2] / "demo" / "questions.txt"
MAX_QUESTION = 500

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' https://fonts.googleapis.com; "
    "font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'"
)

Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUESTION)]


class AskBody(BaseModel):
    question: Question
    session: str | None = None


class ResetBody(BaseModel):
    session: str


class Sessions:
    """Conversations by session id, at most ``limit`` of them, the least recently used dropped first."""

    def __init__(self, factory: Callable[[], Agent], limit: int) -> None:
        self.factory = factory
        self.limit = limit
        self._agents: OrderedDict[str, tuple[Agent, threading.Lock]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, sid: str | None) -> tuple[str, Agent, threading.Lock]:
        with self._lock:
            if sid and sid in self._agents:
                self._agents.move_to_end(sid)
                agent, lock = self._agents[sid]
                return sid, agent, lock
            sid = secrets.token_urlsafe(16)
            self._agents[sid] = (self.factory(), threading.Lock())
            while len(self._agents) > self.limit:
                self._agents.popitem(last=False)
            agent, lock = self._agents[sid]
            return sid, agent, lock

    def reset(self, sid: str) -> None:
        with self._lock:
            if sid in self._agents:
                self._agents[sid][0].history.clear()


def to_browser(a: Answer, session: str) -> dict[str, Any]:
    caveats = [dict(zip(("text", "lang"), localise_caveat(c, a.lang), strict=True)) for c in a.caveats[:4]]
    return {
        "session": session,
        "text": a.text,
        "lang": a.lang,
        "dir": "rtl" if a.lang == "ar" else "ltr",
        "sources": [s.as_dict() for s in a.sources],
        "caveats": caveats,
        "notice": a.notice,
        "refused": a.refused,
        "cached": a.cached,
        "model": a.model,
    }


def examples(path: Path = DEMO_QUESTIONS) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {"fr": [], "ar": [], "en": []}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            q = line.strip()
            if q and not q.startswith("#"):
                out[g.detect_language(q)].append(q)
    return out


class RateLimiter:
    """Questions per minute, per visitor and for the whole server (the free Gemini quota is shared by everyone)."""

    def __init__(self, per_client: int, total: int, clock: Callable[[], float], window_s: float = 60.0) -> None:
        self.per_client, self.total, self.clock, self.window = per_client, total, clock, window_s
        self._clients: OrderedDict[str, deque[float]] = OrderedDict()
        self._all: deque[float] = deque()
        self._lock = threading.Lock()

    def _trim(self, q: deque[float], now: float) -> None:
        while q and q[0] <= now - self.window:
            q.popleft()

    def allow(self, client: str) -> float:
        """0 if the question may go ahead (and counts it), else the seconds to wait."""
        with self._lock:
            now = self.clock()
            mine = self._clients.setdefault(client, deque())
            self._clients.move_to_end(client)
            while len(self._clients) > 10_000:
                self._clients.popitem(last=False)
            self._trim(mine, now)
            self._trim(self._all, now)
            if len(mine) >= self.per_client:
                return mine[0] + self.window - now
            if len(self._all) >= self.total:
                return self._all[0] + self.window - now
            mine.append(now)
            self._all.append(now)
            return 0.0


def limited(question: str, session: str | None, wait_s: float) -> JSONResponse:
    lang = g.detect_language(question)
    body: dict[str, Any] = {
        "session": session,
        "text": TEXTS["rate_limited"][lang],
        "lang": lang,
        "dir": "rtl" if lang == "ar" else "ltr",
        "sources": [],
        "caveats": [],
        "notice": "",
        "refused": "rate_limited",
        "cached": "",
        "model": "",
    }
    return JSONResponse(body, status_code=429, headers={"Retry-After": str(max(1, math.ceil(wait_s)))})


def create_app(
    agent_factory: Callable[[], Agent],
    max_sessions: int = 200,
    per_client_per_min: int = 10,
    global_per_min: int = 30,
    clock: Callable[[], float] = time.monotonic,
    info: dict[str, Any] | None = None,
) -> FastAPI:
    """The app. ``info`` (provider, number of models, saved answers) is shown by /healthz: never put secrets in it."""
    app = FastAPI(title="Morocco by the Numbers: assistant", docs_url=None, redoc_url=None, openapi_url=None)
    sessions = Sessions(agent_factory, max_sessions)
    limiter = RateLimiter(per_client_per_min, global_per_min, clock)
    demo = examples()
    health = {"ok": True, **(info or {})}

    @app.middleware("http")
    async def security_headers(request: Request, call_next: Callable[[Request], Any]) -> Response:
        response: Response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html", media_type="text/html; charset=utf-8")

    @app.get("/api/examples")
    def get_examples() -> dict[str, list[str]]:
        return demo

    @app.get("/healthz")
    def healthz() -> dict[str, Any]:
        return health

    @app.post("/api/ask", response_model=None)
    def ask(body: AskBody, request: Request) -> dict[str, Any] | JSONResponse:
        # Refusals are answered without the model, so they do not use up the limit.
        if not (g.asks_for_personal_data(body.question) or g.asks_for_prediction(body.question)):
            client = request.client.host if request.client else "unknown"
            wait = limiter.allow(client)
            if wait:
                return limited(body.question, body.session, wait)
        sid, agent, lock = sessions.get(body.session)
        with lock:
            answer = agent.ask(body.question)
        if answer.detail:
            log.warning("provider busy: %s", answer.detail)
        return to_browser(answer, sid)

    @app.post("/api/reset")
    def reset(body: ResetBody) -> dict[str, bool]:
        sessions.reset(body.session)
        return {"ok": True}

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
