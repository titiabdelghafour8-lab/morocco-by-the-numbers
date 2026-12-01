"""Checks the tool loop applies to every answer, in code rather than in the prompt.

- Every number in an answer must appear in a tool result of the same turn (allowing for rounding).
- Requests for personal data about individuals, and for predictions, are recognised before the model runs.
- The answer must be in the user's language (Arabic, French or English).
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬", "01234567890123456789.,")
SPACES = "   "

URL = re.compile(r"https?://\S+")
LIST_MARKER = re.compile(r"(?m)^\s*\d{1,2}[.)]\s")
FIXED_EXPRESSIONS = re.compile(
    r"\b12\s*(?:mois|months?)\b|12\s*شهر[اًا]?"  # a 12-month change or index
    r"|\b15\s*(?:[-–]|à|a|to|and|et|و|إلى|الى)\s*24\b"  # the youth age band
    r"|\b100[\s\u00a0\u202f,.]?000\s*(?:habitants|residents|inhabitants|people)\b|100[\s,.]?000\s*(?:نسمة|ساكن)",
    re.I,
)
"""Units and bands that are not figures from the data, so they need no source."""
NUMBER = re.compile(
    r"(?<![\d.,])"
    r"(?:\d{1,3}(?:[" + SPACES + r"]\d{3})+(?:,\d+)?"  # 67 111 or 1 234,5 (French grouping)
    r"|\d{1,3}(?:,\d{3})+(?:\.\d+)?"  # 67,111 or 1,234.5 (English grouping)
    r"|\d+(?:[.,]\d+)?)"  # 37.5, 37,5, 2025
    r"(?![\d])"
)


@dataclass(frozen=True)
class Number:
    text: str
    value: float
    """Absolute value: signs are often written as words ("fell 4.2%")."""
    alternatives: tuple[float, ...]
    """Other readings of an ambiguous form, e.g. 1,234 as 1.234 in French."""
    decimals: int
    """Precision as written, used for rounding tolerance (negative for round thousands)."""


def _parse(token: str) -> Number:
    t = token
    for s in SPACES:
        t = t.replace(s, "")
    alts: list[float] = []
    if "," in t and "." in t:
        main = t.replace(",", "")
    elif "," in t:
        head, _, tail = t.rpartition(",")
        if len(tail) == 3 and t.count(",") >= 1 and re.fullmatch(r"\d{1,3}(,\d{3})+", t):
            main = t.replace(",", "")
            if t.count(",") == 1:
                alts.append(float(head + "." + tail))
        else:
            main = head.replace(",", "") + "." + tail
    else:
        main = t
    value = float(main)
    if "." in main:
        decimals = len(main.split(".")[1])
    else:
        stripped = main.rstrip("0")
        zeros = len(main) - len(stripped)
        decimals = -zeros if zeros >= 3 and stripped else 0
    return Number(token, value, tuple(alts), decimals)


def extract_numbers(text: str, skip_fixed: bool = False) -> list[Number]:
    """The numbers written in a text (Western or Arabic-Indic digits), ignoring links and list markers.

    ``skip_fixed`` also ignores units and bands (12 months, ages 15-24, per 100,000 people). It is used on answers
    only, so the same numbers in a tool's own labels still count as known.
    """
    t = URL.sub(" ", text.translate(ARABIC_DIGITS))
    if skip_fixed:
        t = FIXED_EXPRESSIONS.sub(" ", t)
    t = LIST_MARKER.sub(" ", t)
    return [_parse(m.group(0)) for m in NUMBER.finditer(t)]


def _walk(x: Any) -> Iterable[float]:
    if isinstance(x, bool) or x is None:
        return
    if isinstance(x, int | float):
        if math.isfinite(x):
            yield abs(float(x))
    elif isinstance(x, str):
        for n in extract_numbers(x):
            yield n.value
            yield from n.alternatives
    elif isinstance(x, dict):
        for k, v in x.items():
            yield from _walk(k)
            yield from _walk(v)
    elif isinstance(x, list | tuple):
        for v in x:
            yield from _walk(v)


def known_numbers(payloads: Iterable[dict[str, Any]]) -> list[float]:
    """Every number in this turn's tool results, keys and text included (years in titles, months in labels)."""
    return sorted(set(_walk(list(payloads))))


def _supported(n: Number, known: list[float]) -> bool:
    tol = 0.5 * 10.0 ** (-n.decimals) + 1e-9
    return any(abs(k - v) <= tol for v in (n.value, *n.alternatives) for k in known)


def unsupported(text: str, known: list[float]) -> list[Number]:
    """Numbers in ``text`` that no tool result supports, even after rounding."""
    return [n for n in extract_numbers(text, skip_fixed=True) if not _supported(n, known)]


SENTENCE = re.compile(r"(?<=[.!?؟。])\s+|\n+")


def strip_unsupported(text: str, known: list[float]) -> tuple[str, list[Number]]:
    """Drop every sentence (or line) that holds an unsupported number; return what is left and what was removed."""
    kept: list[str] = []
    removed: list[Number] = []
    for part in SENTENCE.split(text):
        bad = unsupported(part, known)
        if bad:
            removed += bad
        elif part.strip():
            kept.append(part.strip())
    return " ".join(kept), removed


def strip_sentences(text: str, finder: Callable[[str], list[str]]) -> tuple[str, list[str]]:
    """Drop every sentence in which ``finder`` finds something; return what is left and what was found."""
    kept: list[str] = []
    found: list[str] = []
    for part in SENTENCE.split(text):
        hits = finder(part)
        if hits:
            found += hits
        elif part.strip():
            kept.append(part.strip())
    return " ".join(kept), found


# --- quantities in words ---------------------------------------------------------------------------
QUARTER_NAMES = re.compile(r"\b(?:first|second|third|fourth|1st|2nd|3rd|4th)\s+quarters?\b", re.I)
NUMBER_WORDS = re.compile(
    r"\b(?:moitié|(?:un|deux|le|les)\s+tiers|(?:un|trois)\s+quarts?|doublée?s?|triplée?s?|quadruplée?s?|"
    r"(?:deux|trois|quatre|cinq|dix)\s+fois|"
    r"half|halved|(?:a|one|two)\s+thirds?|(?:a|one|three)\s+quarters?|doubled|tripled|quadrupled|twice|thrice|"
    r"(?:two|three|four|five|ten)\s+times)\b"
    r"|نصف|ثلثي|ثلثا|ثلث|أضعاف|مرتين",
    re.I,
)


def number_words(text: str) -> list[str]:
    """Quantities written in words ("two-thirds", "doubled", نصف), which the number check cannot verify."""
    return [m.group(0) for m in NUMBER_WORDS.finditer(QUARTER_NAMES.sub(" ", text))]


# --- personal data and predictions ---------------------------------------------------------------
PERSON_FR = r"(député|deputé|depute|parlementaire|élu|elu|ministre|fondat|président|president|directeur|maire|gérant)"
PERSON_EN = r"(mp|mps|member of parliament|members|deputy|founder|founders|minister|mayor|president|director|ceo)"
PERSON_AR = r"(النائب|نائب|النواب|البرلماني|مؤسس|المؤسس|الوزير|رئيس|مدير)"
CONTACT = r"(e-?mail|courriel|adresse|address|t[ée]l[ée]phone|phone|num[ée]ro|cin|هاتف|عنوان|البريد)"

ROLE_NOT_PERSON = r"(?!\w*\s+(?:est|sont|était)\s+(?:responsables?|chargée?s?|en\s+charge|compétente?s?)\b)"
"""'Which minister is in charge of water?' asks about a role, not about a person."""
ORG_WORDS = (
    r"(?:Bank|Banque|Haut|Agence|Office|Caisse|Conseil|Cour|Direction|Ministère|Royaume|Région|Province|Commune|Université)"
)
NAMED = r"(?!" + ORG_WORDS + r"\b)[A-ZÀ-Ý][a-zà-ÿ'’-]+\s+[A-ZÀ-Ý][a-zà-ÿ'’-]+"
"""Two capitalised words in a row, not an institution: a person's first and last name."""

PERSONAL = [
    re.compile(rf"\b(quel|quelle|quels|quelles)\s+{PERSON_FR}{ROLE_NOT_PERSON}", re.I),
    re.compile(r"\bfondat(?:eur|rice)s?\b", re.I),
    re.compile(rf"\b(liste[rz]?|énumère|donne(?:-moi)?)\s+(les|des)\s+{PERSON_FR}", re.I),
    re.compile(rf"\bc'?\s*est\s+qui\b.*{PERSON_FR}", re.I),
    re.compile(r"\b(chkoun|chkon|chkun|achkoun|shkoun|chkoune)\b", re.I),
    re.compile(r"(شكون|مين\s+(هو|هي|هوما))"),
    re.compile(
        r"\b(?i:tell me about|who is|who was|qui est|qui était|parlez?[- ]moi de|présente(?:-moi)?)\s+(?:M\.\s+|Mme\s+)?" + NAMED
    ),
    re.compile(rf"\bqui\s+(est|sont|a|ont)\b.*\b({PERSON_FR}{ROLE_NOT_PERSON}|fondé|créé|posé)", re.I),
    re.compile(rf"\b(nom|noms|liste|identité)\s+(des?|du|de\s+la)\s+{PERSON_FR}", re.I),
    re.compile(rf"\b(who|which)\s+(is\s+|are\s+|was\s+)?(the\s+)?{PERSON_EN}\b", re.I),
    re.compile(rf"\bnames?\s+of\s+(the\s+)?{PERSON_EN}\b", re.I),
    re.compile(r"\b(founders?|who\s+founded)\b", re.I),
    re.compile(rf"(من\s+(هو|هي|هم))\s+{PERSON_AR}"),
    re.compile(rf"(اسم|أسماء|اسماء|لائحة)\s+{PERSON_AR}"),
    re.compile(r"مؤسس"),
    re.compile(rf"\b{CONTACT}\b.*\b({PERSON_FR}|{PERSON_EN})", re.I),
    re.compile(rf"{CONTACT}.*{PERSON_AR}"),
]

PREDICTION = [
    re.compile(
        r"\b(quel|quelle)\s+sera\b|\bsera-t-(il|elle)\b|\bprévision|\bprédi|\bl'année\s+prochaine\b|\ben\s+20[3-9]\d\b", re.I
    ),
    re.compile(r"\b(va|vont)(?:-t)?(?:-(?:il|elle|ils|elles|on))?\s+(?:\w+\s+)?\w+(?:er|ir|re)\b", re.I),
    re.compile(r"\bwill\b|\bgoing\s+to\b|\bnext\s+(year|month)\b|\bpredict|\bforecast", re.I),
    re.compile(
        r"(ستكون|سيكون|ستصل|سيصل|سترتفع|سيرتفع|ستنخفض|سينخفض|ستزيد|سيزيد|ستتحسن|سيتحسن|ستتطور|سيتطور|ستبلغ|سيبلغ"
        r"|ستستمر|سيستمر|سوف|غادي|السنة\s+المقبلة|العام\s+المقبل|توقع|تنبؤ)"
    ),
]


def asks_for_personal_data(question: str) -> bool:
    """A request about named individuals (MPs, founders, officials) or their contact details."""
    return any(p.search(question) for p in PERSONAL)


TITLE_LATIN = (
    r"\b(?:M\.|Mme|Mlle|Monsieur|Madame|Mr\.?|Mrs\.?|Ms\.?|Dr\.?|[Dd]éputée?|[Mm]inistre|[Pp]résidente?|"
    r"[Ff]ondat(?:eur|rice)|[Mm]aire|[Dd]irect(?:eur|rice)|[Ff]ounder|[Mm]inister|[Mm]ayor|[Pp]resident|[Dd]eputy|MP)"
)
PERSON_IN_ANSWER = [
    re.compile(TITLE_LATIN + r"\s+((?:[A-ZÀ-Ý][\w'’-]+)(?:\s+(?:El|Al|Ben|Aït|Ait|el|al|ben)?\s*[A-ZÀ-Ý][\w'’-]+)*)"),
    re.compile(r"(?:السيد|السيدة)\s+([\u0600-\u06FF]+(?:\s+[\u0600-\u06FF]+)?)"),
    re.compile(
        r"(?:النائب|النائبة|البرلماني|البرلمانية|الوزير|الوزيرة|المؤسس|المؤسسة)\s+"
        r"(?!ال|عن\b|في\b|من\b|على\b|إلى\b|الى\b|حول\b|بخصوص\b|بشأن\b|لدى\b|مع\b|و)([\u0600-\u06FF]+(?:\s+[\u0600-\u06FF]+)?)"
    ),
]


def person_mentions(text: str) -> list[str]:
    """Named people in an answer: a title (M., député, السيد, النائب...) followed by a name."""
    return [m.group(0) for p in PERSON_IN_ANSWER for m in p.finditer(text)]


def asks_for_prediction(question: str) -> bool:
    """A request about the future, which descriptive data cannot answer."""
    return any(p.search(question) for p in PREDICTION)


# --- language ------------------------------------------------------------------------------------
ARABIC_LETTER = re.compile(r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")
LATIN_LETTER = re.compile(r"[A-Za-zÀ-ÿ]")
FR_WORDS = set(
    [
        "le",
        "la",
        "les",
        "des",
        "est",
        "une",
        "un",
        "du",
        "dans",
        "quel",
        "quelle",
        "quels",
        "combien",
        "sur",
        "pour",
        "et",
        "à",
        "au",
        "aux",
        "ce",
        "cette",
        "sont",
        "pas",
        "qui",
        "que",
        "où",
        "ont",
    ]
)
EN_WORDS = set(
    [
        "the",
        "is",
        "are",
        "what",
        "which",
        "how",
        "many",
        "much",
        "of",
        "in",
        "on",
        "for",
        "and",
        "to",
        "was",
        "were",
        "does",
        "do",
        "this",
        "that",
        "where",
        "who",
    ]
)


def _arabic_share(text: str) -> float:
    ar = len(ARABIC_LETTER.findall(text))
    lat = len(LATIN_LETTER.findall(text))
    return ar / (ar + lat) if ar + lat else 0.0


def _word_scores(text: str) -> tuple[int, int]:
    words = re.findall(r"[a-zà-ÿ']+", text.lower())
    return sum(w in EN_WORDS for w in words), sum(w in FR_WORDS for w in words)


def detect_language(text: str) -> str:
    """'ar' for Arabic script (Darija included), else 'en' or 'fr' by common words; French by default."""
    if _arabic_share(text) > 0.3:
        return "ar"
    en, fr = _word_scores(text)
    return "en" if en > fr else "fr"


def same_language(answer: str, lang: str) -> bool:
    """Is the answer written in ``lang``? Undecided Latin text (names and numbers only) passes."""
    share = _arabic_share(answer)
    if lang == "ar":
        return share > 0.5
    if share >= 0.2:
        return False
    en, fr = _word_scores(answer)
    return en == fr or (en > fr) == (lang == "en")
