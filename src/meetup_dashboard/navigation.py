"""Site navigation shared by the entry script and the header menu.

Paths are relative to the repository root, the entry script's directory, which is
how ``st.Page`` and ``st.page_link`` resolve them.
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
HOME = NavPage("pages/00_Home.py", "Home")

NAV_ITEMS: tuple[NavPage | NavGroup, ...] = (
    NavPage("pages/01_Meetup_Events.py", "Events"),
    NavPage("pages/07_Booking_Calendar.py", "Booking Calendar"),
    NavPage("pages/06_Feedback.py", "Feedback"),
    NavGroup(
        "Insights",
        (
            NavPage("pages/02_KPI_Overview.py", "KPI Overview"),
            NavPage("pages/03_Insights.py", "Insights"),
            NavPage("pages/04_Analytics.py", "Analytics"),
            NavPage("pages/05_Speakers.py", "Speakers"),
        ),
    ),
    NavPage("pages/08_Admin.py", "Admin"),
)


def all_pages() -> list[NavPage]:
    pages: list[NavPage] = [HOME]
    for item in NAV_ITEMS:
        pages.extend(item.pages if isinstance(item, NavGroup) else (item,))
    return pages
