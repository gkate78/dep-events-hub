"""Visitors never see raw error text; the server log keeps it."""

import logging

import pytest
import requests
from pages_harness import page_text, run_page
from streamlit.testing.v1 import AppTest

from dep_events_hub import app as dashboard

SECRET = "internal-host.example.test"


class HttpError:
    status_code = 500
    headers: dict[str, str] = {}

    def raise_for_status(self):
        raise requests.exceptions.HTTPError(f"500 for url: https://{SECRET}", response=self)


class GraphqlError:
    def raise_for_status(self):
        pass

    def json(self):
        return {"errors": [{"message": SECRET}], "data": None}


def no_connection(*args, **kwargs):
    raise requests.exceptions.ConnectionError(f"Max retries exceeded: {SECRET}")


@pytest.mark.parametrize(
    "post",
    [no_connection, lambda *a, **k: HttpError(), lambda *a, **k: GraphqlError()],
    ids=["connection", "http", "graphql"],
)
def test_a_failed_first_load_shows_a_plain_message(offline_dashboard, monkeypatch, caplog, post):
    monkeypatch.setattr(dashboard.requests, "post", post)

    with caplog.at_level(logging.WARNING):
        at = run_page("streamlit_app.py")

    assert any("Event data can't be loaded right now" in e.value for e in at.error)
    assert SECRET not in page_text(at)
    assert "MEETUP_TOKEN" not in page_text(at)
    assert SECRET in caplog.text


def test_a_crash_does_not_show_its_details():
    def crash():
        raise ValueError("internal-host.example.test")

    at = AppTest.from_function(crash).run()

    assert len(at.exception) == 1
    shown = at.exception[0]
    assert SECRET not in shown.message
    assert "ValueError" not in str(shown.proto.type)
    assert not shown.proto.stack_trace
