"""The Hugging Face Space bundle: only what the image needs, a Space README, nothing secret or oversized."""

from __future__ import annotations

from pathlib import Path

from mbn_assistant.space import build_space

ROOT = Path(__file__).resolve().parents[3]


def test_the_space_has_its_readme_header_and_the_files_the_image_needs(tmp_path: Path) -> None:
    out = build_space(ROOT, tmp_path / "space")
    readme = (out / "README.md").read_text(encoding="utf-8")
    header = readme.split("---")[1]
    assert "sdk: docker" in header and "app_port: 8000" in header
    assert "github.com/titiabdelghafour8-lab/morocco-by-the-numbers" in readme
    for path in [
        "Dockerfile",
        ".dockerignore",
        "pyproject.toml",
        "uv.lock",
        "data/morocco_by_the_numbers.json",
        "apps/assistant/src/mbn_assistant/web.py",
        "apps/assistant/demo/answers.json",
        "packages/datagovma/src/datagovma/ckan.py",
        "src/mbn/config.py",
    ]:
        assert (out / path).is_file(), path


def test_the_space_holds_no_secrets_tests_or_large_files(tmp_path: Path) -> None:
    out = build_space(ROOT, tmp_path / "space")
    files = [p for p in out.rglob("*") if p.is_file()]
    names = {p.relative_to(out).as_posix() for p in files}
    assert not any(n == ".env" or (n.startswith(".env.") and n != ".env.example") for n in names)
    assert not any("/tests/" in f"/{n}" or n.startswith("tests/") for n in names)
    assert not any(n.startswith(("datasets/", ".git/", ".venv/")) for n in names)
    assert all(p.stat().st_size < 10_000_000 for p in files)  # Hugging Face needs LFS above 10 MB


def test_the_dockerfile_builds_without_buildkit_cache_mounts() -> None:
    assert "--mount=type=cache" not in (ROOT / "Dockerfile").read_text(encoding="utf-8")
