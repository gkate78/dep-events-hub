"""The header logo and the footer's "Data Engineering Pilipinas" link to the DEP website."""

from datetime import UTC, datetime, timedelta

import pytest
from pages_harness import event, run_page

DEP_LINK = 'href="https://dataengineering.ph/" target="_blank" rel="noopener noreferrer"'


@pytest.fixture
def site(offline_dashboard):
    past = event("100", "Recent Meetup", datetime.now(UTC) - timedelta(days=30))
    offline_dashboard(upcoming=[], past=[past])


def html_blocks(at) -> list[str]:
    return [md.value for md in at.markdown]


@pytest.mark.parametrize("page", ["meetup.py", "views/01_Meetup_Events.py"])
def test_header_logo_links_to_the_dep_website(site, page):
    logos = [html for html in html_blocks(run_page(page)) if 'class="header-logo"' in html]

    assert len(logos) == 1
    assert logos[0].startswith(f'<a {DEP_LINK} class="header-logo-link">')
    assert 'alt="Data Engineering Pilipinas website (opens in a new tab)"' in logos[0]


@pytest.mark.parametrize("page", ["meetup.py", "views/01_Meetup_Events.py"])
def test_footer_names_dep_with_a_link_to_its_website(site, page):
    footers = [html for html in html_blocks(run_page(page)) if 'class="footer-text"' in html]

    assert len(footers) == 1
    assert f"<a {DEP_LINK}>Data Engineering Pilipinas</a> Community." in footers[0]
