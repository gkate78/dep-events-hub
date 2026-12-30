# DEP Events Hub

Streamlit analytics app for Data Engineering Pilipinas Meetup data, powered by Meetup GraphQL API.

**Live demo:** https://dep-events-hub.apps.vibecamp.ph/

**Case study:** [why it was built, how it works, what it found, and the design trade-offs](docs/case-study/README.md)

## What this app does
- Home is a landing page: what the hub is, "Lately at DEP" highlights from the last 6 months (RSVP trend, biggest recent crowd, the series on the move and new speakers, so older hits don't crowd out recent activity), the problem it solves, each event series with its next or latest event, and the next events.
- Pulls upcoming and past events from Meetup GraphQL and groups them into series by title (DataMasters, AI Study Group, Open Track, DEB Learning Sessions, Data Presenters Online, Kumustahan & Tambayan, Community Meetups, Talks & Workshops); rules are in `src/dep_events_hub/series.py`.
- The Events page filters by series; `/Meetup_Events?series=<slug>` (e.g. `series=datamasters`) opens it filtered.
- Insights page built around questions: how DEP is trending, which series are growing or fading, what draws a crowd, who is speaking and what attendees think, each compared with the previous 6 or 12 months and summed up in one sentence. Attendance figures are Meetup RSVP counts (people who said yes), so the app labels them RSVPs. Rankings follow the chosen period rather than all time, so old hits don't hide recent activity: the top events, the top speaker cards and the weekday chart (which uses the whole compared period, or all time when that has too few events per weekday). The speaker dropdown lists the latest talk first. Calculations are in `src/dep_events_hub/insights.py`.
- Records the Meetup member count once a day (Manila time) in the `member_counts` table of the snapshot database, and shows membership on Insights by month: each month's last count and the members gained or lost since the month before, from the second month recorded. Needs a SQLite `SNAPSHOT_PATH`, as in production. Months before the first recorded count are estimated from the join dates in Meetup's member export and shown as lighter bars. Only the monthly totals are committed (`src/dep_events_hub/member_counts_estimated.csv`); see [Membership estimates](#membership-estimates) to refresh them from a new export.
- Provides a speaker dropdown with event details for each selected facilitator.
- Includes a community feedback page where attendees signed in with Google rate each past event once.
- Includes a Booking Calendar page for the full DEP schedule and speaker booking requests, with popup booking form validation and preserved entries on invalid submit.
- A Sponsor page (`/Sponsor`) where organisations signed in with Google offer to support an upcoming event, or any event: venue, food and drinks, prizes, swag, funding, or speakers and mentors. Moderators review the requests on the Admin page.
- Opens from the last saved copy of the Meetup data and refreshes it in the background, so visitors don't wait for Meetup. Fetches retry, and a failed one keeps the saved copy.
- Preserves raw speaker values for audit, separates co-speakers joined by commas/`and`/`&`, normalizes harmless formatting differences, and excludes missing placeholders (for example: `nan`, `none`, `null`, `-`) from ranking.

## Tech stack
- Python 3.11+
- Streamlit
- Pandas
- Plotly
- Requests
- Optional snapshot backend: S3 via boto3
- Fixed light Streamlit theme for consistent readability across devices

## Requirements
To run this app, you need:
- A Meetup GraphQL token
- Python 3.11+
- A writable snapshot path or S3 bucket for cached Meetup data
- Persistent storage for feedback, speaker overrides, and speaker booking data if you want those features enabled

## Local setup
1. Copy example environment variables:

```bash
cp .env.example .env
```

2. Create and activate a virtual environment:

```bash
python -m venv .venv
source .venv/bin/activate
```

3. Install dependencies:

```bash
pip install -r requirements.txt
```

4. Run the app locally:

```bash
make run
```

Alternative local run with Streamlit directly:

```bash
streamlit run streamlit_app.py
```

The app is configured to render in light mode regardless of the device theme.

You can also use Docker Compose for local development:

```bash
cp .env.example .env
# Set MEETUP_TOKEN and ADMIN_PASSWORD in .env
docker compose up --build
```

The container serves Streamlit on port `8501` by default. It persists feedback,
speaker overrides and aliases, bookings, and file snapshots in the `/app/data`
and `/app/cache` volumes. Check `http://localhost:8501/_stcore/health` to verify
container health. On the Speakers page, use the speaker dropdown below the
ranking cards to view all events facilitated by the selected speaker.

Compose passes `MEETUP_TOKEN`, `MODERATOR_EMAILS`, and `ADMIN_PASSWORD` from `.env` into the
container. After changing any of them, recreate the app so the new environment
is applied:

```bash
docker compose up -d --force-recreate app
```

Keep `data/speaker_overrides.db` backed up and restore it into the mounted
`/app/data` volume before starting the app; it contains the reviewed speaker
aliases used to combine duplicate names in the leaderboard and speaker
dropdown.

For Docker support inside this development container, run **Dev Containers:
Rebuild Container** after opening the project. The devcontainer provisions a
Docker daemon, after which `docker compose up --build` can be used locally.

You can override the data cache TTL to reduce API calls during development or testing. Example (24h cache):

```bash
source .venv/bin/activate
DATA_TTL_SECONDS=86400 .venv/bin/python -m streamlit run streamlit_app.py
```

`fetch_snapshot.py` fetches the latest Meetup data and saves the snapshot, and with a SQLite `SNAPSHOT_PATH` it also records the day's member count for the Insights membership chart. It exits with status `1` when the live API could not be read, or when the fetched data fails its quality checks (no past events, fewer past events than the saved snapshot, blank or duplicate event IDs, unreadable dates, negative RSVPs). A failed check keeps the last good snapshot instead of overwriting it; smaller problems such as missing RSVP counts are logged as warnings. In production it runs daily on Dokploy (see [Daily data refresh](#daily-data-refresh)). It must run where `SNAPSHOT_PATH` is the mounted production file; a run on GitHub Actions or another machine writes to a copy that the app never reads.

## Data files
The app expects these runtime files to be writable:
- `SNAPSHOT_PATH` for cached dashboard snapshots when `SNAPSHOT_BACKEND=file`
- `FEEDBACK_DATA_PATH` for submitted feedback rows (SQLite `.db` required to save ratings; a legacy CSV is read-only)
- `SPEAKER_OVERRIDES_PATH` for missing-speaker event overrides and reviewed speaker aliases
- `EVENT_BOOKINGS_PATH` for speaker booking requests and, in a separate `sponsor_requests` table, sponsor requests (SQLite only)

SQLite `.db` paths are the current defaults and are created automatically when needed. If you point any of these settings to a CSV file instead, use these CSV-compatible schemas:
```csv
# feedback.csv (read-only: new ratings need a SQLite store)
event_id,event_title,rating,comment,submitted_at
```

```csv
# speaker_overrides.csv
event_id,canonical_speakers,source,notes
```

```csv
# event_bookings.csv
requested_datetime,duration_minutes,speaker_name,email,talk_title,talk_summary,preferred_format,availability_notes,status,submitted_at
```

## Secrets and environment variables
Set at least one Meetup token source:
- `MEETUP_TOKEN` (env var), or
- `st.secrets["MEETUP_TOKEN"]` on Streamlit Cloud.

Optional reliability/config knobs:
- `REQUEST_CONNECT_TIMEOUT` (default `5`)
- `REQUEST_READ_TIMEOUT` (default `30`)
- `API_MAX_RETRIES` (default `4`)
- `API_RETRY_BASE_SECONDS` (default `1.5`)
- `DATA_TTL_SECONDS` (default `86400`): how old the saved Meetup data may get before a visit refreshes it in the background

Snapshot backend settings:
- `SNAPSHOT_BACKEND=file|s3` (default `file`)
- `SNAPSHOT_PATH` (default `cache/meetup_snapshot.db`, legacy `cache/meetup_snapshot.json` still supported)
- `SNAPSHOT_S3_BUCKET` (required if backend is `s3`)
- `SNAPSHOT_S3_KEY` (default `meetup/meetup_snapshot.json`)

Feedback settings:
- `FEEDBACK_FORM_URL` (default empty)
- `FEEDBACK_DATA_PATH` (default `data/feedback.db`). New ratings are saved only to SQLite,
  because a UNIQUE index on `(event_id, rater_key)` is what enforces one rating per person
  per event. A legacy `data/feedback.csv` is still read but cannot accept new ratings.
- Rating needs Google sign-in: the same `[auth]` section used for moderators (see below).
  Any Google account can rate; `MODERATOR_EMAILS` is not involved. Without `[auth]` the
  feedback form says rating is unavailable.
- `rater_key` is a SHA-256 hash of the sign-in provider's issuer and account ID (`sub`).
  The rater's email and name are not stored. Ratings saved before this change have no
  `rater_key` and still count toward averages.

Moderator access (moderators sign in on the Admin page):
- **Google sign-in (recommended).** Add an `[auth]` section to `.streamlit/secrets.toml`
  (copy [`.streamlit/secrets.toml.example`](.streamlit/secrets.toml.example)) and set
  `MODERATOR_EMAILS` to a comma-separated list of organizer emails. Only signed-in
  accounts on that list with a verified email can open the Admin page. Each booking
  status change records the moderator's email in `updated_by` and the time in `updated_at`.
  When both are configured, `ADMIN_PASSWORD` is ignored.
- **Shared password (legacy fallback).** `ADMIN_PASSWORD` enables the Admin page when
  sign-in is not configured. Status changes are recorded as `shared password`. After five
  failed attempts a browser session must wait five minutes; this slows guessing but
  does not stop someone who opens new sessions, so prefer Google sign-in.
- Set these in `.env` for Docker Compose or in the hosting platform's environment
  settings, then recreate/redeploy the app after changing them.

To create the Google OAuth client (free, no billing account needed):
1. In [Google Cloud Console](https://console.cloud.google.com/), create a project, then
   **Google Auth Platform → Branding**: set the app name and support email; audience
   **External**; then publish the app. Leaving it in *Testing* limits sign-in to
   listed test users.
2. **Clients → Create client → Web application.** Add the authorized redirect URI
   `https://<your-host>/oauth2callback` (and `http://localhost:8501/oauth2callback`
   for local testing).
3. Copy the client ID and secret into `secrets.toml`, and generate `cookie_secret`
   with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

Speaker overrides for missing past speakers:
- `SPEAKER_OVERRIDES_PATH` (default `data/speaker_overrides.db`; legacy `data/speaker_overrides.csv` is also supported)
- Required columns: `event_id`, `canonical_speakers`
- Optional columns: `source`, `notes`
- Rule: Meetup speaker names are kept; overrides are used only when past event speakers are missing.
- Missing speaker names are rendered as blank in event tables/UI.
- Leaderboard parsing separates co-speakers while keeping credential suffixes such as `MSDS` with the speaker name.

Speaker identity aliases for accurate leaderboard totals:
- The same SQLite DB also contains `speakers` and `speaker_aliases` tables. They are created automatically when the app starts.
- Add a stable `speaker_id` and the preferred `canonical_name` to `speakers`; add every reviewed name variation to `speaker_aliases`.
- Alias keys are matched after case, accent, punctuation, honorific, and credential normalization. Variants that are not approved aliases are deliberately kept separate—there is no fuzzy auto-merge.
- The SQLite database is runtime data, so keep it on persistent storage at the path set by `SPEAKER_OVERRIDES_PATH` (see [Dokploy](#dokploy) for the production layout). It is intentionally not included in Git.

Reviewed aliases are also committed in [`src/dep_events_hub/speaker_aliases.csv`](src/dep_events_hub/speaker_aliases.csv) (`speaker_id,canonical_name,alias`). The app always loads this file, so deployments without a persistent DB (such as Streamlit Community Cloud) still combine known name variants. Aliases in the runtime DB take precedence when both define the same name. Add new reviewed aliases to both the CSV and the production DB.

To complete this in a deployment, make sure the runtime DB at `SPEAKER_OVERRIDES_PATH` is persisted and then populate it with canonical speaker records and approved aliases. The app creates the tables automatically and reads aliases on every page load, so new aliases appear after a browser refresh.

```sql
INSERT INTO speakers (speaker_id, canonical_name, created_at)
VALUES ('spk_014', 'Maria Santos', CURRENT_TIMESTAMP);

INSERT INTO speaker_aliases (alias_key, speaker_id, raw_name, source, reviewed_at)
VALUES
  ('Maria Santos', 'spk_014', 'Maria Santos', 'Meetup', CURRENT_TIMESTAMP),
  ('M. Santos', 'spk_014', 'M. Santos', 'Manual review', CURRENT_TIMESTAMP);
```

If you prefer a one-off local setup, you can load the same SQL with `sqlite3` against the runtime DB file before launching the app.

Speaker booking requests:
- `EVENT_BOOKINGS_PATH` (default `data/event_bookings.db` for SQLite storage; legacy CSV paths are also supported)
- `DEP_EVENT_DURATION_MINUTES` (default `120`) controls the default existing Meetup event conflict window
- `DEP_EVENT_TZ` (default `Asia/Manila`) controls booking display and naive datetime localization
- Required columns: `requested_datetime`, `speaker_name`, `email`, `talk_title`, `submitted_at`
- Optional columns: `duration_minutes`, `talk_summary`, `preferred_format`, `availability_notes`, `status`, `requester_key`
- Requesting a slot needs Google sign-in (the same `[auth]` section as feedback). Speakers book
  under their Google email, which they can't change in the form, and may have up to 3 requests
  waiting for review (`Requested` or `Tentative`, not yet past) at once. `requester_key` is the
  same hash as `rater_key`. A signed-in moderator can book for a speaker by typing the speaker's
  email, with no limit. Without `[auth]`, only moderators can book.
- Status values currently used in the app: `Requested`, `Approved`, `Tentative`, `Confirmed`, `Cancelled`
- `ADMIN_PASSWORD` enables the Admin page, where signed-in moderators can review booking requests, filter by status, and update request status.
- Existing stored status values are preserved if they do not match the built-in status list; moderators can still move those requests to a built-in status.
- The Booking Calendar page appends each new request to the configured store and keeps it in persistent storage.
- Future bookings are checked against existing requests and against a default DEP event window to reduce double booking.
- The booking modal preserves entered values when a submission fails validation or conflicts, so users do not lose their input.
- Email addresses typed by moderators are validated before a request is saved.
- The booking form includes a duration in minutes so organizers can avoid overlap on the same time window.
- Booking status changes are persisted back to `EVENT_BOOKINGS_PATH`.

Sponsor requests:
- Sponsors sign in with Google (the same `[auth]` setup as bookings and feedback), pick an upcoming event or "Any upcoming event", and say what they can offer. Requests are stored in the `sponsor_requests` table of the `EVENT_BOOKINGS_PATH` database, so production needs no new mount; backups already copy that file. A CSV bookings store can't hold sponsor requests.
- Each Google account can have up to 3 requests with status New at once.
- Everyone in `MODERATOR_EMAILS` gets an alert (replying reaches the sponsor, with a link to the Admin page), and the sponsor gets a confirmation, through the booking email settings below.
- On the Admin page, moderators set each request to New, Contacted, Accepted or Declined; the change records who made it and when. Status changes don't email the sponsor: organizers reply in person.

Booking emails:
- When a request is saved, everyone in `MODERATOR_EMAILS` gets an alert with the request
  details and a link to the Admin page (replying reaches the speaker), and the speaker gets a
  confirmation. When a moderator changes a request to Approved, Confirmed, Tentative or
  Cancelled, the speaker gets an email with the new status.
- Emails are sent in the background; if sending fails, the booking is still saved and the
  error type is logged. The Admin page says whether booking emails are on.
- **Gmail with an app password (current):** turn on 2-Step Verification for the sending
  Google account, create an app password at https://myaccount.google.com/apppasswords, then set
  `SMTP_USERNAME` (the Gmail address) and `SMTP_PASSWORD` (the 16-character app password).
  Emails come from that address. Gmail allows about 500 emails a day.
- **Mailjet (later):** set `MAILJET_API_KEY`, `MAILJET_SECRET_KEY` and `EMAIL_FROM` (a sender
  verified in Mailjet). When both keys are set, Mailjet is used instead of Gmail; no code change
  is needed.
- Optional: `EMAIL_PROVIDER` (`smtp`, `mailjet` or `none`) to choose explicitly, `EMAIL_FROM_NAME`
  (default `DEP Events Hub`), `SMTP_HOST`/`SMTP_PORT` for another SMTP server (default
  `smtp.gmail.com`, `587`), and `APP_URL` (e.g. `https://dep-events-hub.apps.vibecamp.ph`) for the
  Admin link; without it the link uses the address the visitor is on.
- Set these as Dokploy environment variables (or in `.streamlit/secrets.toml`), never in the repo.

## Deployment runbook
### Streamlit Community Cloud
1. Push this folder to GitHub.
2. In Streamlit Cloud, create app with main file: `streamlit_app.py`.
3. Add secret `MEETUP_TOKEN` in app settings.
4. (Optional) Add env vars for S3 snapshot backend.

### Dokploy
Production runs on Dokploy with each SQLite database **bind-mounted as a single file** from the host. Host and container paths are identical:

| Environment variable | Host path = container path |
|---|---|
| `FEEDBACK_DATA_PATH` | `/data/sqlite/meetup/feedback.db` |
| `SPEAKER_OVERRIDES_PATH` | `/data/sqlite/meetup/speaker_overrides.db` |
| `EVENT_BOOKINGS_PATH` | `/data/sqlite/meetup/event_bookings.db` |
| `SNAPSHOT_PATH` | `/data/sqlite/meetup/meetup_snapshot.db` |

Each variable must match its mount path exactly. A path that isn't mounted still works, but the file lives inside the container and is lost on the next deploy. The `/app/data` and `/app/cache` paths are only used by the local `docker-compose.yml`; they don't exist in production.

The app runs as a limited user (`app`, uid 10001), not root. At each start, `docker-entrypoint.sh` gives that user the four database files, then drops root before the app starts, so nothing has to be changed on the host. If the app couldn't read or write a file it needs, the container stops and its log names the file. Commands run from **Schedules** or the container terminal still run as root, so the web app can't change or delete the backups they write.

#### Deployment checklist
1. Provider: GitHub, repository `gkate78/dep-events-hub`, branch `main`, build path `/`.
2. Set the runtime secrets `MEETUP_TOKEN` and `MODERATOR_EMAILS`, plus `SMTP_USERNAME` and `SMTP_PASSWORD` (or the Mailjet keys) for booking emails. For Google sign-in, add a **File Mount** with the contents of your `secrets.toml` at `/app/.streamlit/secrets.toml` (Streamlit reads `[auth]` only from that file, not from environment variables). Until sign-in is configured, `ADMIN_PASSWORD` keeps the Admin page available.
3. Add the four BIND mounts and environment variables from the table above. The host files must exist before the first deploy; otherwise Docker creates a directory in their place.
4. Keep the app port set to `8501` (or map Dokploy's `$PORT` to the container's `8501`).
5. Leave `SNAPSHOT_BACKEND=file` unless you also configure S3 credentials.
6. Use **Deploy** to ship new code. **Rebuild** reuses the previously cloned source and does not pull `main`. A real deploy's build log shows a `Cloning Repo github.com/gkate78/dep-events-hub.git` line and `COPY . .` not marked `CACHED`.
7. Confirm the health endpoint `/_stcore/health` responds with `200` after startup.
8. Add the daily data refresh schedule below.

#### Daily data refresh

Pages open from the saved snapshot. The app refreshes it from Meetup in the background on the first visit after a start, and when it is more than 24 hours old, but only when someone visits. A daily schedule keeps the snapshot fresh and records the member count every day, so every month on the Insights membership chart has a count, even in quiet months.

In Dokploy, open the application's **Schedules** tab and add a schedule:

| Field | Value |
|---|---|
| Task name | `Daily Meetup refresh` |
| Schedule | `0 22 * * *` (22:00 UTC, which is 06:00 in Manila) |
| Shell | `sh` |
| Command | `cd /app && python fetch_snapshot.py \|\| python alert_failure.py Daily refresh` |
| Enabled | On |

The schedule runs inside the app container, so it uses the same environment variables and mounted `SNAPSHOT_PATH` as the app. If your Dokploy version has a time zone field, set it to `Asia/Manila` and use `0 6 * * *` instead.

To check it, run the schedule once by hand (or run the command in the container terminal). A good run ends with `Snapshot fetch complete. source=Live API ... members=<count>`. A run that says `Snapshot not refreshed` exits with status `1` and shows as failed; check `MEETUP_TOKEN` and the container's network. Then confirm today's member count was saved:

```sh
python -c "import sqlite3, os; print(sqlite3.connect(os.environ['SNAPSHOT_PATH']).execute('SELECT * FROM member_counts ORDER BY day DESC LIMIT 3').fetchall())"
```

#### Daily backup

Add a **Volume Mount** (for example volume `dep-events-hub-backups`) at `/data/backups/meetup` and deploy, so backups survive the next deploy. Then add a second schedule:

| Field | Value |
|---|---|
| Task name | `Daily backup` |
| Schedule | `30 22 * * *` (22:30 UTC, after the refresh) |
| Shell | `sh` |
| Command | `cd /app && grep /data/backups/meetup /proc/mounts && python backup_runtime_data.py create --backup-dir /data/backups/meetup \|\| python alert_failure.py Daily backup` |
| Enabled | On |

The `grep` makes the run fail when the volume isn't mounted, instead of saving a backup that the next deploy deletes. A good run logs `Created verified backup: ...`. The newest 14 are kept. They contain names and email addresses, so keep them private. To restore one, follow the [recovery runbook](docs/recovery_runbook.md).

#### Failure alerts in Discord

Dokploy can notify Discord about deploys and failed builds (**Settings > Notifications**), but not about failed schedules. The `alert_failure.py` part of the two commands above covers those.

1. In Discord, open the channel's settings, then **Integrations > Webhooks > New Webhook**, and copy its URL.
2. Add it to the app's environment variables in Dokploy as `DISCORD_WEBHOOK_URL`, and deploy. Treat it like a password: anyone who has it can post to the channel.
3. Run `cd /app && python alert_failure.py --test` once as a schedule or in the container terminal. A test message should appear in the channel.

A job that never starts, because the server or the app is down, can't send an alert.

To check the mounts from the container terminal:

```sh
env | grep _PATH
ls -la --time-style=long-iso /data/sqlite/meetup/
```

- The container listens on `$PORT` when Dokploy provides it, and falls back to `8501`.
- If you configure the proxy manually, route traffic to the same internal port (`8501` by default).
- Health endpoint: `/_stcore/health` should return `ok` once Streamlit is ready.
- If Dokploy shows Bad Gateway, first verify the app is running, the proxy target matches `$PORT`/`8501`, and the container logs include `Uvicorn server started on 0.0.0.0:<port>`.

The runtime databases are intentionally ignored by Git and the Docker build context. If `speaker_overrides.db` is missing, the app still runs, but missing-speaker overrides and reviewed speaker aliases are not applied. Keep `FEEDBACK_FORM_URL` empty if you want only the in-app feedback page.

### Membership estimates

The monthly totals in `src/dep_events_hub/member_counts_estimated.csv` come from the "Joined Group on" dates in Meetup's member export (organizer tools, Members, Export). Recorded daily counts always replace them, so a refresh is only needed to improve the months before recording began.

Run it on your own machine from the repo folder, not on Dokploy. It uses Docker with Python 3.11, the same version as CI and the deployed image, so no local Python setup is needed:

```bash
git switch main && git pull --ff-only && git switch -c chore/refresh-member-estimates

EXPORT=/mnt/c/Users/<you>/Downloads/group_members.csv   # path to the downloaded export

docker run --rm -v "$PWD":/app -v "$(dirname "$EXPORT")":/exports:ro -w /app \
  -u "$(id -u):$(id -g)" -e HOME=/tmp python:3.11-slim \
  sh -c "pip install -q --user -r requirements.txt && PYTHONPATH=src python -m dep_events_hub.member_estimates /exports/$(basename "$EXPORT")"
```

It takes about two minutes, mostly installing packages, and ends with `Wrote N months` and the last three totals. Warnings about `ScriptRunContext` or session state are harmless. Commit only `member_counts_estimated.csv`, open a PR, then Deploy.

The export is mounted read-only and never copied into the repo. Keep it outside the repo and never commit it: it has names and member IDs.

### Health checks before go-live
1. Launch app and check the caption at the bottom of the page: `Data source: Meetup, saved copy` with a `Last refresh` less than a day old (`Live API` on the first visit, when nothing is saved yet).
2. Temporarily remove token and confirm fallback works only when snapshot exists.
3. Confirm event links open correctly and no table rendering breaks on special characters.
4. Confirm charts render on desktop and mobile viewport.
5. Confirm speaker leaderboard does not include placeholder values such as `nan` or `-`, and check logs/config to verify `SPEAKER_OVERRIDES_PATH` points at the mounted override DB.
6. Confirm the Booking Calendar page asks for Google sign-in, and that a signed-in account can append a booking request to persistent storage.

## Quality gates
This repo includes CI checks:
- `ruff check .`
- `black --check .`
- `mypy`
- `pytest -q`

To run locally:
```bash
pip install -r requirements.txt -r requirements-dev.txt
make check   # runs all four, in the same order as CI
```

Unit tests live in `tests/unit`. Page tests in `tests/integration` run the Streamlit pages
with `streamlit.testing.v1.AppTest`: they write a snapshot and runtime databases to a
temporary directory and block the Meetup API, so they need no token or network access.

## Production recovery
The production-readiness roadmap is in [docs/production_readiness.md](docs/production_readiness.md). Create a verified backup locally with:

```bash
python backup_runtime_data.py create
```

For an off-site production copy, set `BACKUP_S3_BUCKET`, AWS credentials with write-only access to that prefix, and optionally `BACKUP_S3_PREFIX`; the command uploads the archive over S3 with server-side encryption enabled. Schedule the same command daily from an environment that has the production database paths mounted (see [Dokploy](#dokploy)).

For production backup storage, restore instructions, and recovery verification, follow [docs/recovery_runbook.md](docs/recovery_runbook.md).

## Project layout
Every table and column is described in the [data model](docs/case-study/07_DATA_MODEL.md).

```text
src/dep_events_hub/
  ├── __init__.py
  ├── app.py                # Streamlit app UI + data loading
  ├── bookings.py           # Speaker booking persistence and conflict helpers
  ├── data_quality.py       # Checks a Meetup fetch before it replaces the snapshot
  ├── feedback.py           # One rating per person per event
  ├── insights.py           # Insights page calculations and takeaways
  ├── member_estimates.py   # Monthly member totals from Meetup's member export
  ├── metrics.py            # Speaker names, leaderboard and pulse scoring
  ├── moderators.py         # Moderator allow-list and sign-in checks
  ├── navigation.py         # Site pages and the header menu
  ├── notifications.py      # Booking and sponsor emails through Gmail (SMTP) or Mailjet
  ├── recovery.py           # Checksummed backup and restore
  ├── series.py             # Title rules that assign each event to a series
  ├── snapshot.py           # Snapshot refresh helper
  └── sponsors.py           # Sponsor requests, validation and statuses
streamlit_app.py           # Root Streamlit entrypoint: registers the pages
fetch_snapshot.py          # Daily job: refresh the snapshot and record the member count
docker-entrypoint.sh       # Container start: hand over the databases, then drop root
backup_runtime_data.py     # Create or restore a runtime-data backup
alert_failure.py           # Tell Discord that a scheduled job failed
views/00_Home.py           # Home page (served at /)
views/01_Events.py         # Events page (served at /Meetup_Events, so old links work)
views/02_Booking_Calendar.py # Dedicated Booking Calendar page entrypoint
views/03_Feedback.py       # Dedicated Feedback page entrypoint
views/04_Insights.py
views/05_Sponsor.py        # Sponsor offers for an event
views/06_Admin.py          # Moderator page: bookings and sponsor requests
views/90_KPI_Overview.py   # Old URL, opens Insights
views/91_Analytics.py      # Old URL, opens Insights
views/92_Speakers.py       # Old URL, opens Insights
docs/
tests/
.github/workflows/ci.yml
```
