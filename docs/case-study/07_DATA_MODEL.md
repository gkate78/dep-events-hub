# 07 · Data model

The app keeps its data in four SQLite files, one per environment variable. Events themselves are not a table: each fetch saves Meetup's response as JSON in the snapshot, and pandas turns it into the event frame described in [01 · Data sources](01_DATA_SOURCES.md#data-dictionary-core-event-fields-after-transformation). The other tables point at events by Meetup's `event_id`.

Every table is created by the app the first time it opens the file (`CREATE TABLE IF NOT EXISTS`), and older files are brought up to date with `ALTER TABLE ... ADD COLUMN`. There is no separate migration step.

## Entity diagram

```mermaid
erDiagram
    EVENT ||--o{ FEEDBACK : "rated in"
    EVENT ||--o| SPEAKER_OVERRIDES : "speaker filled in by"
    EVENT ||--o{ SPONSOR_REQUESTS : "offered support in"
    SPEAKERS ||--o{ SPEAKER_ALIASES : "known as"
    SNAPSHOT ||--|{ EVENT : "payload holds"

    EVENT {
        text event_id PK "Meetup id, in snapshot JSON"
        text title
        timestamp date_time
        int rsvp_yes
    }
    SNAPSHOT {
        text saved_at
        int member_count
        text payload_json
    }
    MEMBER_COUNTS {
        text day PK "Manila date"
        int member_count
        text recorded_at
    }
    FEEDBACK {
        text event_id FK
        real rating "1 to 5"
        text comment
        text submitted_at
        text rater_key "hash, UNIQUE with event_id"
    }
    SPEAKER_OVERRIDES {
        text event_id FK
        text canonical_speakers
    }
    SPEAKERS {
        text speaker_id PK
        text canonical_name
        text created_at
    }
    SPEAKER_ALIASES {
        text alias_key PK "normalised name"
        text speaker_id FK
        text raw_name
        text source
        text reviewed_at
    }
    EVENT_BOOKINGS {
        text requested_datetime
        int duration_minutes
        text speaker_name
        text email
        text status
        text requester_key
    }
    SPONSOR_REQUESTS {
        int id PK
        text event_id FK "empty = any event"
        text organisation
        text email
        text status
        text requester_key
    }
```

`EVENT_BOOKINGS` has no link to an event: a booking is a request for a time slot, and conflicts are found by comparing times with existing events and bookings, not by key.

## Files and tables

| File (environment variable) | Tables | Written by |
|---|---|---|
| `SNAPSHOT_PATH` | `snapshot`, `member_counts` | Every successful Meetup fetch; `fetch_snapshot.py` daily |
| `FEEDBACK_DATA_PATH` | `feedback` | Signed-in attendees on the Feedback page |
| `SPEAKER_OVERRIDES_PATH` | `speaker_overrides`, `speakers`, `speaker_aliases` | Organizers, by SQL (see the README) |
| `EVENT_BOOKINGS_PATH` | `event_bookings`, `sponsor_requests` | Speakers and sponsors through the forms; moderators on the Admin page |

## Table dictionary

### `snapshot` (in `SNAPSHOT_PATH`)

| Column | Type | Description | Rule / notes |
|---|---|---|---|
| `saved_at` | TEXT (ISO time) | When the fetch was saved | Shown in the footer as the last refresh; decides when a background refresh is due |
| `member_count` | INTEGER | Group members at fetch time | |
| `payload_json` | TEXT | Upcoming and past events as returned by Meetup | Only the latest row is read |

### `member_counts` (in `SNAPSHOT_PATH`)

| Column | Type | Description | Rule / notes |
|---|---|---|---|
| `day` | TEXT, primary key | Calendar day in Asia/Manila | One row per day; a later fetch that day replaces it |
| `member_count` | INTEGER, not null | Members that day | |
| `recorded_at` | TEXT, not null | When it was recorded | |

### `feedback` (in `FEEDBACK_DATA_PATH`)

| Column | Type | Description | Rule / notes |
|---|---|---|---|
| `event_id` | TEXT | Meetup event rated | Past events only |
| `event_title` | TEXT | Title at the time of rating | Kept so a rating still reads correctly if the event is renamed |
| `rating` | REAL | Stars | 1 to 5, checked before saving |
| `comment` | TEXT | Optional comment | |
| `submitted_at` | TEXT (ISO time) | When it was saved | |
| `rater_key` | TEXT | SHA-256 of the Google issuer and account ID | UNIQUE with `event_id`: one rating per person per event. NULL for ratings saved before sign-in was required; SQLite treats NULLs as distinct |

### `speaker_overrides` (in `SPEAKER_OVERRIDES_PATH`)

| Column | Type | Description | Rule / notes |
|---|---|---|---|
| `event_id` | TEXT | Past event with no speaker on Meetup | Used only when Meetup lists none |
| `canonical_speakers` | TEXT | Speaker name(s) to show | Split like Meetup's field (commas, `and`, `&`) |

### `speakers` and `speaker_aliases` (in `SPEAKER_OVERRIDES_PATH`)

| Table.column | Type | Description | Rule / notes |
|---|---|---|---|
| `speakers.speaker_id` | TEXT, primary key | Stable ID, e.g. `spk_014` | |
| `speakers.canonical_name` | TEXT, not null | Name shown in rankings | |
| `speakers.created_at` | TEXT | When it was added | |
| `speaker_aliases.alias_key` | TEXT, primary key | A name variant | Matched after case, accent, punctuation, honorific and credential normalisation |
| `speaker_aliases.speaker_id` | TEXT, not null, FK | The speaker it belongs to | |
| `speaker_aliases.raw_name` | TEXT | The variant as written | |
| `speaker_aliases.source` | TEXT | Where it came from (`Meetup`, `Manual review`) | |
| `speaker_aliases.reviewed_at` | TEXT | When a person approved it | Only reviewed aliases merge; there is no fuzzy matching |

The committed [`speaker_aliases.csv`](../../src/dep_events_hub/speaker_aliases.csv) seeds the same aliases; the database wins when both define a name.

### `event_bookings` (in `EVENT_BOOKINGS_PATH`)

| Column | Type | Description | Rule / notes |
|---|---|---|---|
| `requested_datetime` | TEXT | Requested start | Naive times are read as `DEP_EVENT_TZ` (Asia/Manila) |
| `duration_minutes` | INTEGER | Length of the slot | Used for conflict checks |
| `speaker_name`, `email` | TEXT | Who is speaking | Email is the speaker's Google email, or typed by a moderator |
| `talk_title`, `talk_summary` | TEXT | The talk | |
| `preferred_format`, `availability_notes` | TEXT | Online or in person, other notes | |
| `status` | TEXT | `Requested`, `Approved`, `Tentative`, `Confirmed` or `Cancelled` | `Requested` and `Tentative` count as pending: at most 3 future pending requests per account |
| `submitted_at` | TEXT | When it was sent | |
| `updated_by`, `updated_at` | TEXT | Last moderator to change the status, and when | `shared password` when the legacy password was used |
| `requester_key` | TEXT | Same hash as `rater_key` | Enforces the per-account limit |

### `sponsor_requests` (in `EVENT_BOOKINGS_PATH`)

| Column | Type | Description | Rule / notes |
|---|---|---|---|
| `id` | INTEGER, primary key | Request number | Autoincrement |
| `event_id`, `event_title`, `event_datetime` | TEXT | The event offered for | Empty `event_id` means any upcoming event |
| `organisation`, `contact_name`, `email` | TEXT, not null | Who is offering | |
| `offers` | TEXT | Venue, food and drinks, prizes, swag, funding, speakers and mentors | |
| `message` | TEXT | Free text | Length limits checked before saving |
| `status` | TEXT, not null | `New`, `Contacted`, `Accepted` or `Declined` | At most 3 `New` requests per account |
| `submitted_at` | TEXT, not null | When it was sent | |
| `updated_by`, `updated_at` | TEXT | Last moderator change | |
| `requester_key` | TEXT | Same hash as `rater_key` | |

## Why not a star schema

A warehouse would model this as facts and dimensions. Here the only fact is the event (with its RSVP count), there are about a hundred of them, and every page reads the whole history at once, so pandas over one JSON snapshot is simpler and fast enough ([03 · pandas, not dbt + a warehouse](03_DESIGN_DECISIONS.md#pandas-not-dbt--a-warehouse-clickhouse-bigquery)). The SQLite tables are operational records for the forms, not an analytics model. If registration data is joined in later ([06 · Future enhancements](06_LIMITATIONS_AND_NEXT_STEPS.md#c-future-enhancements)), a fact table of events with series, speaker and date dimensions in dbt becomes the natural next step.
