# Calendar, feedback and booking features

## 🎯 Overview
This document describes the community calendar, feedback, booking, and moderator workflow in DEP Events Hub.
The app uses a fixed light Streamlit theme so the interface stays readable on devices that prefer dark mode.

### ✅ What’s included

- **Month-grid community calendar** with events placed by date.
- **Per-event cards** include:
  - Event title (clickable), date/time
  - Speaker name(s)
  - Online vs In-person indicator
  - Feedback call-to-action link when `FEEDBACK_FORM_URL` is set
- **Feedback indicators**:
  - Daily badge in calendar (`💬 avg`) when ratings exist
  - Event-level `⭐ avg` rating shown per event
- **Community feedback page**:
  - In-app rating form for each event
  - Rating requires Google sign-in; each person can rate an event once
  - Summary stats and recent submissions from the configured feedback store
- **Compact layout**: one month picker (from the oldest event to a year ahead) and a Month Grid / List switch sit in one row above the grid, and the booking panel sits beside the calendar on wide screens and below it on phones, so the calendar shows without scrolling.
- **View switch**:
  - Month Grid (the default on every screen; booking dates are only here)
  - List view
- **Booking request support**:
  - Popup booking form for speaker slots on available calendar dates
  - Speakers sign in with Google to request a slot; the request uses their Google email, and each account may have up to 3 requests waiting for review
  - Signed-in moderators can book for a speaker by entering the speaker's email
  - Moderators are emailed about each new request; speakers get a confirmation and an email when the status changes (Gmail SMTP or Mailjet, see the README)
  - Form entries are preserved on invalid submission, and typed emails are validated before save
- **Moderator booking management**:
  - The Admin page is available when Google sign-in with `MODERATOR_EMAILS`, or `ADMIN_PASSWORD`, is configured
  - Moderators sign in on the Admin page itself; the app has no sidebar
  - Signed-in moderators can filter booking requests and persist status changes
- **Success snapshot** from the persisted feedback store: top events by average rating.

## ⚙️ Configuration

Set these environment variables (or Streamlit secrets):

- `MEETUP_TOKEN` – Meetup GraphQL token
- `FEEDBACK_FORM_URL` – Optional external feedback form URL (default empty)
- `FEEDBACK_DATA_PATH` – Feedback store path on persistent deploy storage (default: `data/feedback.db`; ratings are saved only to SQLite, a legacy CSV is read-only)
- `EVENT_BOOKINGS_PATH` – Booking request storage path (default: `data/event_bookings.db`). The same SQLite file holds sponsor requests in a `sponsor_requests` table.
- `ADMIN_PASSWORD` – Optional password that enables moderator access to the Admin page
- `DEP_EVENT_DURATION_MINUTES` – Default existing Meetup event conflict window in minutes (default: `120`)
- `DEP_EVENT_TZ` – Time zone used for display and naive booking datetimes (default: `Asia/Manila`)

## 🧭 How feedback works

1. When `FEEDBACK_FORM_URL` is set, each event includes an external feedback link with `event_id` and `title` query parameters.
2. The built-in Feedback page writes submissions to the configured feedback store with columns:
   - `event_id`
   - `event_title`
   - `rating`
   - `comment` (optional)
   - `submitted_at`
   - `rater_key` (hash of the rater's Google account ID; no email is stored)
3. Rating requires Google sign-in (`[auth]` in `.streamlit/secrets.toml`). A UNIQUE index on
   `(event_id, rater_key)` lets each person rate an event once, including when two
   submissions arrive at the same time. Events the person has rated are left out of the form.
4. The app computes average rating per event and displays:
   - Day-level badge in calendar
   - Event-level star summary in card
   - Summary table under calendar

## 🧪 Validation commands

```bash
make check   # ruff, black --check, mypy and pytest, the same as CI
make run     # streamlit run streamlit_app.py
```

## 📌 Notes

The current default runtime stores are SQLite `.db` files under `data/`. CSV paths remain supported for legacy deployments.
