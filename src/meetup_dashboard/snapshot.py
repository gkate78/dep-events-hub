#!/usr/bin/env python3
"""Fetch dashboard data and persist snapshot using the app's logic.

Run it daily on the production host (in production, a Dokploy schedule inside
the app container), so the snapshot and member-count history are written to
the mounted SQLite files. It saves a snapshot via the configured
`SNAPSHOT_BACKEND`, and with a SQLite `SNAPSHOT_PATH` it also records the day's
member count.

Exits with status 1 when the live Meetup API could not be read, so the
scheduler shows the run as failed instead of silently reusing old data.
"""

import logging
import sys

from .app import URLNAME, get_dashboard_data

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("fetch_snapshot")

LIVE_SOURCE = "Live API"


def main() -> int:
    logger.info("Starting snapshot fetch for %s", URLNAME)
    try:
        dashboard = get_dashboard_data(URLNAME)
    except Exception as e:
        logger.exception("Snapshot fetch failed: %s", e)
        return 1

    source = dashboard.get("source")
    if source != LIVE_SOURCE:
        logger.error(
            "Snapshot not refreshed: the live Meetup API was unavailable (source=%s).",
            source,
        )
        return 1

    logger.info(
        "Snapshot fetch complete. source=%s saved_at=%s members=%s past=%s upcoming=%s",
        source,
        dashboard.get("saved_at"),
        dashboard.get("member_count"),
        len(dashboard.get("df_past", [])),
        len(dashboard.get("df_up", [])),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
