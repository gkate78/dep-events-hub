# 00 · Project overview

## Problem and context

**Business question:** How can DEP's volunteer organizers see, in one place, how the community's events are doing and what to do next, and run the speaker, feedback and sponsor work that Meetup doesn't support?

**What problem was being solved?**
Data Engineering Pilipinas is a volunteer-run community of about 6,400 Meetup members. It has held over a hundred events since 2023 across several series: DataMasters, AI Study Group, Open Track, DEB Learning Sessions, Data Presenters Online, Kumustahan & Tambayan, Community Meetups, and one-off talks and workshops. All of it lives on Meetup, which has three gaps for organizers:

1. **No history view.** Meetup lists events one at a time. Nobody could say whether attendance was rising or falling, which series were fading, or which weekday works best, without copying data into a spreadsheet by hand.
2. **No series.** Meetup doesn't know that "DataMasters Session 12" and "DataMasters: dbt in practice" belong together, so series-level questions were impossible.
3. **No community workflows.** Speakers asked for slots in chat threads. Feedback was scattered across Google Forms. Organisations offering to sponsor had no place to do it. Moderators had no shared record of who approved what.

**Who is the user?**

| User | What they need |
|---|---|
| Organizers and moderators | Trends, series health, who to invite back; review booking and sponsor requests with an audit trail |
| Speakers | See the schedule, request a slot without clashing with other events |
| Members and attendees | Find the next event in a series, rate events they attended |
| Sponsors | Offer a venue, food, prizes, swag, funding or mentors for an event |

**Why does it matter?**
Volunteer time is the community's scarcest resource. Decisions like "keep running this series?", "move it to Saturday?" or "who should we ask to speak again?" used to depend on memory. One page that answers them with the community's own data, and says when the data is too thin to answer, lets a small team plan with evidence instead of guesses.

## Data and approach

The app is an **ELT pipeline plus an analytics layer plus a small transactional app**, all in one Python package (details in [02](02_ARCHITECTURE_AND_PIPELINE.md)).

1. **Extract:** GraphQL queries pull upcoming events, the full paginated past-event history and the member count from the Meetup API. Requests retry with exponential backoff and honour `Retry-After` on rate limits.
2. **Load:** every successful fetch is saved as a snapshot in SQLite, and the day's member count goes into a `member_counts` table. A daily scheduled job does this even when nobody visits.
3. **Transform:** pandas turns the raw events into analytics-ready tables. It splits co-speakers, resolves name variants through reviewed aliases, assigns each event to a series by title rules, and converts times to Manila.
4. **Analyse and serve:** pure functions in `insights.py` compute period comparisons, series statuses, crowd and speaker views, and one-sentence takeaways. Streamlit renders them with Plotly charts.
5. **Collect:** bookings, ratings and sponsor requests are written to SQLite. The database enforces the rules, and moderators review the requests on an Admin page.

**Data used:** the Meetup GraphQL API (events, RSVPs, speakers, member count); Meetup's member export, used once to estimate membership before daily recording began; and the app's own databases (ratings, bookings, sponsor requests, reviewed speaker aliases). See [01](01_DATA_SOURCES.md).

## Key insights (live data, 18 December 2026)

- **The picture depends on the period, so the app always states the period.** Over the last 6 months, 23 events against 20 before, with median RSVPs **up 32%** (35 vs 26.5). Over the last 12 months, 43 events against 51 before, with median RSVPs **down 21%** (31 vs 39). Both are true. The recent half-year recovered from a weaker stretch, but the year as a whole is below the year before. This is why every number on the Insights page sits next to the same-length period before it.
- **Talks & Workshops draw the biggest crowds:** a median of 60 RSVPs over the last 12 months, against 31 across all events. The single biggest event drew 288.
- **DataMasters, the flagship series, is slowing on a 12-month view.** It ran about as often (15 events vs 16), but median RSVPs fell from 42.5 to 28. Over the last 6 months it is steady (26.5 vs 30, inside the ±15% band).
- **Kumustahan & Tambayan is growing,** with median RSVPs up from 10 to 13. **AI Study Group and Data Presenters Online are dormant** (nothing in 180 days). **DEB Learning Sessions and Open Track are new** this year, and DEB opened strong with a median of 45.
- **Saturday is DEP's day:** 55 of the 86 charted events in the last 24 months fell on a Saturday. Compared within each series, Tuesday events get about **0.74×** their series' usual RSVPs and Sunday about **1.11×**. The within-series comparison matters: Tuesday looks much worse in raw numbers only because the small Tambayan hangouts run on Tuesdays.
- **Speaker data is thin:** only 35 of 114 past events name a speaker on Meetup. Speaker rankings are therefore a floor, not a census, and the page says so.

## Results

- One public site replaces manual spreadsheet work: a landing page with recent highlights, Events with series filters, a question-led Insights page, a Booking Calendar, Feedback, Sponsor and Admin.
- **Reliability:** the site keeps working when Meetup is down (snapshot fallback with a visible "data from" note), refreshes daily on a schedule, and has checksummed backups with a written restore runbook.
- **Data integrity:** one rating per person per event and the per-account pending limits are enforced by the database, not only hidden in the UI. Sign-in identity is stored as a hash, never as an email or name.
- **Engineering quality:** 249 automated tests, including page tests that run every Streamlit page without network access. CI runs lint, formatting, type and test checks on every change. Dependency audits fixed all known-vulnerable packages.
- **Measured UX fixes:** the booking calendar's top edge moved from 546px to 345px on a laptop (from 754px to 425px on a phone), so the month fits on screen. Each first visit dropped from 2 page loads to 1 after the mobile-detection redesign.

## Recommendations for DEP

1. **Invest in what draws crowds.** Talks & Workshops have the highest median RSVPs. The Insights "invite back" list names past speakers whose talks drew the most, who haven't spoken recently.
2. **Look into DataMasters' 12-month dip** before changing its format. It ran as often as the year before, so the drop is in turnout per event, not in frequency.
3. **Decide on the dormant series.** Revive AI Study Group or Data Presenters Online, or retire them so members aren't waiting on them.
4. **Keep the main events on Saturdays.** Use Tuesdays for small, casual formats, where the lower turnout is expected.
5. **Add the speaker to every Meetup event.** Two thirds of events have none, which limits every speaker insight. It's a one-field habit with the biggest data-quality payoff.
6. **Start collecting ratings.** The feedback system is built and enforces fairness, but the "what attendees think" section needs ratings to say anything.
