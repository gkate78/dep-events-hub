from datetime import UTC, datetime, timedelta

from pages_harness import event, run_page

EVENTS_PAGE = "views/01_Meetup_Events.py"


def opening_tab(at) -> str:
    """Label of the tab the Events page opens on."""
    stack = list(at.main.children.values())
    while stack:
        node = stack.pop()
        proto = getattr(node, "proto", None)
        fields = getattr(getattr(proto, "DESCRIPTOR", None), "fields_by_name", {})
        if "tab_container" in fields and proto.HasField("tab_container"):
            return at.tabs[proto.tab_container.default_tab_index].label
        stack.extend(getattr(node, "children", {}).values())
    raise AssertionError("no tabs on the page")


def test_upcoming_tab_lists_events_in_a_later_year(offline_dashboard):
    # Regression: the archive's year filter (defaulting to the latest past
    # year) was also applied to upcoming events, hiding next year's events.
    now = datetime.now(UTC)
    next_year_event = event(
        "900", "Next Year Meetup", datetime(now.year + 1, 1, 20, 11, tzinfo=UTC)
    )
    past_event = event("100", "Recent Meetup", now - timedelta(days=60), **{"No. of Attendees": 40})
    offline_dashboard(upcoming=[next_year_event], past=[past_event])

    at = run_page("views/01_Meetup_Events.py")

    upcoming_tab, past_tab = at.tabs[0], at.tabs[1]
    assert any("Next Year Meetup" in md.value for md in upcoming_tab.markdown)
    assert any("Recent Meetup" in md.value for md in past_tab.markdown)
    assert not any("No upcoming events" in info.value for info in at.info)
    assert opening_tab(at) == "Upcoming Events"
    # Meetup's attendee count is the RSVP count, so the table says RSVPs.
    assert any("<th>RSVPs</th>" in md.value for md in past_tab.markdown)
    assert not any("No. of Attendees" in md.value for md in at.markdown)
    # The compact table toggle shows only here, the one page it changes.
    assert "Compact mobile view" in [toggle.label for toggle in at.toggle]


def test_past_tab_year_filter_defaults_to_latest_past_year(offline_dashboard):
    now = datetime.now(UTC)
    attended = {"No. of Attendees": 25}
    older = event("101", "Older Meetup", datetime(now.year - 2, 6, 1, 11, tzinfo=UTC), **attended)
    latest = event("102", "Latest Meetup", now - timedelta(days=30), **attended)
    offline_dashboard(upcoming=[], past=[older, latest])

    at = run_page("views/01_Meetup_Events.py")

    year_filter = at.selectbox(key="events_year_All series")
    assert year_filter.label == "Filter year"
    assert year_filter.value == (now - timedelta(days=30)).year
    assert not any("Older Meetup" in md.value for md in at.tabs[1].markdown)


def test_with_no_upcoming_events_the_page_opens_on_past_events(offline_dashboard):
    now = datetime.now(UTC)
    past = event("100", "Recent Meetup", now - timedelta(days=30), **{"No. of Attendees": 40})
    offline_dashboard(upcoming=[], past=[past])

    at = run_page(EVENTS_PAGE)

    assert opening_tab(at) == "Past Events"
    assert any("Recent Meetup" in md.value for md in at.tabs[1].markdown)
    assert any(
        "No upcoming events are posted yet. See the Past Events tab" in info.value
        for info in at.tabs[0].info
    )


def test_a_series_with_nothing_upcoming_opens_on_its_past_events(offline_dashboard):
    now = datetime.now(UTC)
    offline_dashboard(
        upcoming=[event("900", "DataMasters Episode 20", now + timedelta(days=14))],
        past=[event("100", "AI Study Group Session 5", now - timedelta(days=30))],
    )

    assert opening_tab(run_page(EVENTS_PAGE)) == "Upcoming Events"
    assert opening_tab(run_page(EVENTS_PAGE, {"series": "ai-study-group"})) == "Past Events"
