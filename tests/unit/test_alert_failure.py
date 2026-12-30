"""Failed scheduled jobs reach Discord, without leaking the webhook address."""

import importlib.util
import io
import json
import urllib.error
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "alert_failure.py"
spec = importlib.util.spec_from_file_location("alert_failure", SCRIPT)
alert_failure = importlib.util.module_from_spec(spec)
spec.loader.exec_module(alert_failure)

WEBHOOK = "https://discord.com/api/webhooks/123/not-a-real-token"


@pytest.fixture
def discord(monkeypatch):
    """Record requests instead of sending them."""
    sent = []

    def urlopen(request, timeout):
        sent.append(request)
        return io.BytesIO()

    monkeypatch.setenv("DISCORD_WEBHOOK_URL", WEBHOOK)
    monkeypatch.setattr(alert_failure.urllib.request, "urlopen", urlopen)
    return sent


def test_a_failed_job_is_named_and_the_run_still_fails(discord):
    assert alert_failure.main(["Daily", "backup"]) == 1

    assert discord[0].full_url == WEBHOOK
    assert "**Daily backup** failed" in json.loads(discord[0].data)["content"]
    assert "Python-urllib" not in discord[0].get_header("User-agent")


def test_the_setup_check_succeeds_when_the_message_is_sent(discord):
    assert alert_failure.main(["--test"]) == 0
    assert "Test" in json.loads(discord[0].data)["content"]


@pytest.mark.parametrize(
    "url", ["", "http://127.0.0.1/hook", "https://example.test/api/webhooks/1"]
)
def test_nothing_is_sent_without_a_discord_address(discord, monkeypatch, capsys, url):
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", url)

    assert alert_failure.main(["--test"]) == 1

    assert discord == []
    assert "Discord alert not sent" in capsys.readouterr().out


def test_a_refused_message_does_not_print_the_address(discord, monkeypatch, capsys):
    def refuse(request, timeout):
        raise urllib.error.HTTPError(WEBHOOK, 404, WEBHOOK, None, None)

    monkeypatch.setattr(alert_failure.urllib.request, "urlopen", refuse)

    assert alert_failure.main(["Daily refresh"]) == 1

    output = capsys.readouterr().out
    assert "404" in output
    assert "not-a-real-token" not in output
