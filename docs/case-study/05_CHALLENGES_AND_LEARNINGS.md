# 05 · Challenges and learnings

The problems that took real effort: how each was found, what fixed it, and what it taught. They are grouped by the kind of problem.

## Data

### Speaker names are messy real-world data

**Problem:** the leaderboard counts talks per speaker, but names are free text on Meetup. One person appeared as `Maria Santos`, `M. Santos` and `Dr. Maria Santos, MSDS`. Co-speakers were joined with commas, `and` or `&`, and some events said `nan` or `-`. The result was split counts, credentials counted as people, and junk rows.

**Fix:** a parser that splits co-speakers, keeps credentials attached, drops placeholders, and normalises case, accents, punctuation and honorifics. On top of that, a table of reviewed aliases maps each approved variant to a stable `speaker_id`. An automatic surname-matching version was built first, then dropped when testing showed it merged different people with the same surname.

**Learning:** test a matching rule against cases that *should not* match, not only the ones that should. For identity data, being correct beats being automatic.

### Rankings that let old hits hide recent activity (#44)

**Problem:** Insights compared periods, but its speaker cards and weekday chart used all-time data. People who spoke often years ago filled the top, and old weeknight habits outweighed where crowds go now.

**Fix:** every ranking follows the chosen period. The weekday chart covers the whole compared period, falls back to all time when that is too thin, and says which period it shows. The speaker dropdown lists the latest talk first.

**Learning:** when a page lets people choose a period, every number on it should follow that choice, or say plainly that it doesn't.

### The weekday that looked bad for the wrong reason

**Problem:** raw averages said Tuesday events draw far fewer people. Most Tuesday events, though, are small Tambayan hangouts.

**Fix:** compare each event with its own series' median, then summarise by weekday (see [03](03_DESIGN_DECISIONS.md#weekday-effect-measured-within-each-series-confounding)).

**Learning:** before believing a group difference, ask what else differs between the groups.

### pandas on empty data

**Problem:** a month with no events crashed the calendar's list view. On an empty DataFrame, `groupby().apply().to_dict()` returns column names instead of dates. The old Pulse score also crashed when there were no past events.

**Fix:** guard every transformation with an explicit empty case, and test it.

**Learning:** the empty case is a real case. pandas behaves differently on empty inputs.

## Reliability and operations

### The Meetup API isn't always available

**Fix:** retries with exponential backoff and jitter, honouring `Retry-After` on HTTP 429. Every success is saved as a snapshot, and failures fall back to it with a visible note.

**Learning:** make staleness visible rather than failing outright.

### A scheduled job that succeeded at nothing

**Problem:** a GitHub Actions cron job refreshed the snapshot every day, and it always passed. But it wrote to the runner's disk, which is thrown away after each run. Production never saw the data.

**Fix:** removed the job. A Dokploy schedule now runs `fetch_snapshot.py` inside the app container, against the mounted file, and exits with status 1 when the API can't be read.

**Learning:** a green check only proves the job ran. Check that its output lands where it is used.

### Getting the container to run on Dokploy

**Problem:** the app ran locally but not when deployed. The Dockerfile's exec-form `CMD` hard-coded port 8501, ignoring the platform's `$PORT`, and docker-compose bind-mounted the source over the image.

**Fix:** start through `sh -c` so `${PORT:-8501}` is expanded at runtime, run headless, drop the source mount, add a health check, and bind-mount each SQLite file at the same path its environment variable names.

**Learning:** "works locally" and "works on the platform" are different tests. A path that isn't mounted still works, until the next deploy deletes it.

### Backups are only real if you can restore them

**Fix:** `backup_runtime_data.py` copies each SQLite database through SQLite's online backup API (safe while the app writes), archives them with SHA-256 checksums, keeps 14, and can upload to S3 with encryption. The first restore renamed a new file over each database, which Linux refuses when that file is itself a bind mount, as in production. Restores now check the whole archive first, then overwrite each database in place.

**Learning:** copying a live SQLite file can capture it mid-write. A backup you've never restored is only a hope.

## Front end (Streamlit in a real browser)

### Phone detection that never worked, then a fix that cost every visitor (#24, #46)

**Problem 1:** compact tables never turned on for phones. Streamlit runs `components.html` inside a sandboxed iframe, so the width-measuring script reloaded the iframe (`about:srcdoc?vw=358`), never the page. Listing the page's frames with Playwright revealed it.

**Problem 2:** the fix worked, but it reloaded the page about 3 seconds into every first visit, desktops included, which people saw as a flicker.

**Fix:** use the request headers the server already has (`Sec-CH-UA-Mobile`, User-Agent). Measured page loads per first visit: **2 → 1**.

**Learning:** a feature that runs without errors can still do nothing, so check its effect on the live site at the target device size. Then weigh what a fix costs every visitor against what it buys.

### A sponsor form that sent the same request twice (#48)

**Problem:** after a successful request the fields kept their values, so a second click saved a duplicate. The code cleared the fields' state, and Streamlit's test runner showed them empty, but a real browser sent the old values back.

**Fix:** new widget keys after each request, so Streamlit draws a fresh form. Verified in Chromium: one row per Send.

**Learning:** the test runner has no browser. Check form behaviour in a real one.

### Sign-in sent people back to the home page (#40)

**Problem:** `st.login()` always returns to `/` after Google, so people who signed in to rate an event lost their place.

**Fix:** a short-lived cookie holding only an allow-listed page name, read on the home page and then cleared.

**Learning:** when a framework fixes the redirect, keep the "where to next" on the client.

### HTML that didn't nest, and a calendar below the fold (#21)

**Problem:** the calendar's scoped CSS didn't apply, because each `st.markdown` call renders in its own container, so an opening `<div>` and its closing tag landed in different places. Separately, the grid started 546px down on a 768px laptop screen.

**Fix:** render the wrapper, legend and table as one HTML string. Measure the layout with Playwright, then remove what pushes the grid down: one month picker instead of two inputs, page-specific settings only on their page, and the booking panel beside the grid. The grid's top edge moved from **546 → 345px** on desktop and from **754 → 425px** on a phone.

**Learning:** know how your framework renders things. Measure before deciding what to cut.

### Admin status changes that didn't stick

**Problem:** statuses stored with different capitalisation, or outside the known list, didn't match the dropdown, which then quietly fell back to "Requested".

**Fix:** match case-insensitively, keep unknown stored values selectable, and move the update into a tested function.

**Learning:** a UI can silently rewrite data when stored values don't match what it expects.

## Process

### From one 2,000-line script to a tested package

The app began as one `meetup.py` of more than 2,000 lines. Splitting out pure modules (`metrics`, `insights`, `bookings`, `feedback`, `series`) made them unit-testable. Tests grew from 44 to 249, and later fixes became safe to make.

### Stacked pull requests that merged into the wrong place (#16–#19)

Three stacked PRs each merged into the branch below instead of `main`, because GitHub hadn't retargeted them yet. The live site was missing all three. A single PR (#19) brought the same commits to `main`. Learning: with stacked PRs, merge bottom-up and confirm each one's base branch first, or avoid stacking.

---

## Key learnings

**Technical**
- Separate raw, cleaned and analytics-ready data even in a small app. It makes fixes re-runnable and gives you a free fallback.
- Choose statistics for the sample size you have: medians, same-length comparisons, minimum counts, and an honest "too few" label.
- Put invariants in the database. The UI is only the friendly version.
- Pure functions are what make an app testable. Keep the framework at the edges.

**Product**
- Lead with the question and a one-sentence answer. A chart is the evidence, not the message.
- Label data for what it is ("RSVPs", "estimated", "from snapshot at …").
- Weigh each feature's cost to every visitor (reloads, extra steps) against its benefit.

**Real-world connection**
- This is the same ELT, data-quality, testing and operations work as in a production data team: an external API with rate limits, messy identity data, scheduled loads, backups with restore drills, privacy by design, and CI on every change. It is done at a scale where one person can own all of it, and every trade-off has to be justified.
