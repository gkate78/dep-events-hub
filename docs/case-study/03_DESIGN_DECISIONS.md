# 03 · Design decisions: why X and not Y

Each decision lists the options that were weighed, why the chosen one won for this project, the cost that was accepted, and when the answer would change. "When I'd choose differently" matters as much as the choice. Most of these are right for a volunteer community tool with hundreds of rows and a handful of moderators, and wrong at a different scale.

## Summary

| Area | Chose | Over | Deciding reason |
|---|---|---|---|
| App framework | Streamlit | Flask + React; Metabase / Looker Studio | Analytics **and** forms, sign-in and workflows in one Python codebase |
| Data source | Meetup GraphQL API | Scraping; manual CSV exports | Official, stable fields, complete history, no manual step |
| Transform engine | pandas | dbt + a warehouse | Hundreds of rows; a warehouse adds operations cost with no gain |
| Storage | SQLite | CSV; Google Sheets; Postgres | Constraints and transactions with no server; safe online backup |
| Page loading | Saved snapshot first, refresh in the background | Fetch from Meetup while the visitor waits | One visitor a day, and the first after each deploy, waited for the API |
| Failure mode | Labelled snapshot fallback | Error page | Yesterday's numbers, clearly marked, beat nothing |
| Refresh | Schedule inside the app container | GitHub Actions cron | Must write to the mounted production file |
| Data quality | Checks before the snapshot is saved | No checks; a framework (Great Expectations) | A bad fetch must never overwrite the fallback; 11 checks need no framework |
| Central value | Median | Mean | One 288-RSVP event shouldn't move "typical" |
| Comparison | Same-length period before | All-time totals; one fixed period | Answers "are we doing better now?"; the period is chosen and stated |
| Significance | Transparent rules + "Too few events" | Statistical tests | Samples of 3–15 events; honesty over false precision |
| Weekday effect | Ratio to the series' own median | Raw weekday averages | Removes the mix-of-series confounder |
| Summary metric | Plain comparisons with takeaways | Composite "Pulse" score | Arbitrary weights aren't actionable |
| Speaker identity | Reviewed aliases | Fuzzy / surname matching | A wrong merge silently corrupts someone's record |
| Series | Ordered title rules | Meetup topics; ML classifier | Deterministic, testable, 8 known series |
| Auth | Google sign-in (OIDC) | Shared password; own accounts | No passwords to store; verified identity |
| Identity stored | Hash of issuer + subject | Email | One-per-person without keeping personal data |
| Integrity | Database constraints | UI checks only | Holds under double clicks and races |
| Hosting | Dokploy | Streamlit Community Cloud | Persistent files, scheduled jobs |
| Mobile detection | Request headers | JavaScript viewport probe | Saves every visitor a page reload |

---

## Architecture and stack

### Streamlit, not Flask + React or a BI tool

- **Options:** a BI tool (Metabase, Tableau, Looker Studio) over a database; a web framework (Flask or Django) with a JavaScript front end; Streamlit.
- **Why Streamlit:** the project is half analytics and half workflow. A BI tool handles the charts well but can't run a booking form with conflict checks, Google sign-in, per-account limits and moderator review. Flask + React can do everything, but it means two languages, an API layer and a build pipeline for one volunteer maintainer. Streamlit keeps data, logic and UI in Python, and has built-in OIDC sign-in (`st.login`).
- **Cost accepted:** Streamlit re-runs the script on every interaction, and HTML components run inside sandboxed iframes. Widget state also behaves differently in a real browser than in its test runner. Several of the hardest bugs came from this (see [05](05_CHALLENGES_AND_LEARNINGS.md)).
- **When I'd choose differently:** many concurrent users, fine-grained interaction or a mobile app → a separate API and front end. Analytics only, for analysts → a BI tool.

### Meetup GraphQL API, not scraping or manual exports

- **Why:** it is the official interface, so the fields (`rsvps.yesCount`, `speakerDetails`, `eventType`) are stable. Cursor pagination returns the full history, and nobody has to remember to export. Scraping breaks whenever the page markup changes and is against Meetup's terms. Exports are manual, and they go stale the day after.
- **Cost accepted:** the app needs a token, and it depends on Meetup's uptime and rate limits. This is handled with retries, exponential backoff with jitter, `Retry-After` and the snapshot fallback.

### pandas, not dbt + a warehouse (ClickHouse, BigQuery)

- **Why:** the full dataset is a few hundred events. pandas computes every view in milliseconds, in the same process as the app. A dbt + warehouse stack would add a database server, credentials, a build step and a second deploy for no measurable gain at this size.
- **Kept from that stack:** the same layer separation (raw snapshot → cleaned → analytics-ready), pure transformation functions, and tests on every transformation.
- **When I'd choose differently:** several sources to join (Meetup + registration forms + YouTube), tens of thousands of rows, or analysts who write SQL → dbt models in a warehouse feeding the app.

### SQLite, not CSV, Google Sheets or Postgres

- **History:** the first versions stored bookings and feedback in CSV files. They moved to SQLite in May 2026.
- **Why SQLite:** the app needs rules the data itself enforces. One rating per person per event is a `UNIQUE (event_id, rater_key)` index; a CSV can't refuse a duplicate written by two clicks at once. SQLite gives constraints, transactions and an online backup API, in one file per database with no server. That fits a single container with bind-mounted files.
- **Why not Google Sheets:** no constraints, API quotas, and a service account with edit rights on community data.
- **Why not Postgres (yet):** it needs a server to run, back up and pay for, and the app has one container and a few moderators. The [production-readiness plan](../production_readiness.md) names the trigger: move to managed Postgres before running several app replicas.
- **Cost accepted:** one writer at a time, and one app instance.

### ELT: load the raw snapshot first, transform on read

- **Why:** saving Meetup's response before transforming it means a bug in speaker parsing or series rules can be fixed and re-applied to the same data, and the snapshot doubles as the fallback when the API is down. Transforming before storing would lock mistakes into the stored data.

### Labelled snapshot fallback, not an error page

- **Why:** organizers would rather see yesterday's numbers marked as yesterday's than an error page. The footer always names the source and the time of the last refresh, and a warning appears when the data is over a day old and Meetup can't be reached.
- **Cost accepted:** a visitor can see data up to a day old. The daily schedule keeps the snapshot from getting older than that.

### Show the saved snapshot first, refresh in the background

- **Why:** the first visitor after each deploy, and one a day after that, waited about 2 seconds for Meetup, or much longer when it was down and the retries ran. The snapshot is already on disk and checked, so pages open from it and a background thread refreshes it.
- **Cost accepted:** the visitor who triggers a refresh sees the older data until they reload or click something. One refresh runs at a time, and attempts are at least 15 minutes apart. With nothing saved yet, the first visit still waits.

### Daily refresh inside the app container, not GitHub Actions

- **What happened:** a GitHub Actions job used to fetch the snapshot. It "succeeded" every day but wrote to a throwaway runner's disk, a copy the app never read. It was removed.
- **Why the container:** the job must write to the same bind-mounted `SNAPSHOT_PATH` the app reads. A Dokploy schedule runs inside the app container with the same environment and mounts. `fetch_snapshot.py` exits with status 1 when the API can't be read, so a failed refresh shows as failed.

### Dokploy, not Streamlit Community Cloud

- **Why:** Community Cloud's file system is temporary, so ratings, bookings and sponsor requests would disappear on restart. It also can't run a daily job. Dokploy builds from GitHub, bind-mounts the four databases, runs the schedule and serves a custom domain.
- **Kept working anyway:** reviewed speaker aliases are also committed as a CSV, so a Community Cloud deploy still merges known name variants.

---

## Statistics and analysis

### Median, not mean

- **Live data:** the mean event drew **48.9** RSVPs and the median **36.5**. The largest drew **288**. One unusually big event pulls the mean up by a third and makes "typical" look better than it is. Medians show what a normal event gets, and an outlier can't drive a series' "Growing" status.
- **Cost accepted:** medians ignore how big the hits were. The "What draws a crowd?" section shows the top events separately, so the hits stay visible.

### Same-length period comparison, chosen and stated

- **Options:** all-time totals; year to date; a fixed "last 30 days"; the last N months against the N months before.
- **Why:** all-time totals only grow, so they can't answer "are we doing better now?" A fixed short window is too noisy for a group with 3–4 events a month. Comparing the last 6 or 12 months with the same length before compares like with like, and the 12-month option cancels out seasonality (holidays, the academic year).
- **Why a picker, and why it says which period:** on live data the two periods disagree. The last 6 months are **up 32%** (median 35 vs 26.5), and the last 12 months are **down 21%** (31 vs 39). Showing one silently would mislead. Every ranking on the page (top events, top speakers, weekdays) follows the chosen period, so old hits don't crowd out recent activity.

### Transparent thresholds, not significance tests

- **Rules:** a series is *Growing* or *Slowing* if its median RSVPs moved at least ±15% **and** it held at least 3 events in each period. Otherwise it is *Steady* or *Too few events*. It is *Dormant* after 180 days without an event. A weekday needs at least 8 events to be charted, and at least 10 to be named in a sentence.
- **Why not a t-test or Mann-Whitney test:** the comparisons involve 3–15 events per series per period, with heavy-tailed RSVP counts. Tests at that size have almost no power. They would call nearly everything "not significant", or invite p-hacking across 8 series and 2 periods. Simple rules that a volunteer can read and check, plus an honest "Too few events" label, communicate the uncertainty better. Real example: Community Meetups went from 17 to 31 median RSVPs over 6 months, but on 1 vs 3 events, so the app says "Too few events" and not "Growing".
- **When I'd choose differently:** with dozens of events per group, a bootstrap confidence interval on the median change would be the next step.

### Weekday effect measured within each series (confounding)

- **Problem:** raw averages made Tuesday look like a bad day. But the small, casual Kumustahan & Tambayan hangouts run on Tuesdays. The weekday was standing in for the type of event, a classic confounder (Simpson's-paradox territory).
- **Method:** divide each event's RSVPs by its own series' median, then take the median of those ratios per weekday. 1.0 means "typical for its series".
- **Result:** on the last 24 months, Tuesday events get **0.74×** their series' norm, Friday 0.98×, Saturday 1.00× and Sunday 1.11×. Tuesday really is softer, but by much less than the raw numbers suggested.

### Plain comparisons with one-sentence takeaways, not a composite score

- **What was removed:** an earlier "Community Pulse" score was a weighted sum: 25% members/5,000, 25% upcoming events/6, 30% average attendance/80, 20% momentum. On today's data it reads "49 · Steady".
- **Why remove it:** the weights and targets were arbitrary, a single number doesn't say what to do, and it crashed when there were no past events. Organizers think in questions ("Is DataMasters slowing?"), so the Insights page is built around five questions. Each opens with a computed sentence: *"43 events in the last 12 months, against 51 in the 12 months before. The median event had 31 RSVPs, down 21% from 39."*

### Call them RSVPs

- **Why:** Meetup's number is people who said yes, not people who came. Labelling it "attendance" would overstate turnout, especially for free online events. Every label says RSVPs.

### Estimated membership history, drawn differently

- **Problem:** Meetup only exposes today's member count. Daily recording started late in 2026.
- **Choice:** rebuild earlier months from the "Joined Group on" dates in Meetup's member export, commit only the monthly totals, draw them as lighter bars, and let real recorded counts replace them.
- **Cost accepted:** estimates can't see members who left, so they overstate earlier totals slightly. The chart labels them as estimates.

---

## Data quality

### Check the fetch before saving it, not the dashboard afterwards

- **Options:** no checks (trust the API); checks on the dashboard after loading; a tool such as Great Expectations; a small set of checks in pandas before the snapshot is saved.
- **Choice:** `data_quality.py` runs on every live fetch. Errors (no past events, past events lost since the last snapshot, blank or duplicate IDs, unreadable dates, negative RSVPs) stop the save and fail the daily refresh. Warnings (missing RSVP counts, blank titles, a member drop over 5%) are logged and the data is saved.
- **Why:** the snapshot is the fallback when Meetup is down, so a truncated page or a schema change must not overwrite it. Past events only disappear when an organiser deletes one, so comparing the count with the last snapshot catches an incomplete fetch that looks fine row by row. Eleven checks on two small tables don't justify a framework and its configuration.
- **Cost accepted:** the thresholds (5% fewer past events, 5% fewer members) are judgement calls. With a snapshot saved, a failed fetch never reaches the pages.
- **When to choose differently:** with several sources or a warehouse, a declarative tool (dbt tests, Great Expectations) gives shared, documented checks.

### Reviewed aliases, not fuzzy matching

- **What was tried:** an automatic rule that matched speakers by surname, ignoring honorifics. It fixed the real variants ("Kristine Joy Cristobal" / "Kristine Cristobal"). But a side-by-side comparison showed it also merged **different people who share a surname** ("Maria Santos" and "Jose Santos" became one speaker with both people's talks). It was dropped before merging.
- **Choice:** normalise harmless differences (case, accents, punctuation, honorifics, credentials such as MSDS), then merge only variants a moderator has reviewed, through `speakers` and `speaker_aliases` tables. The raw value is kept for audit.
- **Why:** for identity data, a false merge is worse than a missed one. It silently gives one person's record to someone else. A small manual review step beats a clever algorithm.

### Series from ordered title rules, not Meetup topics or a classifier

- **Why:** there are 8 known series with recognisable titles. Ordered rules in `series.py`, ending in a "Talks & Workshops" catch-all, are deterministic, readable and unit-tested. Meetup's topics are optional and inconsistent. A machine-learning classifier would need labelled data and would occasionally misplace an event for reasons nobody could explain.

---

## Security, privacy and integrity

### Google sign-in, not a shared password or app accounts

- **Why:** a shared admin password can't tell moderators apart, can't be revoked for one person, and can be guessed. Own accounts would mean storing passwords. Google sign-in (OIDC through `st.login`) gives a verified identity at no cost. Moderators are an allow-list of verified emails, and every status change records who made it and when.
- **Kept as fallback:** `ADMIN_PASSWORD`, limited to 5 tries and then a 5-minute wait per session. It applies only when sign-in isn't configured.

### Store a hash of the identity, not the email

- **Why:** "one rating per person" needs a stable identifier, not personal data. `SHA-256(issuer + subject)` is stable even if the person changes their email. It reveals nothing if the database leaks, and it lets ratings stay anonymous. Bookings and sponsor requests do keep an email, because a moderator has to reply.

### Enforce rules in the database, not only in the UI

- **Why:** hiding a button doesn't stop a double click, two tabs, or a race between two requests. The UNIQUE index on ratings, and the pending-request limits checked at write time, hold no matter how the request arrives. The UI messages are just the friendly version of what the database already refuses.

### Per-account limits, not a CAPTCHA

- **Why:** every public form already needs sign-in, so each request is tied to one account. Limits of 3 pending booking requests and 3 new sponsor requests per account cap spam with no extra step for real users. A CAPTCHA would add friction and a third-party script for little gain.

### Escape for the output context

- **Why:** some cards are raw HTML. A speaker name containing `<` must be HTML-escaped there, and Markdown escaping does nothing inside HTML. This was caught and fixed in #44.

---

## UX and front end

### Request headers for mobile detection, not a JavaScript probe

- **Before:** a script measured the window and reloaded the page with `?vw=<width>`. It cost every visitor a second page load (a visible flicker about 3 seconds in), on desktops too, just to set the default of one switch.
- **After:** the server already receives `Sec-CH-UA-Mobile` (Chromium) and the User-Agent ("Mobi" for Safari and Firefox) through `st.context.headers`. **Page loads per first visit went from 2 to 1**, and phones still get compact tables.
- **Cost accepted:** tablets and narrow desktop windows get the desktop default. They can flip the switch.

### Versioned widget keys to reset a form, not deleting session state

- **Why:** after a successful sponsor request, deleting the fields' session state looked right in the test runner, but the real browser sent the old values back, so a second click saved a duplicate. Giving the fields new keys after each request (`sponsor_<version>_<field>`) makes Streamlit draw a fresh form. This was verified in Chromium: one row per Send.

### One light theme, not light + dark

- **Why:** custom HTML cards, the calendar and Plotly charts each needed separate tuning per theme, and dark mode made some unreadable. For a small tool, one theme checked for contrast (text at least 4.5:1, chart colours at least 3:1) is worth more than two half-tested ones.

### Return to the page where sign-in started

- **Problem:** `st.login()` always lands back on `/` after Google.
- **Choice:** a 10-minute cookie holding only a page name, taken from a fixed allow-list (so it can't redirect anywhere else), read on the home page and then cleared. It holds no user data.

### Reuse the bookings database for sponsor requests

- **Why:** production already bind-mounts and backs up `event_bookings.db`. A new table there meant no new mount, environment variable or backup job. A new file would have needed all three, and a missed mount silently loses data on the next deploy.

---

## Engineering process

### One branch and one PR per change, gated by CI

- Every change goes through a PR. CI runs ruff (lint), black (format), mypy (types) and pytest. **black, not `ruff format`:** both are fine formatters, but CI enforces black, and running a different formatter rewrites unrelated lines and buries the real diff.

### AppTest + Playwright, not unit tests alone

- **Why:** unit tests cover the pure logic. AppTest runs each real page in-process with the network blocked, so a missing column or a broken page fails CI. AppTest has no browser, though, so behaviour like iframes, reloads and form resets is checked in headless Chromium before merging UI changes. Several real bugs were found only that way (see [05](05_CHALLENGES_AND_LEARNINGS.md)).

### Dependency audits

- `pip-audit` runs before dependency changes. Known-vulnerable packages were updated in #31. Pillow 13 was held back while Streamlit required `pillow<13`, with the real exposure written down instead of forcing the upgrade, and followed once Streamlit allowed it.
