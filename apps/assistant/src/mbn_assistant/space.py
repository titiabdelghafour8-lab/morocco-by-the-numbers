"""Build the folder that is pushed to the Hugging Face Space (a Docker Space running the Dockerfile).

The Space gets only what the image needs (the Dockerfile, the locked dependencies, the code, the published data and the
saved answers) plus a README whose header tells Hugging Face how to run it. Standard library only, so the deploy
workflow can run it without installing the project:

    python3 apps/assistant/src/mbn_assistant/space.py space/
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

REPO_URL = "https://github.com/titiabdelghafour8-lab/morocco-by-the-numbers"

INCLUDE = [
    "Dockerfile",
    ".dockerignore",
    "pyproject.toml",
    "uv.lock",
    "LICENSE",
    "src",
    "data",
    "packages/datagovma/pyproject.toml",
    "packages/datagovma/README.md",
    "packages/datagovma/src",
    "apps/assistant/pyproject.toml",
    "apps/assistant/README.md",
    "apps/assistant/src",
    "apps/assistant/demo",
    "apps/assistant/eval/cases.jsonl",
]
SKIP = {"__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache"}

README = f"""---
title: Morocco by the Numbers · Assistant
emoji: 📊
colorFrom: blue
colorTo: green
sdk: docker
app_port: 8000
pinned: false
license: mit
short_description: Questions on Morocco's open data, every number sourced
---

# Morocco by the Numbers · citizen assistant

Ask questions about Morocco's open government data (data.gov.ma) in Arabic or French. Every number in an answer comes
from a tool that read the published data, with the dataset and publisher cited; personal data is refused.

Data: data.gov.ma, ODbL licence. Code and documentation: {REPO_URL}. This Space is deployed automatically from that
repository; do not edit it here. Independent project, not produced or endorsed by the Moroccan government.

The free Gemini tier may use questions to improve Google's products: do not type personal information.
"""


def _ignore(_: str, names: list[str]) -> set[str]:
    return {n for n in names if n in SKIP or n.endswith(".pyc")}


def build_space(root: Path, out: Path) -> Path:
    """Copy the Space's files from the repository ``root`` into a fresh ``out`` folder and return it."""
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for rel in INCLUDE:
        src = root / rel
        if not src.exists():
            raise FileNotFoundError(f"missing from the repository: {rel}")
        dest = out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dest, ignore=_ignore)
        else:
            shutil.copy2(src, dest)
    # The root package reads README.md as its long description: the Space README takes its place.
    (out / "README.md").write_text(README, encoding="utf-8", newline="\n")
    return out


if __name__ == "__main__":
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "space")
    repo = Path(__file__).resolve().parents[4]
    print(build_space(repo, target))
