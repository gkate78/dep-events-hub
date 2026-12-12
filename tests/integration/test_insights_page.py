from datetime import UTC, datetime, timedelta

import pytest
from pages_harness import event, run_page


@pytest.mark.parametrize(("online", "label"), [(True, "Online"), (False, "In-person")])
def test_next_event_shows_its_format(offline_dashboard, online, label):
    # Regression: the "Online?" value is a NumPy boolean in the DataFrame, so
    # an ``is True`` check reported every next event as "TBA".
    now = datetime.now(UTC)
    upcoming = event("900", "Next Meetup", now + timedelta(days=14), **{"Online?": online})
    past = event("100", "Last Meetup", now - timedelta(days=30), **{"No. of Attendees": 30})
    offline_dashboard(upcoming=[upcoming], past=[past])

    at = run_page("pages/03_Insights.py")

    next_event = [s.value for s in at.success if s.value.startswith("Next event:")]
    assert len(next_event) == 1
    assert f"**{label}**" in next_event[0]
    assert "TBA" not in next_event[0]
