"""Site navigation shared by the entry script and the header menu.

Paths are relative to the repository root, the entry script's directory, which is
how ``st.Page`` and ``st.page_link`` resolve them. The page files live in ``views/``,
not ``pages/``: Streamlit treats a ``pages/`` folder as its old automatic navigation,
and a page opened directly by URL would then skip this menu.
"""

from __future__ import annotations

from dataclasses import dataclass

# Set by the entry script on every run; pages run on their own (as in tests) have
# no navigation to link into, so the header leaves the menu out.
NAV_ENABLED_KEY = "dep_nav_enabled"


@dataclass(frozen=True)
class NavPage:
    path: str
    title: str


@dataclass(frozen=True)
class NavGroup:
    title: str
    pages: tuple[NavPage, ...]


# The header's title links home, so Home is not repeated in the menu.
HOME = NavPage("views/00_Home.py", "Home")

NAV_ITEMS: tuple[NavPage | NavGroup, ...] = (
    NavPage("views/01_Meetup_Events.py", "Events"),
    NavPage("views/07_Booking_Calendar.py", "Booking Calendar"),
    NavPage("views/06_Feedback.py", "Feedback"),
    NavPage("views/03_Insights.py", "Insights"),
    NavPage("views/09_Sponsor.py", "Sponsor"),
    NavPage("views/08_Admin.py", "Admin"),
)

# Pages merged into Insights. They stay registered so old links and bookmarks
# (/KPI_Overview, /Analytics, /Speakers) still open, showing the Insights page.
LEGACY_PAGES: tuple[NavPage, ...] = (
    NavPage("views/02_KPI_Overview.py", "KPI Overview"),
    NavPage("views/04_Analytics.py", "Analytics"),
    NavPage("views/05_Speakers.py", "Speakers"),
)


def all_pages() -> list[NavPage]:
    pages: list[NavPage] = [HOME]
    for item in NAV_ITEMS:
        pages.extend(item.pages if isinstance(item, NavGroup) else (item,))
    return pages + list(LEGACY_PAGES)
