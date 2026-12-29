from datetime import UTC, datetime, timedelta

import pytest
from pages_harness import event, page_text, run_page

from dep_events_hub import app as dashboard

ATTENDED = {"No. of Attendees": 30}


@pytest.fixture
def series_events(offline_dashboard):
    now = datetime.now(UTC)
    offline_dashboard(
        upcoming=[
            event("900", "Pipelines | DataMasters 2027 Episode 1", now + timedelta(days=12)),
            event("901", "RAG basics | AI Study Group", now + timedelta(days=5)),
        ],
        past=[
            event("100", "Viz | DataMasters Episode 22", now - timedelta(days=40), **ATTENDED),
            event("101", "PyData Global", now - timedelta(days=20), **ATTENDED),
            event("102", "DEP Open Track Demo Day", now - timedelta(days=10), **ATTENDED),
        ],
    )


def _links(at):
    return [
        (link.proto.label, link.proto.page, link.proto.query_string) for link in at.get("page_link")
    ]


def test_home_explains_the_hub_and_its_series(series_events):
    at = run_page("streamlit_app.py")

    text = page_text(at)
    assert "Every DEP event, in one place" in text
    assert "Why a hub?" in [header.value for header in at.subheader]
    # The dashboards moved to their own pages under Insights.
    assert "Community Pulse Score" not in text
    assert "Compact mobile view" not in [toggle.label for toggle in at.toggle]

    links = _links(at)
    assert ("View DataMasters events", "Meetup_Events", "series=datamasters") in links
    assert ("View AI Study Group events", "Meetup_Events", "series=ai-study-group") in links
    assert ("View Open Track events", "Meetup_Events", "series=open-track") in links
    assert ("Offer a talk", "Booking_Calendar", "") in links


def test_home_lists_the_next_events_soonest_first(series_events):
    at = run_page("streamlit_app.py")

    # "Up next" rows are the only lines linking an event after a bold date.
    rows = [md.value for md in at.markdown if md.value.startswith("**") and "<a href" in md.value]
    assert len(rows) == 2
    assert "RAG basics | AI Study Group" in rows[0]
    assert rows[0].endswith(" · AI Study Group · Online")
    assert "Pipelines | DataMasters 2027 Episode 1" in rows[1]


def test_home_says_when_nothing_is_scheduled(offline_dashboard):
    now = datetime.now(UTC)
    offline_dashboard(
        upcoming=[],
        past=[event("100", "Viz | DataMasters Episode 22", now - timedelta(days=40), **ATTENDED)],
    )

    at = run_page("streamlit_app.py")

    assert any("No upcoming events are posted yet" in info.value for info in at.info)


def test_events_page_opens_on_the_series_in_the_link(series_events):
    at = run_page("views/01_Events.py", query_params={"series": "datamasters"})

    assert at.selectbox(key="events_series").value == "DataMasters"
    upcoming_tab, past_tab = at.tabs[0], at.tabs[1]
    upcoming = "\n".join(md.value for md in upcoming_tab.markdown)
    past = "\n".join(md.value for md in past_tab.markdown)
    assert "DataMasters 2027 Episode 1" in upcoming
    assert "AI Study Group" not in upcoming
    assert "DataMasters Episode 22" in past
    assert "PyData Global" not in past
    assert at.selectbox(key="events_year_DataMasters").value == "All years"


@pytest.mark.parametrize(("online", "label"), [(True, "Online"), (False, "In-person")])
def test_up_next_shows_each_events_format(offline_dashboard, online, label):
    # Regression (moved from the old Insights "Next event" card): "Online?" is a
    # NumPy boolean in the DataFrame, so an ``is True`` check reported every
    # next event's format as "TBA".
    now = datetime.now(UTC)
    offline_dashboard(
        upcoming=[event("900", "Next Meetup", now + timedelta(days=14), **{"Online?": online})],
        past=[event("100", "Last Meetup", now - timedelta(days=30), **ATTENDED)],
    )

    at = run_page("streamlit_app.py")

    rows = [md.value for md in at.markdown if md.value.startswith("**") and "<a href" in md.value]
    assert len(rows) == 1
    assert rows[0].endswith(f" · {label}")


def test_home_leads_with_recent_highlights(series_events):
    at = run_page("streamlit_app.py")

    headers = [header.value for header in at.subheader]
    assert headers.index("Lately at DEP") < headers.index("Why a hub?")
    text = page_text(at)
    assert "RSVPs per event" in text
    assert "Biggest recent crowd" in text
    assert "DEP Open Track Demo Day" in text
    assert ("See all insights", "Insights", "") in _links(at)


def test_home_skips_highlights_without_past_events(offline_dashboard):
    offline_dashboard(upcoming=[], past=[])

    at = run_page("streamlit_app.py")

    assert not at.exception
    assert "Lately at DEP" not in [header.value for header in at.subheader]


def test_home_opens_from_saved_data_without_calling_meetup(offline_dashboard, monkeypatch):
    now = datetime.now(UTC)
    offline_dashboard(
        upcoming=[],
        past=[event("100", "Recent Meetup", now - timedelta(days=30), **{"No. of Attendees": 40})],
    )
    calls = []
    monkeypatch.setattr(dashboard.requests, "post", lambda *args, **kwargs: calls.append(args))

    at = run_page("streamlit_app.py")

    assert calls == []
    assert f"Data source: {dashboard.SAVED_SOURCE}" in " ".join(c.value for c in at.caption)
    assert "live Meetup API is unavailable" not in " ".join(w.value for w in at.warning)
