"""Phones get compact view from the request headers, with no reload to measure the screen."""

from datetime import UTC, datetime, timedelta

import pytest
from pages_harness import ROOT_DIR, event
from streamlit.testing.v1 import AppTest

from meetup_dashboard import app as dashboard

EVENTS_PAGE = "views/01_Meetup_Events.py"

IPHONE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"
)
ANDROID_CHROME = (
    "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"
)
DESKTOP_CHROME = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
IPAD = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.1 Safari/605.1.15"
)
ANDROID_TABLET = (
    "Mozilla/5.0 (Linux; Android 13; SM-X700) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


@pytest.mark.parametrize(
    ("headers", "mobile"),
    [
        ({"User-Agent": IPHONE}, True),
        ({"User-Agent": ANDROID_CHROME}, True),
        ({"User-Agent": ANDROID_CHROME, "Sec-CH-UA-Mobile": "?1"}, True),
        ({"User-Agent": DESKTOP_CHROME, "Sec-CH-UA-Mobile": "?0"}, False),
        # The client hint wins over the User-Agent, e.g. "request desktop site".
        ({"User-Agent": ANDROID_CHROME, "Sec-CH-UA-Mobile": "?0"}, False),
        ({"User-Agent": DESKTOP_CHROME}, False),
        ({"User-Agent": IPAD}, False),
        ({"User-Agent": ANDROID_TABLET}, False),
        ({"Sec-CH-UA-Mobile": "unexpected"}, False),
        ({}, False),
    ],
)
def test_is_mobile_client(headers, mobile):
    assert dashboard.is_mobile_client(headers) is mobile


html_calls: list[str] = []


@pytest.fixture
def events(offline_dashboard, monkeypatch):
    past = event("100", "Recent Meetup", datetime.now(UTC) - timedelta(days=30))
    offline_dashboard(upcoming=[], past=[past])
    html_calls.clear()
    monkeypatch.setattr(
        dashboard.components, "html", lambda body, **kwargs: html_calls.append(body)
    )

    def use_headers(headers):
        monkeypatch.setattr(dashboard, "_request_headers", lambda: headers)

    return use_headers


def run_events_page() -> AppTest:
    at = AppTest.from_file(str(ROOT_DIR / EVENTS_PAGE), default_timeout=60)
    at.run()
    assert not at.exception, [item.value for item in at.exception]
    return at


def compact_view(at: AppTest) -> bool:
    return at.toggle(key="compact_view").value


def test_a_phone_opens_events_in_compact_view(events):
    events({"User-Agent": IPHONE})

    assert compact_view(run_events_page()) is True


def test_a_desktop_opens_events_with_the_full_tables(events):
    events({"User-Agent": DESKTOP_CHROME})

    assert compact_view(run_events_page()) is False


def test_the_page_never_reloads_itself_to_measure_the_screen(events):
    events({})

    at = run_events_page()

    assert compact_view(at) is False
    assert not [body for body in html_calls if "location.replace" in body]
    assert "vw" not in at.query_params
