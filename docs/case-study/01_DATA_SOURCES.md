# 01 · Data sources

## Source description

| System | Table / file | Description | Refresh | Owner | Notes |
|---|---|---|---|---|---|
| Meetup GraphQL API | `groupByUrlname.events` (status `ACTIVE`) | Upcoming events: id, title, URL, date and time, online or in person, RSVP yes-count, speaker details | On demand, cached 24 h; daily schedule | Meetup / DEP organizers | First 20 upcoming events |
| Meetup GraphQL API | `groupByUrlname.events` (status `PAST`) | Full past-event history, same fields | Same | Meetup / DEP organizers | Cursor-paginated (`pageInfo.endCursor`) until `hasNextPage` is false |
| Meetup GraphQL API | `groupByUrlname.stats.memberCounts.all` | Total group members today | Same | Meetup | Only the current count; Meetup has no history |
| Snapshot DB (SQLite) | snapshot tables in `SNAPSHOT_PATH` | Last good copy of events and member count, with the time it was saved | Every successful fetch | App | The fallback when the API fails; S3 is an optional backend |
| Snapshot DB (SQLite) | `member_counts` (`day`, `member_count`, `recorded_at`) | One member count per Manila calendar day | Daily, by `fetch_snapshot.py` | App | Builds the history Meetup doesn't keep |
| Meetup member export (CSV) | `member_counts_estimated.csv` (committed) | Monthly member totals rebuilt from "Joined Group on" dates | One-off; refreshed by hand | DEP organizers | Only monthly totals are committed; the export (names, IDs) never enters the repo |
| Speaker overrides DB (SQLite) | `speakers`, `speaker_aliases`, overrides | Canonical speaker IDs, reviewed name variants, speakers for past events missing one | When a moderator reviews a name | DEP organizers | Seeded from the committed `speaker_aliases.csv`; the database wins on conflicts |
| Feedback DB (SQLite) | `feedback` | One rating (1–5) and optional comment per person per past event | When a signed-in attendee rates | App users | UNIQUE index on `(event_id, rater_key)`; `rater_key` is a hash, not an email |
| Bookings DB (SQLite) | event bookings | Speaker slot requests: time, duration, talk, format, status, who changed it and when | When a speaker requests or a moderator updates | App users / moderators | Up to 3 pending requests per account |
| Bookings DB (SQLite) | `sponsor_requests` | Sponsor offers: event, organisation, contact, offers, message, status, audit fields | When a signed-in sponsor sends | App users / moderators | Same database file as bookings, so it needs no new mount or backup job |

## Data dictionary: core event fields after transformation

| Field | Type | Meaning | Caveats |
|---|---|---|---|
| `Event ID` | text | Meetup's event id | Stable key for ratings, overrides and bookings |
| `Event Title` | text | As written on Meetup | Drives series assignment, so a renamed event can change series |
| `Date and Time` | timestamp (UTC, shown in Asia/Manila) | Event start | All "per month", "per day" and "per weekday" logic uses Manila time |
| `Online?` | Yes / No | From Meetup's `eventType` | |
| `No. of Attendees` | integer | Meetup **RSVP yes-count** | Not check-ins. The app labels it "RSVPs" everywhere so nobody reads it as turnout |
| `Speakers Raw` | text | Speaker text exactly as on Meetup | Kept for audit |
| `Speaker` / `Canonical Speaker` | text | One row per speaker after splitting and alias resolution | Blank when Meetup lists none |
| `series` | category | One of 8 series, assigned by ordered title rules in `series.py` | "Talks & Workshops" is the catch-all |
| `attendance` | float | Numeric RSVPs; missing stays missing (not 0) | Medians skip missing values |

## Data quality issues and how they are handled

| Issue | Example | Handling |
|---|---|---|
| Free-text speaker names | `Maria Santos`, `M. Santos`, `Dr. Maria Santos, MSDS` | Normalise case, accents, punctuation, honorifics; keep credentials attached; merge only **reviewed** aliases (see [03](03_DESIGN_DECISIONS.md#reviewed-aliases-not-fuzzy-matching)) |
| Several speakers in one field | `Ana Cruz & Ben Reyes and Carla Lim` | Split on commas, `and`, `&` into separate appearances |
| Placeholder speakers | `nan`, `none`, `null`, `-`, `n/a` | Dropped from rankings; shown blank |
| Missing speakers | 79 of 114 past events list no speaker | Moderators can add an override per event; Insights reports coverage ("35 of 114") so rankings aren't over-trusted |
| RSVPs are not attendance | A free online talk gets many no-show RSVPs | Labelled as RSVPs; compared within series where formats differ |
| No historical member counts | Meetup only exposes today's total | Daily recording from launch; earlier months estimated from join dates and drawn as lighter bars |
| Estimates overcount departures | Join dates don't include people who left | Estimates are labelled as estimates; recorded counts always replace them |
| Upcoming events from later years were dropped | A January event hidden in December | Fixed (#10) with a regression test |
| A bad or incomplete fetch | Meetup returns 100 of 114 past events, or rows without an ID or date | Checked before saving (`data_quality.py`): errors keep the last good snapshot and fail the daily refresh; missing RSVP counts or a member drop over 5% are logged as warnings |
| Empty data | A month with no events, or no upcoming events at all | Every chart and takeaway has an empty state; the Events page opens on Past when nothing is upcoming (#49) |

## Privacy

- The app never stores the email or name of someone who rates an event. Identity is `SHA-256(issuer + subject)` from Google's sign-in token.
- The emails of speakers and sponsors are kept only where a moderator must reply to them (booking and sponsor requests).
- The Meetup member export, which has names and member IDs, is read from outside the repo through a read-only mount. Only monthly totals are committed.
- Runtime databases are excluded from Git and from the Docker build context.
