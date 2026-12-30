#!/usr/bin/env python3
"""Tell a Discord channel that a scheduled job failed.

Dokploy sends no notification when a schedule fails, so add this to its command:

    cd /app && python fetch_snapshot.py || python alert_failure.py Daily refresh

It exits with status 1 after sending, so the run still shows as failed. Check the
setup with ``python alert_failure.py --test``. Uses only the standard library, so
it also works when the app or its packages are what broke.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request

WEBHOOK_PREFIXES = (
    "https://discord.com/api/webhooks/",
    "https://discordapp.com/api/webhooks/",
)


def send(message: str) -> bool:
    """Post to the channel. The webhook address is a secret, so it is never printed."""
    url = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    if not url:
        print("Discord alert not sent: DISCORD_WEBHOOK_URL is not set.")
        return False
    if not url.startswith(WEBHOOK_PREFIXES):
        print("Discord alert not sent: DISCORD_WEBHOOK_URL is not a Discord webhook address.")
        return False
    request = urllib.request.Request(
        url,
        data=json.dumps({"content": message, "allowed_mentions": {"parse": []}}).encode(),
        # Discord refuses Python's default User-Agent.
        headers={"Content-Type": "application/json", "User-Agent": "dep-events-hub-alerts/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=15):
            pass
    except (OSError, ValueError) as error:
        status = getattr(error, "code", "")
        print(f"Discord alert not sent: {type(error).__name__} {status}".rstrip())
        return False
    print("Discord alert sent.")
    return True


def main(args: list[str]) -> int:
    if args == ["--test"]:
        sent = send("✅ Test from DEP Events Hub: failure alerts can reach this channel.")
        return 0 if sent else 1
    job = " ".join(args) or "A scheduled job"
    send(
        f"❌ **{job}** failed on DEP Events Hub. "
        "Open the app's Schedules in Dokploy and view the latest run for the reason."
    )
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
