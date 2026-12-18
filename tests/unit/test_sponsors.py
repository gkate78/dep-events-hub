import sqlite3

import pandas as pd
import pytest

from meetup_dashboard import bookings, sponsors

REQUEST = {
    "event_id": "300",
    "event_title": "DataMasters Episode 15",
    "event_datetime": "2027-01-16T19:00:00+08:00",
    "organisation": "Acme Data",
    "contact_name": "Juan Dela Cruz",
    "email": "juan@example.test",
    "offers": ["Food and drinks", "Venue"],
    "message": "We can host up to 60 people.",
    "requester_key": "key-1",
}


@pytest.fixture
def store(tmp_path):
    return str(tmp_path / "event_bookings.db")


def test_a_saved_request_loads_back_as_new(store):
    request_id = sponsors.save_sponsor_request(store, REQUEST)

    loaded = sponsors.load_sponsor_requests(store)

    assert request_id == 1
    row = loaded.iloc[0]
    assert row["organisation"] == "Acme Data"
    # Offers are stored in a fixed order, whatever order they were picked in.
    assert row["offers"] == "Venue; Food and drinks"
    assert row["status"] == "New"
    assert row["requester_key"] == "key-1"


def test_missing_store_loads_no_requests(store):
    assert sponsors.load_sponsor_requests(store).empty


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"organisation": "  "}, "organisation's name"),
        ({"contact_name": ""}, "contact name"),
        ({"email": "not-an-email"}, "valid email"),
        ({"offers": [], "message": ""}, "what you can offer"),
        ({"offers": ["Unknown perk"], "message": ""}, "what you can offer"),
        ({"message": "x" * 2001}, "message under 2000"),
    ],
)
def test_invalid_requests_are_refused(store, change, problem):
    record = {**REQUEST, **change}

    assert any(problem in message for message in sponsors.validate_request(record))
    with pytest.raises(ValueError):
        sponsors.save_sponsor_request(store, record)
    assert sponsors.load_sponsor_requests(store).empty


def test_a_message_alone_is_enough(store):
    sponsors.save_sponsor_request(store, {**REQUEST, "offers": []})

    assert sponsors.load_sponsor_requests(store).iloc[0]["offers"] == ""


def test_only_sqlite_stores_take_requests(tmp_path):
    with pytest.raises(sponsors.SponsorStorageError):
        sponsors.save_sponsor_request(str(tmp_path / "event_bookings.csv"), REQUEST)


def test_pending_count_is_per_account_and_only_new_requests(store):
    for _ in range(2):
        sponsors.save_sponsor_request(store, REQUEST)
    answered = sponsors.save_sponsor_request(store, REQUEST)
    sponsors.update_status(store, answered, "Contacted")
    sponsors.save_sponsor_request(store, {**REQUEST, "requester_key": "key-2"})

    loaded = sponsors.load_sponsor_requests(store)

    assert sponsors.pending_request_count(loaded, "key-1") == 2
    assert sponsors.pending_request_count(loaded, "key-2") == 1
    assert sponsors.pending_request_count(loaded, "") == 0


def test_status_updates_change_one_request_and_record_who(store):
    first = sponsors.save_sponsor_request(store, REQUEST)
    sponsors.save_sponsor_request(store, REQUEST)

    assert sponsors.update_status(store, first, "Accepted", updated_by="mod@example.test")
    # Setting the same status again is not a change.
    assert not sponsors.update_status(store, first, "Accepted")

    loaded = sponsors.load_sponsor_requests(store).set_index("id")
    assert loaded.loc[first, "status"] == "Accepted"
    assert loaded.loc[first, "updated_by"] == "mod@example.test"
    assert loaded.loc[first + 1, "status"] == "New"


def test_unknown_status_is_refused(store):
    request_id = sponsors.save_sponsor_request(store, REQUEST)

    with pytest.raises(ValueError):
        sponsors.update_status(store, request_id, "Maybe")


def test_saving_bookings_keeps_sponsor_requests(store):
    # Both live in the bookings database; rewriting the bookings table must not touch them.
    sponsors.save_sponsor_request(store, REQUEST)
    bookings.save_event_bookings(
        store,
        pd.DataFrame([{"requested_datetime": "2027-02-10T10:00:00Z", "speaker_name": "Ana Cruz"}]),
    )

    assert len(sponsors.load_sponsor_requests(store)) == 1
    assert len(bookings.load_event_bookings(store)) == 1
    with sqlite3.connect(store) as conn:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master")}
    assert {"event_bookings", "sponsor_requests"} <= tables
