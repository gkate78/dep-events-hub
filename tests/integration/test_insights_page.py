from datetime import UTC, datetime, timedelta

import pytest
from pages_harness import event, page_text, run_page


def _past(event_id, title, days_ago, attendees, **extra):
    when = datetime.now(UTC) - timedelta(days=days_ago)
    return event(event_id, title, when, **{"No. of Attendees": attendees, **extra})


@pytest.fixture
def two_years(offline_dashboard):
    offline_dashboard(
        upcoming=[],
        past=[
            # DataMasters: 3 episodes a year, attendance halves.
            _past("1", "A | DataMasters Episode 1", 500, 40),
            _past("2", "B | DataMasters Episode 2", 450, 44),
            _past("3", "C | DataMasters Episode 3", 400, 42),
            _past("4", "D | DataMasters Episode 4", 120, 20),
            _past("5", "E | DataMasters Episode 5", 90, 22),
            _past("6", "F | DataMasters Episode 6", 60, 21),
            # AI Study Group: only last year.
            _past("7", "AI Study Group: RAG", 420, 35),
            # A one-off talk, the biggest event.
            _past("8", "PyData Global", 30, 150, Speakers="Ana Cruz"),
            _past("9", "Kafka for Beginners", 600, 90, Speakers="Ben Reyes"),
        ],
    )


@pytest.mark.parametrize("page", ["views/03_Insights.py", "views/02_KPI_Overview.py"])
def test_insights_page_answers_its_questions(two_years, page):
    # /KPI_Overview, /Analytics and /Speakers now open the Insights page.
    at = run_page(page)

    headers = [header.value for header in at.subheader]
    for question in (
        "How are we trending?",
        "Which series are growing or fading?",
        "What draws a crowd?",
        "Who's speaking?",
        "What do attendees think?",
        "Speaker directory",
    ):
        assert question in headers
    text = page_text(at)
    assert "Community Pulse Score" not in text
    assert "DataMasters RSVPs are down 50% (median 21, was 42)." in text
    # Meetup's counts are RSVPs, and the page says so.
    assert "Numbers are Meetup RSVPs" in text
    assert "attendance" not in text.lower()
    assert [metric.label for metric in at.metric][:3] == ["Events", "Median RSVPs", "Total RSVPs"]
    assert "No AI Study Group sessions in the last 6 months." in text
    assert "No ratings yet." in "\n".join(info.value for info in at.info)


def test_insights_period_picker_changes_the_comparison(two_years):
    at = run_page("views/03_Insights.py")
    assert "in the last 12 months" in page_text(at)

    at.segmented_control(key="insights_window").set_value("Last 6 months").run()

    assert not at.exception, [item.value for item in at.exception]
    assert "in the last 6 months" in page_text(at)


def test_insights_page_with_no_past_events(offline_dashboard):
    offline_dashboard(upcoming=[], past=[])

    at = run_page("views/03_Insights.py")

    assert any("No past events yet" in info.value for info in at.info)


def test_insights_charts_recorded_membership(two_years):
    from meetup_dashboard import app as dashboard

    # Several days in one month count as that month's last value.
    dashboard.record_member_count(dashboard.SNAPSHOT_PATH, 6320, "2026-11-10T01:00:00+00:00")
    dashboard.record_member_count(dashboard.SNAPSHOT_PATH, 6346, "2026-11-30T01:00:00+00:00")
    dashboard.record_member_count(dashboard.SNAPSHOT_PATH, 6371, "2026-12-16T01:00:00+00:00")

    at = run_page("views/03_Insights.py")

    assert "6,371 members in December 2026, up 25 from November 2026." in page_text(at)
    assert "**Meetup members by month**" in page_text(at)


def test_insights_shows_estimated_months_before_recorded_ones(two_years):
    from meetup_dashboard import app as dashboard
    from meetup_dashboard import member_estimates

    with open(member_estimates.ESTIMATES_PATH, "w", encoding="utf-8") as f:
        f.write("day,member_count\n2026-09-30,6134\n2026-10-31,6180\n2026-11-30,6337\n")
    dashboard.record_member_count(dashboard.SNAPSHOT_PATH, 6371, "2026-12-16T01:00:00+00:00")

    at = run_page("views/03_Insights.py")

    text = page_text(at)
    assert "6,371 members in December 2026, up 34 from November 2026." in text
    assert "Up 237 since September 2026." in text
    assert "Light bars are estimated from when current members joined" in text


def test_insights_explains_membership_before_any_is_recorded(two_years):
    at = run_page("views/03_Insights.py")

    assert "monthly growth appears here once two months are recorded" in page_text(at)


def test_speaker_directory_ranks_recent_speakers(two_years):
    at = run_page("views/03_Insights.py")

    text = page_text(at)
    assert "Top speakers, last 12 months" in text
    # Ben spoke 600 days ago, so only Ana makes the recent cards...
    cards = [md.value for md in at.markdown if 'class="leader-card"' in md.value]
    assert len(cards) == 1 and "Ana Cruz" in cards[0]
    # ...and the dropdown lists the latest talk first.
    assert at.selectbox(key="speaker_event_selector").options == ["Ana Cruz", "Ben Reyes"]


def test_speaker_cards_follow_the_period_picker(two_years):
    at = run_page("views/03_Insights.py")

    at.segmented_control(key="insights_window").set_value("Last 6 months").run()

    assert "Top speakers, last 6 months" in page_text(at)
