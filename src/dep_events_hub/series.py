"""Group DEP events into series by title.

DEP posts every series in the one Meetup group, so the title is the only signal.
Rules are checked in order and the first match wins: an episode titled
"Career Checkpoint / Kumustahan Session | DataMasters 2026 Episode 2" is DataMasters.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Series:
    slug: str
    name: str
    blurb: str
    pattern: re.Pattern[str] | None


SERIES: tuple[Series, ...] = (
    Series(
        "datamasters",
        "DataMasters",
        "DEP's regular episodes: talks, demos, resume roasts and interview practice.",
        re.compile(r"data\s*masters", re.IGNORECASE),
    ),
    Series(
        "ai-study-group",
        "AI Study Group",
        "Study sessions on AI topics such as RAG, agents and explainable AI.",
        re.compile(r"\bAI Study\b", re.IGNORECASE),
    ),
    Series(
        "open-track",
        "Open Track",
        "DEP Open Track cohorts and their demo days.",
        re.compile(r"\bopen track\b", re.IGNORECASE),
    ),
    Series(
        "deb-learning-sessions",
        "DEB Learning Sessions",
        "Numbered learning sessions from Data Engineering Bulacan (DEB).",
        re.compile(r"\bDEB Learning Session", re.IGNORECASE),
    ),
    Series(
        "data-presenters-online",
        "Data Presenters Online",
        "Online sessions where community members present their work.",
        re.compile(r"presenters online", re.IGNORECASE),
    ),
    Series(
        "hangouts",
        "Kumustahan & Tambayan",
        "Casual check-ins and hangouts: Quick Kumustahan, Beginner Tambayan and more.",
        re.compile(r"ku?mustahan|kamustahan|kwentuhan|tambay|chikahan", re.IGNORECASE),
    ),
    Series(
        "meetups",
        "Community Meetups",
        "In-person meetups, including anniversaries and the South and Bulacan chapters.",
        re.compile(r"meet-?\s?up", re.IGNORECASE),
    ),
    Series(
        "talks",
        "Talks & Workshops",
        "One-off talks, webinars and workshops.",
        None,
    ),
)

OTHER = SERIES[-1]
BY_SLUG = {series.slug: series for series in SERIES}


def series_for_title(title: object) -> Series:
    text = str(title or "")
    for series in SERIES:
        if series.pattern is not None and series.pattern.search(text):
            return series
    return OTHER
