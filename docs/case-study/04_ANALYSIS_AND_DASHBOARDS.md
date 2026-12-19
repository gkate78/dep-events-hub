# 04 · Analysis and dashboards

For each page: the question it answers, the data behind it, how to read it, the method, and its caveats. Example figures are from live data on 18 December 2026.

---

## Home: "Lately at DEP"

**Tool:** Streamlit · **Data:** snapshot events, `insights.home_highlights` · **Window:** last 6 months

**Main questions:** What is DEP, and what has happened recently?

**How to read:** four highlight cards (the RSVP trend, the biggest recent crowd, the series on the move, new speakers), then a card per series with its next or latest event, and the next events with their format (online or in person). Each series card links to the Events page filtered to that series.

**Why 6 months:** the landing page should feel current. All-time highlights would show the same old hit forever.

---

## Events

**Data:** upcoming and past events · **Filters:** series (`?series=datamasters` opens it filtered)

**Main questions:** What's coming up? What happened in a series?

**How to read:** Upcoming and Past tabs. When nothing is upcoming, the page opens on Past and says so, rather than showing an empty table (#49). Phones get compact tables (detected from request headers). Rated events show their average star rating.

---

## Insights: five questions

**Data:** gold-layer events (`series`, `when`, `attendance`), speaker appearances, ratings, member history · **Control:** *Compare: last 6 / 12 months*, always against the same length of time before

Each section opens with a **computed one-sentence takeaway**, so the reader gets the answer before the chart.

### 1. How are we trending?

| Shows | Method |
|---|---|
| Events, median RSVPs, total RSVPs, active series, with change vs before | `compare_periods`: counts, median, sum, distinct series per window |
| Events per month, stacked by series | `monthly_activity` |
| Median RSVPs per month, dotted line where the window starts | `monthly_median_attendance` |
| Members per month: last count and the change since the month before | `monthly_members`; estimated months in lighter bars |

**Example takeaway (12 months):** *"43 events in the last 12 months, against 51 in the 12 months before. The median event had 31 RSVPs, down 21% from 39."* Switching to 6 months gives *"…23 against 20… up 32% from 26.5."*

**Caveat:** the change is a percentage of the median, so a small series can swing a lot on one event. The thresholds in section 2 guard against reading too much into that.

### 2. Which series are growing or fading?

A scorecard per series: events and median RSVPs in both periods, the change, when it was last held, and a status.

| Status | Rule |
|---|---|
| Dormant | No event in 180 days |
| New | No events in the earlier period |
| Too few events | Fewer than 3 events in either period |
| Growing / Slowing | Median RSVPs moved ≥ +15% / ≤ −15% |
| Steady | Otherwise |

**Live, 12 months:** Talks & Workshops *Steady* (60 vs 65.5) · DataMasters *Slowing* (28 vs 42.5, with 15 vs 16 events) · Kumustahan & Tambayan *Growing* (13 vs 10) · DEB Learning Sessions and Open Track *New* · AI Study Group and Data Presenters Online *Dormant* · Community Meetups *Too few events*.

A timeline below plots every event by series, with dot size = RSVPs.

### 3. What draws a crowd?

| Shows | Method |
|---|---|
| Best-attended events in the window | `top_events`: top 8 by RSVPs |
| RSVPs by weekday, **relative to each event's own series** | `relative_attendance_by_weekday`: RSVPs ÷ series median, then the median ratio per weekday; weekdays need ≥ 8 events |

**Live:** most events run on Saturday (55 in 24 months). Tuesday events get **0.74×** their series' typical RSVPs, and Sunday events **1.11×**.

**Why relative:** the raw weekday chart mixed up the day with the type of event (small hangouts run on Tuesdays). The ratio compares each event only with others in its series. If the compared period is too thin, the chart falls back to all time and the caption says which period it shows.

### 4. Who's speaking?

| Shows | Method |
|---|---|
| First-time vs returning speakers per year | `speaker_pipeline`: a speaker's first year counts as first-time |
| Past speakers to invite back | `invite_back`: no talk in the recent window, ranked by their best RSVPs |
| Top speakers for the period | `recent_speakers`: talks in the period, then average RSVPs, with their last talk |
| Speaker coverage | `speaker_coverage`: **35 of 114** past events name a speaker |

**Caveat:** with only a third of events naming a speaker, these rankings are a lower bound. The coverage line is shown so nobody over-trusts them.

### 5. What do attendees think?

Average star rating (1–5) by series and how many events are rated, from the in-app feedback (one rating per signed-in person per event). It shows an empty state until ratings exist.

### Speaker directory

The full leaderboard, plus a dropdown that lists every speaker (latest talk first) with all of their events.

---

## Booking Calendar

**Question:** When can I speak, without clashing with another event?

A month grid of all DEP events and approved bookings, with a list view as an alternative. Signed-in speakers request a slot in a dialog: date, time, duration, talk title and summary, format. The request is checked against existing bookings and against each Meetup event's default 2-hour window. If validation fails, the entered values are kept. Moderators get an email, and the speaker gets a confirmation and later status updates.

---

## Feedback

**Question:** How was the event?

Signed-in attendees rate a past event from 1 to 5 stars, with an optional comment, once per event. The database refuses a second rating. No email or name is stored.

---

## Sponsor

**Question:** How can an organisation support DEP?

Signed-in sponsors pick an upcoming event (or "Any upcoming event"), tick what they offer (venue, food and drinks, prizes or giveaways, swag, funding, speakers or mentors) and add a message. Each account can have up to 3 requests with status New. Moderators get an email with the sponsor as Reply-To, and the sponsor gets a confirmation.

---

## Admin

**Question:** What needs a moderator's decision?

For moderators only (a Google account on the allow-list, or the legacy password). Booking requests move through Requested → Approved / Tentative / Confirmed / Cancelled, and sponsor requests through New → Contacted → Accepted / Declined. Each change records who made it and when. The page also says whether emails are switched on.
