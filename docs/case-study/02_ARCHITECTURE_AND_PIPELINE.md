# 02 · Architecture and pipeline

## Big picture

```mermaid
flowchart TB
    subgraph Sources
        direction LR
        M[Meetup GraphQL API<br/>events, RSVPs, speakers, members]
        X[Meetup member export<br/>one-off CSV]
        G[Google sign-in<br/>OIDC]
    end

    subgraph Extract_Load["Extract + load"]
        direction LR
        J[fetch_snapshot.py<br/>daily 06:00 Manila] --> F[gql_request<br/>retries, backoff, Retry-After] --> S[(Snapshot DB<br/>SQLite: events + member_counts)]
    end

    subgraph Transform["Transform (pandas)"]
        direction LR
        T1[Speaker parsing<br/>split, normalise, reviewed aliases] --> T2[Series rules<br/>title to series] --> T3[insights.py<br/>windows, medians, statuses, takeaways]
    end

    subgraph App["Streamlit app (Docker on Dokploy)"]
        direction LR
        P1[Home · Events · Insights]
        P2[Booking Calendar · Feedback · Sponsor]
        P3[Admin]
    end

    subgraph Runtime_DBs["Runtime databases (SQLite, bind-mounted)"]
        direction LR
        D1[(feedback.db)]
        D2[(event_bookings.db<br/>bookings + sponsor_requests)]
        D3[(speaker_overrides.db)]
    end

    subgraph Outputs["Notifications and backups"]
        direction LR
        E[Email: Gmail SMTP<br/>or Mailjet]
        B[backup_runtime_data.py<br/>checksummed archive, optional S3]
    end

    M --> F
    S --> T1
    X -->|monthly totals only| T3
    T3 --> P1
    D3 -->|reviewed aliases| T1
    G -->|sign-in| P2 & P3
    P2 <--> D1 & D2
    P3 <--> D2 & D3
    P2 & P3 --> E
    Runtime_DBs -->|daily archive| B
    S --> B
```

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
meetup.py                      # Entry point: registers pages with st.navigation
views/00_Home.py … 09_Sponsor.py  # One thin file per page URL; old URLs redirect to Insights
fetch_snapshot.py              # Daily job: refresh snapshot + record member count (exit 1 on API failure)
backup_runtime_data.py         # create / restore checksummed backups
src/meetup_dashboard/
  app.py            # Data loading, page rendering, forms
  insights.py       # Pure analytics: windows, comparisons, statuses, takeaways
  metrics.py        # Speaker parsing, aliases, leaderboard
  series.py         # Title rules that assign each event to a series
  feedback.py       # One rating per person per event (DB-enforced)
  bookings.py       # Booking storage, conflict detection, pending limits
  sponsors.py       # Sponsor requests, validation, statuses
  notifications.py  # Email messages and SMTP / Mailjet delivery
  member_estimates.py  # Monthly totals from the member export
  navigation.py, moderators.py, recovery.py, snapshot.py
tests/unit/         # 130 test functions on the pure modules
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
make run                      # streamlit run meetup.py
```

**Quality gates (same as CI):**

```bash
ruff check . && black --check . && mypy && pytest -q   # 249 tests, no network or token needed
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
| Footer says data is from a snapshot, not "Live API" | Extract | `MEETUP_TOKEN`, container network; logs show `API request failed with HTTP …` and retry times |
| Numbers are days old | Schedule | Dokploy Schedules tab: did `fetch_snapshot.py` exit 0? |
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

Parametrized cases bring the pytest total to **249**.
