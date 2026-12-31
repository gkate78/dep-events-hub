# 02 · Architecture and pipeline

## Big picture

**Analytics pipeline:** from Meetup to the Home, Events and Insights pages.

```mermaid
flowchart LR
    M[Meetup<br/>GraphQL API] --> F[gql_request<br/>retries + backoff]
    J[fetch_snapshot.py<br/>daily 06:00 Manila] --> F
    F --> S[(Snapshot DB<br/>events +<br/>member_counts)]
    S --> T1[Speaker parsing<br/>+ reviewed aliases]
    A[(speaker_overrides.db)] --> T1
    T1 --> T2[Series rules]
    T2 --> T3[insights.py<br/>windows, medians,<br/>takeaways]
    X[Member export<br/>monthly totals] --> T3
    T3 --> P1[Home · Events<br/>· Insights]
```

Pages read the saved snapshot, never the API directly, so they open without waiting for Meetup. A visit starts a refresh on a background thread when one is due: the first visit after a start, or a snapshot older than `DATA_TTL_SECONDS`.

**Community workflows:** sign-in, the forms, moderation, email and backups.

```mermaid
flowchart LR
    G[Google sign-in<br/>OIDC] --> P2[Booking · Feedback<br/>· Sponsor]
    G --> P3[Admin<br/>moderators only]
    P2 --> D1[(feedback.db)]
    P2 --> D2[(event_bookings.db<br/>bookings + sponsors)]
    P3 --> D2
    P3 --> D3[(speaker_overrides.db)]
    P2 --> E[Email<br/>Gmail SMTP or Mailjet]
    P3 --> E
    D1 & D2 & D3 --> B[backup_runtime_data.py<br/>all 4 DBs incl. snapshot,<br/>checksummed, optional S3]
```

Everything runs in one Docker container on Dokploy. The four SQLite files are bind-mounted from the host, so they survive deploys.

It is a **medallion pipeline at small scale**: raw data is kept as it arrived, cleaned in one layer, and shaped for analysis in the next, so each step can be fixed and re-run on its own.

| Layer | Purpose | Here |
|---|---|---|
| Bronze (raw) | Keep the source as it arrived | Meetup GraphQL responses, saved as they are into the snapshot DB |
| Silver (clean) | Correct types, clean values | `normalize_speaker_column`, speaker overrides, alias resolution, Manila timezone, numeric RSVPs (missing stays missing) |
| Gold (mart) | Ready for analysis without further joins | `insights.prepare_events` adds `series`, `when` and `attendance`, so every chart is one filter and one group-by away |
| BI | Answer questions | Streamlit pages with Plotly charts and computed takeaways |

## Tools and what each one does

| Concern | Tool | Role | Why this one (details in [03](03_DESIGN_DECISIONS.md)) |
|---|---|---|---|
| Ingestion | `requests` + GraphQL | Fetch events and members, paginate past events | Meetup's only supported API; one query returns exactly the fields needed |
| Transformation | pandas | Cleaning, grouping, windows, medians | Data is small (hundreds of rows); in-memory is instant and easy to test |
| Storage | SQLite | Snapshot, member history, ratings, bookings, sponsors, aliases | One file per database, constraints, transactions, safe online backups, no server to run |
| App and BI | Streamlit + Plotly | Pages, forms, charts, sign-in | One language from data to UI; built-in OIDC sign-in |
| Auth | Streamlit `st.login` (Google OIDC) | Sign-in for rating, booking, sponsoring, moderating | No passwords to store; verified email for moderators |
| Email | SMTP (Gmail app password) or Mailjet | Booking and sponsor notifications | Free to start; switching provider is configuration only |
| Packaging | Docker | One image for local, CI-like checks and production | Same Python 3.11 everywhere |
| Hosting | Dokploy | Build from GitHub `main`, bind-mount databases, run the daily schedule | Self-hosted, persistent files, scheduled jobs in the app container |
| Quality | GitHub Actions: ruff, black, mypy, pytest | Gate every push and PR | Catches style, type and behaviour regressions before merge |
| Browser checks | Playwright (headless Chromium) | Verify real-browser behaviour that unit tests can't see | Found bugs AppTest missed (see [05](05_CHALLENGES_AND_LEARNINGS.md)) |

## Code layout

```text
streamlit_app.py               # Entry point: registers pages with st.navigation
views/00_Home.py … 06_Admin.py  # One thin file per page, in menu order
views/90_… to 92_…             # Old URLs, open Insights
fetch_snapshot.py              # Daily job: refresh snapshot + record member count (exit 1 on API or quality failure)
backup_runtime_data.py         # create / restore checksummed backups
alert_failure.py               # Discord alert when a scheduled job fails
docker-entrypoint.sh           # Container start: hand over the databases, then drop root
src/dep_events_hub/
  app.py            # Data loading, page rendering, forms
  data_quality.py   # Checks a fetch before it replaces the snapshot
  insights.py       # Pure analytics: windows, comparisons, statuses, takeaways
  metrics.py        # Speaker parsing, aliases, leaderboard
  series.py         # Title rules that assign each event to a series
  feedback.py       # One rating per person per event (DB-enforced)
  bookings.py       # Booking storage, conflict detection, pending limits
  sponsors.py       # Sponsor requests, validation, statuses
  notifications.py  # Email messages and SMTP / Mailjet delivery
  member_estimates.py  # Monthly totals from the member export
  navigation.py, moderators.py, recovery.py, snapshot.py
tests/unit/         # 140 test functions on the pure modules
tests/integration/  # 66 page tests running real pages with streamlit.testing AppTest
```

Pure logic (`insights`, `metrics`, `series`, `bookings`, `feedback`, `sponsors`) has no Streamlit calls, so it can be unit-tested directly. The page code calls these functions and only renders.

## Run order

**Local, with Docker (no Python install needed):**

```bash
cp .env.example .env          # set MEETUP_TOKEN (and ADMIN_PASSWORD for the Admin page)
docker compose up --build     # app at http://localhost:8501
curl localhost:8501/_stcore/health   # → ok
```

**Local, with Python:**

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
make run                      # streamlit run streamlit_app.py
```

**Quality gates (same as CI):**

```bash
make check    # ruff, black --check, mypy, pytest: 263 tests, no network or token needed
```

**Data refresh and backup:**

```bash
python fetch_snapshot.py                  # "Snapshot fetch complete. source=Live API ... members=<n>"
python backup_runtime_data.py create      # checksummed archive of all four databases
```

**Production (Dokploy):** deploy from `main`. The four SQLite files are bind-mounted at `/data/sqlite/meetup/`. A schedule runs `cd /app && python fetch_snapshot.py` at `0 22 * * *` (06:00 Manila). The health check is `/_stcore/health`. The full checklist is in the main README.

## Where to start if something breaks

| Symptom | Layer | First check |
|---|---|---|
| Footer says "Snapshot fallback" (the saved data is over a day old and the refresh failed) | Extract | `MEETUP_TOKEN`, container network; logs show `API request failed with HTTP …` and retry times |
| Numbers are days old | Schedule | Dokploy Schedules tab: did `fetch_snapshot.py` exit 0? |
| Refresh fails with "data quality error(s)" | Quality gate | The job log names each failed check; the last good snapshot is still served |
| Membership chart has gaps | Load | `SELECT * FROM member_counts ORDER BY day DESC LIMIT 3` on `SNAPSHOT_PATH` |
| One speaker appears twice in rankings | Transform | Add a reviewed alias to `speaker_aliases` (and the seed CSV) |
| An event sits in the wrong series | Transform | Title rules in `series.py`; add a case to `tests/unit/test_series.py` |
| Ratings, bookings or sponsors vanish after a deploy | Storage | The env path doesn't match its bind mount, so the file lived inside the container |
| Sign-in button missing | Auth | `/app/.streamlit/secrets.toml` with `[auth]` is not mounted |
| No emails | Notify | Admin page shows whether emails are on; `SMTP_USERNAME` / `SMTP_PASSWORD` set? Requests still save |
| Bad Gateway | Hosting | Proxy target port matches `$PORT` / 8501; logs show `Uvicorn server started` |
| Data corrupted | Recovery | [recovery runbook](../recovery_runbook.md): stop, deploy last good revision, restore the checksummed archive |

## Testing strategy

| Level | What | Count | Why |
|---|---|---|---|
| Unit | Speaker parsing, aliases, series rules, windows, statuses, takeaways, booking conflicts, rating uniqueness, sponsor validation, email content, backups | 130 functions | Fast, exact, covers edge cases (empty data, ties, thin samples) |
| Page (AppTest) | Every page runs in-process against a temporary snapshot and databases, with the Meetup API blocked | 66 functions | Catches crashes, wrong text and broken navigation without a browser or network |
| Browser (Playwright, manual, before merging UI changes) | Real Chromium at 1366px and 390px against live data | Per PR | AppTest has no browser: form resets, iframes and reloads only show up here |

Parametrized cases bring the pytest total to **263**.
