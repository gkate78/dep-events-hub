import sqlite3
import threading

import pandas as pd
import pytest

from meetup_dashboard.feedback import (
    FeedbackStorageError,
    SaveResult,
    ensure_feedback_schema,
    load_feedback,
    rated_event_ids,
    rater_key,
    save_feedback,
)

GOOGLE = "https://accounts.google.com"


def signed_in(sub="1001", iss=GOOGLE, **extra):
    return {"is_logged_in": True, "iss": iss, "sub": sub, **extra}


def rating(event_id="evt-1", rater="rater-a", stars=4, **extra):
    return {
        "event_id": event_id,
        "event_title": "DEP Meetup",
        "rating": stars,
        "comment": "  Great session  ",
        "submitted_at": "2026-05-21T00:00:00+00:00",
        "rater_key": rater,
        **extra,
    }


def test_rater_key_is_stable_and_does_not_contain_the_email():
    user = signed_in(email="ana@example.test")
    key = rater_key(user)
    assert key == rater_key(signed_in(email="new-address@example.test"))
    assert key != rater_key(signed_in(sub="1002"))
    assert key != rater_key(signed_in(iss="https://other.example"))
    assert "ana" not in key and len(key) == 64


def test_rater_key_requires_a_signed_in_user_with_issuer_and_subject():
    assert rater_key({"is_logged_in": False, "iss": GOOGLE, "sub": "1001"}) is None
    assert rater_key({"is_logged_in": True, "iss": GOOGLE}) is None
    assert rater_key({"is_logged_in": True, "sub": "1001"}) is None
    assert rater_key({}) is None


def test_feedback_roundtrip(tmp_path):
    path = str(tmp_path / "feedback.db")
    assert save_feedback(path, rating()) is SaveResult.SAVED

    feedback = load_feedback(path)
    assert len(feedback) == 1
    row = feedback.iloc[0]
    assert (row["event_id"], row["event_title"], float(row["rating"])) == ("evt-1", "DEP Meetup", 4)
    assert row["comment"] == "Great session"
    assert row["submitted_at"] == "2026-05-21T00:00:00+00:00"
    assert row["rater_key"] == "rater-a"


def test_one_rating_per_person_per_event(tmp_path):
    path = str(tmp_path / "feedback.db")
    assert save_feedback(path, rating()) is SaveResult.SAVED
    assert save_feedback(path, rating(stars=1)) is SaveResult.ALREADY_RATED
    assert save_feedback(path, rating(rater="rater-b")) is SaveResult.SAVED
    assert save_feedback(path, rating(event_id="evt-2")) is SaveResult.SAVED

    feedback = load_feedback(path)
    assert len(feedback) == 3
    first = feedback[(feedback["event_id"] == "evt-1") & (feedback["rater_key"] == "rater-a")]
    assert first["rating"].tolist() == [4]


def test_concurrent_duplicate_ratings_store_one_row(tmp_path):
    path = str(tmp_path / "feedback.db")
    ensure_feedback_schema(path)
    barrier = threading.Barrier(4)
    results = []

    def submit():
        barrier.wait()
        results.append(save_feedback(path, rating()))

    threads = [threading.Thread(target=submit) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(result.value for result in results) == ["already_rated"] * 3 + ["saved"]
    assert len(load_feedback(path)) == 1


def test_legacy_table_is_migrated_and_keeps_anonymous_rows(tmp_path):
    path = str(tmp_path / "feedback.db")
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE feedback (event_id TEXT, event_title TEXT, rating REAL, "
            "comment TEXT, submitted_at TEXT)"
        )
        conn.executemany(
            "INSERT INTO feedback VALUES (?, ?, ?, ?, ?)",
            [("evt-1", "DEP Meetup", 5, "", "2026-01-01"), ("evt-1", "DEP Meetup", 3, "", "x")],
        )

    assert save_feedback(path, rating()) is SaveResult.SAVED

    feedback = load_feedback(path)
    assert len(feedback) == 3
    assert feedback["rater_key"].isna().sum() == 2
    with sqlite3.connect(path) as conn:
        indexes = [row[1] for row in conn.execute("PRAGMA index_list(feedback)")]
    assert "feedback_one_rating_per_rater" in indexes


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"rating": 0}, "between 1 and 5"),
        ({"rating": 6}, "between 1 and 5"),
        ({"rating": 4.5}, "whole number"),
        ({"rating": True}, "whole number"),
        ({"rater_key": ""}, "rater_key"),
        ({"event_id": " "}, "event_id"),
    ],
)
def test_save_feedback_rejects_invalid_records(tmp_path, changes, message):
    path = tmp_path / "feedback.db"
    with pytest.raises(ValueError, match=message):
        save_feedback(str(path), {**rating(), **changes})
    assert not path.exists()


def test_save_feedback_refuses_stores_that_cannot_enforce_uniqueness(tmp_path):
    path = tmp_path / "feedback.csv"
    with pytest.raises(FeedbackStorageError, match="SQLite"):
        save_feedback(str(path), rating())
    assert not path.exists()


def test_legacy_csv_feedback_still_loads(tmp_path):
    path = tmp_path / "feedback.csv"
    path.write_text(
        "event_id,event_title,rating,comment,submitted_at\n 7 ,Old Meetup,5,Nice,2025-01-01\n"
    )
    feedback = load_feedback(str(path))
    assert feedback["event_id"].tolist() == ["7"]
    assert feedback["rater_key"].isna().all()


def test_load_feedback_missing_store_returns_no_rows(tmp_path):
    assert load_feedback(str(tmp_path / "absent.db")).empty


def test_rated_event_ids_lists_only_that_raters_events():
    feedback = pd.DataFrame(
        {"event_id": ["1", "2", "3"], "rater_key": ["rater-a", "rater-b", "rater-a"]}
    )
    assert rated_event_ids(feedback, "rater-a") == {"1", "3"}
    assert rated_event_ids(feedback, None) == set()
    assert rated_event_ids(pd.DataFrame(), "rater-a") == set()
