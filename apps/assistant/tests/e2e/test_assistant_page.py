"""The chat page in a real browser, with the offline model (no API): Arabic right to left, sources, phones, dark."""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator

import pytest
import uvicorn
from playwright.sync_api import Page, expect

from mbn_assistant.agent import Agent
from mbn_assistant.providers.fake import OfflineModel
from mbn_assistant.tools import Toolbox
from mbn_assistant.web import create_app

pytestmark = pytest.mark.e2e


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def app_url() -> Iterator[str]:
    toolbox = Toolbox(fetch=lambda url: {"result": {"count": 0, "results": []}})
    app = create_app(lambda: Agent(OfflineModel(), toolbox))
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    t.join(timeout=5)


@pytest.fixture(params=[(1280, 900, "light"), (375, 812, "dark")], ids=["desktop-light", "phone-dark"])
def screen(request: pytest.FixtureRequest, page: Page) -> tuple[int, int, str]:
    w, h, scheme = request.param
    page.set_viewport_size({"width": w, "height": h})
    page.emulate_media(color_scheme=scheme)
    return w, h, scheme


def _ask(page: Page, question: str) -> None:
    page.fill("#q", question)
    page.press("#q", "Enter")
    expect(page.locator(".msg.bot .answer")).to_have_count(1)


def test_an_arabic_question_reads_right_to_left_with_sources(page: Page, app_url: str, screen: tuple[int, int, str]) -> None:
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(app_url)
    page.click(".lang button[data-lang='ar']")
    expect(page.locator("html")).to_have_attribute("dir", "rtl")
    expect(page.locator("#send")).to_have_text("إرسال")
    _ask(page, "ما هي نسبة البطالة عند الشباب؟")
    bubble = page.locator(".msg.bot .bubble")
    expect(bubble).to_have_attribute("dir", "rtl")
    expect(bubble).to_have_attribute("lang", "ar")
    expect(bubble.locator(".card a").first).to_have_attribute("href", "https://data.gov.ma/data/fr/dataset/data_i4252")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    assert not errors


def test_a_french_example_gets_an_answer_with_notes(page: Page, app_url: str, screen: tuple[int, int, str]) -> None:
    page.goto(app_url)
    page.click(".lang button[data-lang='fr']")
    page.locator(".examples button", has_text="sécheresse").click()
    bubble = page.locator(".msg.bot .bubble")
    expect(bubble).to_have_attribute("dir", "ltr")
    expect(bubble.locator(".card")).to_have_count(2)
    bubble.locator(".caveats summary").click()
    expect(bubble.locator(".caveats li").first).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")


def test_a_personal_data_question_is_refused_and_a_new_conversation_clears_the_page(page: Page, app_url: str) -> None:
    page.goto(app_url)
    page.click(".lang button[data-lang='fr']")
    _ask(page, "Quel député a posé le plus de questions ?")
    expect(page.locator(".msg.bot.refused")).to_have_count(1)
    expect(page.locator(".msg.bot .card")).to_have_count(0)
    page.click("#reset")
    expect(page.locator(".msg")).to_have_count(0)
    expect(page.locator("#intro")).to_be_visible()
