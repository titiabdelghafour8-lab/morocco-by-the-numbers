"""Settings from the environment and a git-ignored ``.env`` file. The API key is never printed or logged."""

from __future__ import annotations

import os
from collections.abc import MutableMapping
from dataclasses import dataclass, field
from pathlib import Path

from mbn.config import ROOT

ENV_FILE = ROOT / ".env"
DEFAULT_CACHE = ROOT / "apps" / "assistant" / "demo" / "answers.json"


def load_dotenv(path: Path = ENV_FILE, env: MutableMapping[str, str] | None = None) -> None:
    """Read KEY=value lines into ``env`` (default ``os.environ``) without overriding what is already set."""
    target = os.environ if env is None else env
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip("'\"")
        if key and key not in target:
            target[key] = value


@dataclass(frozen=True)
class Settings:
    provider: str = "gemini"
    """gemini, or offline (keyword routing, no API: for demos and tests)."""
    gemini_models: tuple[str, ...] = ()
    """GEMINI_MODEL, comma-separated: the first is preferred, the others take over while it is busy."""
    gemini_api_key: str = field(default="", repr=False)
    cache_path: Path = DEFAULT_CACHE
    """Saved demo answers (ASSISTANT_CACHE), replayed only when every model is busy."""
    rate_per_min: int = 10
    """Questions per minute per visitor (ASSISTANT_RATE_PER_MIN)."""
    rate_global_per_min: int = 30
    """Questions per minute for the whole server (ASSISTANT_RATE_GLOBAL_PER_MIN): protects the shared Gemini quota."""

    @classmethod
    def from_env(cls, env: MutableMapping[str, str] | None = None) -> Settings:
        e = os.environ if env is None else env
        return cls(
            provider=e.get("ASSISTANT_PROVIDER", "gemini").strip().lower() or "gemini",
            gemini_models=tuple(m.strip() for m in e.get("GEMINI_MODEL", "").split(",") if m.strip()),
            gemini_api_key=e.get("GEMINI_API_KEY", "").strip(),
            cache_path=Path(e.get("ASSISTANT_CACHE", "").strip() or DEFAULT_CACHE),
            rate_per_min=int(e.get("ASSISTANT_RATE_PER_MIN", "").strip() or 10),
            rate_global_per_min=int(e.get("ASSISTANT_RATE_GLOBAL_PER_MIN", "").strip() or 30),
        )

    def __str__(self) -> str:
        key = "set" if self.gemini_api_key else "not set"
        models = ",".join(self.gemini_models) or "(not set)"
        return f"provider={self.provider} models={models} GEMINI_API_KEY {key}"

    def require_gemini(self, need_model: bool = False) -> None:
        if not self.gemini_api_key:
            raise SystemExit(
                "GEMINI_API_KEY is not set. Create a key at https://aistudio.google.com/apikey, then copy .env.example "
                "to .env and put the key there (never in the chat or in git)."
            )
        if need_model and not self.gemini_models:
            raise SystemExit("GEMINI_MODEL is not set. Run `assistant models` to list the models your key can use.")
