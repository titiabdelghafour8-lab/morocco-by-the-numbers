"""French and Arabic versions of the caveats this app writes.

The tools give the model their caveats in English; the page shows them in the reader's language. Caveats that come
from ``data/quality.json`` (one per dataset check) have no translation yet: they are shown in English, marked as such
so the page lays them out left to right inside an Arabic answer.

Translations are machine-drafted (Modern Standard Arabic, standard French) and need a native speaker's review.
"""

from __future__ import annotations

import re

from mbn_assistant import tools as t

CAVEATS: dict[str, dict[str, str]] = {
    t.BREAK_2017: {
        "fr": "Le HCP a changé la méthode de son enquête sur l'emploi en 2017 : ne comparez les taux de chômage qu'à "
        "partir de 2017.",
        "ar": "غيّرت المندوبية السامية للتخطيط منهجية بحثها حول التشغيل سنة 2017: لا تقارن معدلات البطالة إلا ابتداءً من 2017.",
    },
    t.CPI_NOTE: {
        "fr": "Les taux sont des variations sur un an, calculées à partir de l'indice des prix du HCP (base 100 en 2017).",
        "ar": "النسب تغيرات على مدى سنة، محسوبة انطلاقا من الرقم الاستدلالي للأثمان للمندوبية السامية للتخطيط (أساس 100 "
        "سنة 2017).",
    },
    t.DROUGHT_GAPS: {
        "fr": "Les années avec trop de jours manquants sont exclues de l'indice de sécheresse.",
        "ar": "السنوات التي تنقصها أيام كثيرة مستبعدة من مؤشر الجفاف.",
    },
    t.FACILITIES_SCOPE: {
        "fr": "Ce sont des établissements publics, pas des lits ni du personnel ; les cliniques privées sont exclues et "
        "la liste des hôpitaux ne comprend pas les CHU.",
        "ar": "هذه مؤسسات عمومية، وليست أسرّة ولا أطرا صحية؛ المصحات الخاصة غير محتسبة، ولائحة المستشفيات لا تضم "
        "المراكز الاستشفائية الجامعية.",
    },
    t.FACILITIES_NO_ADDRESS: {
        "fr": "Les données n'ont ni adresses ni coordonnées : elles ne permettent pas de dire quel centre est le plus proche.",
        "ar": "لا تتضمن البيانات عناوين ولا إحداثيات: لا يمكنها تحديد أقرب مركز.",
    },
    t.PARLIAMENT_MODEL: {
        "fr": "Les thèmes viennent d'un modèle statistique appliqué aux sujets des questions ; les thèmes « mixtes » "
        "regroupent les questions par lieu.",
        "ar": "المواضيع ناتجة عن نموذج إحصائي طُبّق على عناوين الأسئلة؛ والمواضيع «المختلطة» تجمع الأسئلة حسب المكان.",
    },
    t.PARLIAMENT_SHARES: {
        "fr": "Les parts sont calculées sur l'ensemble des questions écrites et orales de l'année.",
        "ar": "النسب محسوبة من مجموع الأسئلة الكتابية والشفوية خلال السنة.",
    },
    t.PORTAL_NOT_ANALYSED: {
        "fr": "Cet assistant n'a pas analysé ces jeux de données : il peut les indiquer, pas en citer des chiffres.",
        "ar": "لم يحلل هذا المساعد مجموعات البيانات هذه: يمكنه الإشارة إليها دون ذكر أرقام منها.",
    },
}


STALE = {
    "fr": "Dernières données publiées : {as_of}, il y a plus d'un an ; rien de plus récent n'est disponible dans ce jeu de "
    "données.",
    "ar": "آخر بيانات منشورة: {as_of}، أي منذ أكثر من سنة؛ لا تتوفر أرقام أحدث في مجموعة البيانات هذه.",
}
STALE_PATTERN = re.compile(re.escape(t.STALE).replace(re.escape("{as_of}"), "(?P<as_of>[^,]+)"))


def localise_caveat(text: str, lang: str) -> tuple[str, str]:
    """The caveat in ``lang`` if this app wrote it, else the original English; returns (text, its language)."""
    if lang == "en":
        return text, "en"
    if (m := STALE_PATTERN.fullmatch(text)) and lang in STALE:
        return STALE[lang].format(as_of=m["as_of"]), lang
    tr = CAVEATS.get(text, {}).get(lang)
    return (tr, lang) if tr else (text, "en")
