"""The app learns the browser's width from ?vw= and remembers it for the visit."""

from datetime import UTC, datetime, timedelta

import pytest
from pages_harness import ROOT_DIR, event
from streamlit.testing.v1 import AppTest

from meetup_dashboard import app as dashboard

EVENTS_PAGE = "views/01_Meetup_Events.py"


@pytest.fixture
def events(offline_dashboard, monkeypatch):
    past = event("100", "Recent Meetup", datetime.now(UTC) - timedelta(days=30))
    offline_dashboard(upcoming=[], past=[past])
    # Record the probe instead of rendering it: AppTest runs no JavaScript.
    probes.clear()
    monkeypatch.setattr(dashboard.components, "html", lambda body, **kwargs: probes.append(body))


probes: list[str] = []


def run(query_params=None, session_state=None) -> AppTest:
    at = AppTest.from_file(str(ROOT_DIR / EVENTS_PAGE), default_timeout=60)
    for key, value in (query_params or {}).items():
        at.query_params[key] = value
    for key, value in (session_state or {}).items():
        at.session_state[key] = value
    at.run()
    assert not at.exception, [item.value for item in at.exception]
    return at


def compact_view(at: AppTest) -> bool:
    return at.toggle(key="compact_view").value


def probe_rendered(at: AppTest) -> bool:
    return dashboard._VIEWPORT_PROBE in probes


def test_phone_width_turns_on_compact_view_and_is_remembered(events):
    at = run({"vw": "390"})

    assert compact_view(at) is True
    assert at.session_state[dashboard.VIEWPORT_STATE_KEY] == 390
    assert not probe_rendered(at)


def test_desktop_width_keeps_the_full_tables(events):
    at = run({"vw": "1366"})

    assert compact_view(at) is False


def test_remembered_width_is_used_after_switching_pages(events):
    # Switching pages drops ?vw=, so the width saved earlier in the visit is
    # used instead of probing (and reloading) again.
    at = run(session_state={dashboard.VIEWPORT_STATE_KEY: 390})

    assert compact_view(at) is True
    assert not probe_rendered(at)


@pytest.mark.parametrize("raw", [None, "", "abc", "0", "-5"])
def test_unknown_width_probes_the_browser_and_assumes_desktop(events, raw):
    at = run({"vw": raw} if raw is not None else None)

    assert probe_rendered(at)
    assert compact_view(at) is False
    assert dashboard.VIEWPORT_STATE_KEY not in at.session_state


def test_probe_measures_and_reloads_the_parent_page():
    probe = dashboard._VIEWPORT_PROBE

    # It must act on the real page, not on the component's own iframe.
    assert "window.parent" in probe
    assert "page.document.head.appendChild" in probe
    assert "window.innerWidth" in probe
    assert "window.location.replace" in probe
