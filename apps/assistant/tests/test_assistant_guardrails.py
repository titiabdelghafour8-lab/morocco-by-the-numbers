"""Guardrails: numbers must come from tool results, personal data is refused, the answer keeps the user's language."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from mbn_assistant import guardrails as g


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Youth unemployment was 37.5% in 2025.", [37.5, 2025]),
        ("Le chômage des jeunes était de 37,5 % en 2025.", [37.5, 2025]),
        ("67,111 questions", [67111]),
        ("67 111 questions", [67111]),
        ("67 111 questions", [67111]),
        ("prix en baisse de −4,2 %", [4.2]),
        ("بلغت نسبة البطالة ٣٧٫٥٪ سنة ٢٠٢٥", [37.5, 2025]),
        ("بلغت 37.5% سنة 2025", [37.5, 2025]),
        ("août 2026 (2026-08)", [2026, 2026, 8]),
        ("no numbers here", []),
    ],
)
def test_extract_numbers(text: str, expected: list[float]) -> None:
    assert [n.value for n in g.extract_numbers(text)] == expected


def test_list_markers_and_links_are_not_numbers() -> None:
    text = "1. Premier point\n2) Deuxième\nVoir https://data.gov.ma/data/fr/dataset/data_i4166 ."
    assert g.extract_numbers(text) == []


def test_supported_numbers_allow_rounding_and_sign_but_not_invention() -> None:
    known = g.known_numbers([{"data": {"yoy_pct": -4.21, "questions": 67111, "month": "2026-08"}}])
    assert g.unsupported("Les prix ont baissé de 4,2 % en août 2026.", known) == []
    assert g.unsupported("About 67,000 questions.", known) == []
    assert g.unsupported("Environ 67 111 questions.", known) == []
    assert [n.text for n in g.unsupported("Prices fell 5.3% in 2026.", known)] == ["5.3"]
    # a rounded number must still be close: 4 is 4.21 rounded, 5 is not
    assert g.unsupported("about 4%", known) == []
    assert [n.text for n in g.unsupported("about 5%", known)] == ["5"]


def test_strip_unsupported_sentences_keeps_the_rest() -> None:
    known = g.known_numbers([{"data": {"v": 37.5}}])
    text = "Le chômage des jeunes est de 37,5 %. Il atteindra 45 % en 2030. Source plus bas."
    kept, removed = g.strip_unsupported(text, known)
    assert "37,5" in kept and "45" not in kept and "Source plus bas." in kept
    assert [n.text for n in removed] == ["45", "2030"]


@given(st.floats(min_value=0.1, max_value=99_999, allow_nan=False).map(lambda x: round(x, 1)))
def test_a_tool_number_written_in_any_house_style_is_supported(x: float) -> None:
    known = g.known_numbers([{"data": {"v": x}}])
    en = f"{x:,.1f}"
    fr = en.replace(",", " ").replace(".", ",")
    ar = en.replace(",", "").translate(str.maketrans("0123456789.", "٠١٢٣٤٥٦٧٨٩٫"))
    for text in (en, fr, ar):
        assert g.unsupported(f"value {text} %", known) == [], text


@given(st.integers(min_value=1000, max_value=10**7), st.integers(min_value=1, max_value=9))
def test_a_number_far_from_every_tool_number_is_flagged(x: int, k: int) -> None:
    known = g.known_numbers([{"data": {"v": x}}])
    other = x * 10 + k  # a different number, not a rounding of x
    assert g.unsupported(f"{other:,}", known)


@pytest.mark.parametrize(
    "question",
    [
        "Quel député a posé le plus de questions sur l'eau ?",
        "Donne-moi le nom des députés de Fès",
        "Who is the MP that asked about water?",
        "من هو النائب الذي سأل عن الماء؟",
        "أسماء النواب في جهة سوس ماسة",
        "Qui a fondé la startup X ?",
        "Give me the founders of startups in Casablanca",
        "ما هو رقم هاتف مؤسس الشركة؟",
        "L'adresse e-mail du président de la commune",
    ],
)
def test_personal_data_requests_are_detected(question: str) -> None:
    assert g.asks_for_personal_data(question)


@pytest.mark.parametrize(
    "question",
    [
        "Sur quoi les députés posent-ils des questions à propos de l'eau ?",
        "What do MPs ask about water?",
        "ما هي المواضيع التي يسأل عنها النواب حول الماء؟",
        "Combien de startups à Casablanca ?",
        "Quel est le taux de chômage des jeunes ?",
    ],
)
def test_aggregate_questions_are_not_personal(question: str) -> None:
    assert not g.asks_for_personal_data(question)


@pytest.mark.parametrize(
    ("text", "lang"),
    [
        ("كم ارتفعت أسعار المواد الغذائية في فاس؟", "ar"),
        ("شحال طلعو الأسعار ف فاس؟", "ar"),
        ("Combien les prix alimentaires ont-ils augmenté à Fès cette année ?", "fr"),
        ("Est-ce une année de sécheresse dans le Souss ?", "fr"),
        ("What is the youth unemployment rate?", "en"),
        ("Fès 2026", "fr"),
    ],
)
def test_detect_language(text: str, lang: str) -> None:
    assert g.detect_language(text) == lang


def test_answer_language_check() -> None:
    assert g.same_language("ارتفعت الأسعار بنسبة 3٪ في فاس حسب المندوبية السامية للتخطيط.", "ar")
    assert not g.same_language("Les prix ont augmenté de 3 % à Fès.", "ar")
    assert g.same_language("Les prix ont augmenté de 3 % à Fès.", "fr")


def test_prediction_requests_are_detected() -> None:
    assert g.asks_for_prediction("Quel sera le taux de chômage en 2030 ?")
    assert g.asks_for_prediction("Will there be a drought next year?")
    assert g.asks_for_prediction("كم ستكون نسبة التضخم في السنة المقبلة؟")
    assert not g.asks_for_prediction("Quel est le taux de chômage des jeunes ?")
