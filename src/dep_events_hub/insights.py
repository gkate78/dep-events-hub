"""Calculations behind the Insights page. Pure pandas, no Streamlit.

Every comparison is between two windows of equal length: the most recent
``months`` before ``now`` and the ``months`` before that. Each event's
"attendance" is its Meetup RSVP count (people who said yes), not a check-in
count, and is summarised with medians so a few very large events do not
dominate. User-facing text calls it RSVPs.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd

from .series import SERIES, series_for_title

EVENT_TZ = "Asia/Manila"
DORMANT_AFTER_DAYS = 180
CHANGE_THRESHOLD = 0.15  # +/-15% median attendance counts as growing or slowing
MIN_EVENTS_TO_COMPARE = 3  # per window, before a series is called growing or slowing
MIN_EVENTS_PER_WEEKDAY = 8  # to show a weekday in the chart
MIN_EVENTS_FOR_WEEKDAY_TAKEAWAY = 10  # to name a weekday in the sentence
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


@dataclass(frozen=True)
class Window:
    now: pd.Timestamp
    months: int

    @property
    def recent_start(self) -> pd.Timestamp:
        return self.now - pd.DateOffset(months=self.months)

    @property
    def prior_start(self) -> pd.Timestamp:
        return self.now - pd.DateOffset(months=2 * self.months)

    def label(self) -> str:
        return f"last {self.months} months"


def make_window(months: int, now: Any = None) -> Window:
    stamp = pd.Timestamp.now(tz=EVENT_TZ) if now is None else pd.Timestamp(now)
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize(EVENT_TZ)
    return Window(now=stamp.tz_convert(EVENT_TZ), months=months)


def prepare_events(df_past) -> pd.DataFrame:
    """Past events with a parsed local time, numeric attendance and a series name."""
    columns = ["Event ID", "Event Title", "Event URL", "when", "attendance", "series"]
    if df_past is None or df_past.empty:
        return pd.DataFrame(columns=columns)
    out = df_past.copy()
    out["when"] = pd.to_datetime(out["Date and Time"], errors="coerce", utc=True).dt.tz_convert(
        EVENT_TZ
    )
    out["attendance"] = pd.to_numeric(out.get("No. of Attendees"), errors="coerce")
    out["series"] = [series_for_title(title).name for title in out["Event Title"]]
    for column in ("Event ID", "Event URL"):
        if column not in out.columns:
            out[column] = ""
    return out.dropna(subset=["when"]).sort_values("when").reset_index(drop=True)


def _recent(events: pd.DataFrame, window: Window) -> pd.DataFrame:
    return events[(events["when"] > window.recent_start) & (events["when"] <= window.now)]


def _prior(events: pd.DataFrame, window: Window) -> pd.DataFrame:
    return events[(events["when"] > window.prior_start) & (events["when"] <= window.recent_start)]


def _median(values: pd.Series) -> float | None:
    values = values.dropna()
    return None if values.empty else float(values.median())


def pct_change(new: float | None, old: float | None) -> float | None:
    if new is None or old is None or old == 0:
        return None
    return (new - old) / old


def compare_periods(events: pd.DataFrame, window: Window) -> dict[str, dict[str, Any]]:
    """Headline numbers for the recent window and the one before it."""
    result = {}
    for name, part in (("recent", _recent(events, window)), ("prior", _prior(events, window))):
        result[name] = {
            "events": len(part),
            "median_attendance": _median(part["attendance"]),
            "total_attendance": int(part["attendance"].fillna(0).sum()),
            "active_series": int(part["series"].nunique()),
        }
    return result


def monthly_activity(events: pd.DataFrame, window: Window) -> pd.DataFrame:
    """Events and median attendance per calendar month, per series, over both windows."""
    part = events[(events["when"] > window.prior_start) & (events["when"] <= window.now)].copy()
    if part.empty:
        return pd.DataFrame(columns=["month", "series", "events", "median_attendance"])
    part["month"] = part["when"].dt.tz_localize(None).dt.to_period("M").dt.to_timestamp()
    return (
        part.groupby(["month", "series"], as_index=False)
        .agg(events=("Event Title", "size"), median_attendance=("attendance", "median"))
        .sort_values(["month", "series"])
    )


def monthly_median_attendance(events: pd.DataFrame, window: Window) -> pd.DataFrame:
    part = events[(events["when"] > window.prior_start) & (events["when"] <= window.now)].copy()
    if part.empty:
        return pd.DataFrame(columns=["month", "median_attendance", "events"])
    part["month"] = part["when"].dt.tz_localize(None).dt.to_period("M").dt.to_timestamp()
    return part.groupby("month", as_index=False).agg(
        median_attendance=("attendance", "median"), events=("Event Title", "size")
    )


def series_status(recent_n: int, prior_n: int, change: float | None, last_held, window) -> str:
    if last_held is None or last_held < window.now - pd.Timedelta(days=DORMANT_AFTER_DAYS):
        return "Dormant"
    if prior_n == 0:
        return "New"
    if recent_n < MIN_EVENTS_TO_COMPARE or prior_n < MIN_EVENTS_TO_COMPARE or change is None:
        return "Too few events"
    if change >= CHANGE_THRESHOLD:
        return "Growing"
    if change <= -CHANGE_THRESHOLD:
        return "Slowing"
    return "Steady"


def series_scorecard(events: pd.DataFrame, window: Window) -> pd.DataFrame:
    """One row per series that has ever run, in ``SERIES`` order."""
    rows = []
    recent, prior = _recent(events, window), _prior(events, window)
    for series in SERIES:
        everything = events[events["series"] == series.name]
        if everything.empty:
            continue
        r = recent[recent["series"] == series.name]
        p = prior[prior["series"] == series.name]
        median_recent, median_prior = _median(r["attendance"]), _median(p["attendance"])
        change = pct_change(median_recent, median_prior)
        last_held = everything["when"].max()
        rows.append(
            {
                "Series": series.name,
                "slug": series.slug,
                "Events (recent)": len(r),
                "Events (before)": len(p),
                "Median RSVPs (recent)": median_recent,
                "Median RSVPs (before)": median_prior,
                "Change": change,
                "Last held": last_held,
                "Status": series_status(len(r), len(p), change, last_held, window),
            }
        )
    return pd.DataFrame(rows)


def top_events(events: pd.DataFrame, window: Window, n: int = 8) -> pd.DataFrame:
    return _recent(events, window).dropna(subset=["attendance"]).nlargest(n, "attendance")


def relative_attendance_by_weekday(events: pd.DataFrame) -> pd.DataFrame:
    """Attendance on each weekday relative to the event's own series median.

    Comparing within series keeps the answer fair: Tuesday looks weak overall only
    because Beginner Tambayan, a small hangout, runs on Tuesdays. Weekdays with
    fewer than ``MIN_EVENTS_PER_WEEKDAY`` events are left out.
    """
    part = events.dropna(subset=["attendance"]).copy()
    part = part[part["attendance"] > 0]
    if part.empty:
        return pd.DataFrame(columns=["weekday", "events", "relative"])
    series_median = part.groupby("series")["attendance"].transform("median")
    part["relative"] = part["attendance"] / series_median
    part["weekday"] = part["when"].dt.day_name()
    grouped = part.groupby("weekday", as_index=False).agg(
        events=("relative", "size"), relative=("relative", "median")
    )
    grouped = grouped[grouped["events"] >= MIN_EVENTS_PER_WEEKDAY]
    grouped["order"] = grouped["weekday"].map(WEEKDAYS.index)
    return grouped.sort_values("order").drop(columns="order").reset_index(drop=True)


def weekday_events(events: pd.DataFrame, window: Window) -> tuple[pd.DataFrame, str]:
    """Weekday comparison over the compared period, or all time when that is too thin.

    Returns the chart rows and the period they cover, for the caption.
    """
    compared = events[(events["when"] > window.prior_start) & (events["when"] <= window.now)]
    by_weekday = relative_attendance_by_weekday(compared)
    if not by_weekday.empty:
        return by_weekday, f"the last {2 * window.months} months"
    return relative_attendance_by_weekday(events), "all time"


def recent_speakers(appearances: pd.DataFrame, window: Window) -> pd.DataFrame:
    """Speakers in the recent window: most talks first, then RSVPs, then latest talk."""
    columns = ["Speaker", "Talks", "Avg RSVPs", "Last talk"]
    if appearances is None or appearances.empty:
        return pd.DataFrame(columns=columns)
    part = appearances.copy()
    part["when"] = pd.to_datetime(part["Date and Time"], errors="coerce", utc=True)
    part["attendance"] = pd.to_numeric(part["No. of Attendees"], errors="coerce")
    start, end = window.recent_start.tz_convert("UTC"), window.now.tz_convert("UTC")
    part = part[(part["when"] > start) & (part["when"] <= end)]
    if part.empty:
        return pd.DataFrame(columns=columns)
    grouped = part.groupby("Speaker Key").agg(
        Speaker=("Canonical Speaker", "first"),
        Talks=("when", "size"),
        avg=("attendance", "mean"),
        last=("when", "max"),
    )
    grouped["avg"] = grouped["avg"].fillna(0)
    grouped = grouped.sort_values(
        ["Talks", "avg", "last", "Speaker"], ascending=[False, False, False, True]
    )
    grouped["Avg RSVPs"] = grouped["avg"].round().astype(int)
    grouped["Last talk"] = grouped["last"].dt.tz_convert(EVENT_TZ).dt.strftime("%b %d, %Y")
    return grouped[columns].reset_index(drop=True)


def speaker_pipeline(appearances: pd.DataFrame) -> pd.DataFrame:
    """Per year: people speaking for the first time and people returning."""
    if appearances is None or appearances.empty:
        return pd.DataFrame(columns=["year", "first_time", "returning"])
    part = appearances.copy()
    part["when"] = pd.to_datetime(part["Date and Time"], errors="coerce", utc=True)
    part = part.dropna(subset=["when"])
    part["year"] = part["when"].dt.tz_convert(EVENT_TZ).dt.year
    first_year = part.groupby("Speaker Key")["year"].min()
    per_year = part.drop_duplicates(["Speaker Key", "year"]).copy()
    per_year["first"] = per_year["Speaker Key"].map(first_year) == per_year["year"]
    out = per_year.groupby("year").agg(
        first_time=("first", "sum"), returning=("first", lambda s: int((~s).sum()))
    )
    return out.reset_index().astype(int)


def invite_back(appearances: pd.DataFrame, window: Window, n: int = 6) -> pd.DataFrame:
    """Past speakers who have not spoken in the recent window, most RSVPs first."""
    columns = ["Speaker", "Talks", "Most RSVPs", "Last spoke"]
    if appearances is None or appearances.empty:
        return pd.DataFrame(columns=columns)
    part = appearances.copy()
    part["when"] = pd.to_datetime(part["Date and Time"], errors="coerce", utc=True)
    part["attendance"] = pd.to_numeric(part["No. of Attendees"], errors="coerce")
    grouped = part.groupby("Speaker Key").agg(
        Speaker=("Canonical Speaker", "first"),
        Talks=("when", "size"),
        best=("attendance", "max"),
        last=("when", "max"),
    )
    cutoff = window.recent_start.tz_convert("UTC")
    grouped = grouped[grouped["last"] <= cutoff]
    grouped = grouped.sort_values(["best", "Talks"], ascending=False).head(n)
    grouped["Most RSVPs"] = grouped["best"].fillna(0).astype(int)
    grouped["Last spoke"] = grouped["last"].dt.tz_convert(EVENT_TZ).dt.strftime("%b %Y")
    return grouped[columns].reset_index(drop=True)


def speaker_coverage(df_past) -> tuple[int, int]:
    """(events with a speaker listed, all past events)."""
    if df_past is None or df_past.empty:
        return 0, 0
    listed = df_past.get("Speakers", pd.Series("", index=df_past.index))
    with_speaker = int((listed.fillna("").astype(str).str.strip() != "").sum())
    return with_speaker, len(df_past)


def ratings_by_series(events: pd.DataFrame, feedback_df) -> pd.DataFrame:
    columns = ["Series", "Average rating", "Ratings", "Events rated", "Events held"]
    if feedback_df is None or feedback_df.empty or events.empty:
        return pd.DataFrame(columns=columns)
    ratings = feedback_df.copy()
    ratings["rating"] = pd.to_numeric(ratings["rating"], errors="coerce")
    ratings["event_id"] = ratings["event_id"].astype(str).str.strip()
    ratings = ratings.dropna(subset=["rating"])
    ids = events.assign(event_id=events["Event ID"].astype(str).str.strip())
    joined = ratings.merge(ids[["event_id", "series"]], on="event_id", how="inner")
    if joined.empty:
        return pd.DataFrame(columns=columns)
    rows = []
    for series in SERIES:
        rated = joined[joined["series"] == series.name]
        if rated.empty:
            continue
        rows.append(
            {
                "Series": series.name,
                "Average rating": round(float(rated["rating"].mean()), 1),
                "Ratings": len(rated),
                "Events rated": rated["event_id"].nunique(),
                "Events held": int((ids["series"] == series.name).sum()),
            }
        )
    return pd.DataFrame(rows, columns=columns)


# ---------------------------------------------------------------- takeaways


def _fmt(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:.0f}" if float(value).is_integer() else f"{value:.1f}"


def _pct(change: float) -> str:
    return f"{abs(change) * 100:.0f}%"


def trend_takeaway(periods: dict[str, dict[str, Any]], window: Window) -> str:
    recent, prior = periods["recent"], periods["prior"]
    if recent["events"] == 0:
        return f"No events were held in the {window.label()}."
    text = (
        f"{recent['events']} events in the {window.label()}, "
        f"against {prior['events']} in the {window.months} months before."
    )
    change = pct_change(recent["median_attendance"], prior["median_attendance"])
    if change is not None:
        direction = "up" if change > 0 else "down"
        text += (
            f" The median event had {_fmt(recent['median_attendance'])} RSVPs, "
            f"{direction} {_pct(change)} from {_fmt(prior['median_attendance'])}."
        )
    return text


def series_takeaway(scorecard: pd.DataFrame) -> str:
    if scorecard.empty:
        return "No series data yet."
    parts = []
    moving = scorecard[scorecard["Status"].isin(["Growing", "Slowing"])].dropna(subset=["Change"])
    if not moving.empty:
        row = moving.loc[moving["Change"].abs().idxmax()]
        direction = "up" if row["Change"] > 0 else "down"
        parts.append(
            f"{row['Series']} RSVPs are {direction} {_pct(row['Change'])} "
            f"(median {_fmt(row['Median RSVPs (recent)'])}, "
            f"was {_fmt(row['Median RSVPs (before)'])})."
        )
    dormant = scorecard[scorecard["Status"] == "Dormant"]["Series"].tolist()
    if dormant:
        names = " or ".join(dormant) if len(dormant) <= 2 else ", ".join(dormant)
        parts.append(f"No {names} sessions in the last {DORMANT_AFTER_DAYS // 30} months.")
    return " ".join(parts) or "Every series is holding steady."


def crowd_takeaway(events: pd.DataFrame, window: Window) -> str:
    recent = _recent(events, window).dropna(subset=["attendance"])
    if recent.empty:
        return f"No RSVP figures for the {window.label()}."
    overall = float(recent["attendance"].median())
    by_series = recent.groupby("series")["attendance"].agg(["size", "median"])
    by_series = by_series[by_series["size"] >= 3]
    if by_series.empty:
        return f"The median event in the {window.label()} had {_fmt(overall)} RSVPs."
    best = by_series["median"].idxmax()
    return (
        f"{best} get the most RSVPs: median {_fmt(by_series.loc[best, 'median'])}, "
        f"against {_fmt(overall)} across all events in the {window.label()}."
    )


def weekday_takeaway(by_weekday: pd.DataFrame) -> str:
    if by_weekday.empty:
        return "Not enough events per weekday to compare yet."
    usual = by_weekday.loc[by_weekday["events"].idxmax()]
    text = f"Most events run on {usual['weekday']} ({int(usual['events'])})."
    solid = by_weekday[by_weekday["events"] >= MIN_EVENTS_FOR_WEEKDAY_TAKEAWAY].copy()
    solid["gap"] = (solid["relative"] - 1).abs()
    solid = solid[solid["gap"] > CHANGE_THRESHOLD]
    if solid.empty:
        return text + " Compared within each series, no weekday stands out."
    row = solid.loc[solid["gap"].idxmax()]
    return text + (
        f" {row['weekday']} events get {row['relative']:.1f}× their series' typical RSVPs "
        f"({int(row['events'])} events), compared within each series."
    )


def monthly_members(history: pd.DataFrame) -> pd.DataFrame:
    """One row per calendar month: the month's last recorded count and its change.

    ``history`` has ``day`` and ``member_count`` (one row per day). Members
    don't join daily, so the Insights page reads growth month by month. The
    current month's count is the latest so far. ``change`` is against the
    previous recorded month and is empty for the first one. ``estimated`` is
    true when the month's count is an estimate rather than a recorded one (see
    ``member_estimates``); history without that column counts as recorded.
    """
    columns = ["month", "day", "member_count", "change", "estimated"]
    if history is None or history.empty:
        return pd.DataFrame(columns=columns)
    part = history.assign(day=pd.to_datetime(history["day"])).dropna(subset=["day"])
    if "estimated" not in part.columns:
        part["estimated"] = False
    part = part.sort_values("day")
    part["month"] = part["day"].dt.to_period("M").dt.to_timestamp()
    monthly = part.groupby("month", as_index=False).last()[
        ["month", "day", "member_count", "estimated"]
    ]
    monthly["member_count"] = monthly["member_count"].astype(int)
    monthly["estimated"] = monthly["estimated"].astype(bool)
    monthly["change"] = monthly["member_count"].diff()
    return monthly[columns].reset_index(drop=True)


def member_growth_takeaway(history: pd.DataFrame) -> str:
    """One sentence on membership by month; ``history`` has day and member_count."""
    monthly = monthly_members(history)
    if monthly.empty:
        return "No member counts recorded yet."
    last = monthly.iloc[-1]
    latest = f"{int(last['member_count']):,} members in {last['month']:%B %Y}"
    if len(monthly) < 2:
        return f"{latest}, the first month recorded. Monthly growth appears from next month."
    prev = monthly.iloc[-2]
    change = int(last["change"])
    text = f"{latest}, {_signed_members(change)} from {prev['month']:%B %Y}."
    if len(monthly) > 2:
        first = monthly.iloc[0]
        total = int(last["member_count"]) - int(first["member_count"])
        text += f" {_signed_members(total).capitalize()} since {first['month']:%B %Y}."
    return text


def _signed_members(change: int) -> str:
    if change == 0:
        return "no change"
    return f"{'up' if change > 0 else 'down'} {abs(change):,}"


def speaker_takeaway(pipeline: pd.DataFrame, appearances: pd.DataFrame) -> str:
    if pipeline.empty or appearances is None or appearances.empty:
        return "No speakers are listed on past events yet."
    latest = pipeline.iloc[-1]
    talks = appearances.groupby("Speaker Key").size()
    return (
        f"{int(latest['first_time'])} people spoke for the first time in {int(latest['year'])}. "
        f"{int((talks >= 2).sum())} of {len(talks)} speakers have spoken more than once."
    )


# --- Home page highlights: recent activity only, so old hits don't crowd out new ---

HOME_WINDOW_MONTHS = 6


@dataclass(frozen=True)
class Highlight:
    """One card on the home page. ``event`` is the event row when the card names one."""

    label: str
    value: str
    detail: str
    event: dict[str, Any] | None = None


def first_time_speakers(appearances: pd.DataFrame, window: Window) -> pd.DataFrame:
    """People whose first talk was in the recent window, most recent first."""
    columns = ["Speaker", "when"]
    if appearances is None or appearances.empty:
        return pd.DataFrame(columns=columns)
    part = appearances.copy()
    part["when"] = pd.to_datetime(part["Date and Time"], errors="coerce", utc=True)
    part = part.dropna(subset=["when"])
    first = part.sort_values("when").drop_duplicates("Speaker Key", keep="first")
    start, end = window.recent_start.tz_convert("UTC"), window.now.tz_convert("UTC")
    new = first[(first["when"] > start) & (first["when"] <= end)]
    new = pd.DataFrame({"Speaker": new["Canonical Speaker"], "when": new["when"]})
    return new.sort_values("when", ascending=False)[columns].reset_index(drop=True)


def _trend_highlight(events: pd.DataFrame, window: Window) -> Highlight:
    periods = compare_periods(events, window)
    recent, prior = periods["recent"], periods["prior"]
    label = "RSVPs per event"
    if recent["events"] == 0:
        return Highlight(label, "No events", f"None held in the {window.label()}.")
    median = recent["median_attendance"]
    value = f"{_fmt(median)} median" if median is not None else f"{recent['events']} events"
    detail = f"{recent['events']} events in the {window.label()}"
    change = pct_change(median, prior["median_attendance"])
    if change is not None:
        direction = "up" if change > 0 else "down"
        detail += (
            f", {direction} {_pct(change)} from {_fmt(prior['median_attendance'])} "
            f"in the {window.months} months before"
        )
    return Highlight(label, value, detail + ".")


def _crowd_highlight(events: pd.DataFrame, window: Window) -> Highlight:
    label = "Biggest recent crowd"
    top = top_events(events, window, n=1)
    if top.empty:
        return Highlight(label, "n/a", f"No RSVP figures for the {window.label()}.")
    row = top.iloc[0]
    detail = f"{int(row['attendance']):,} RSVPs on {row['when']:%b %d, %Y} · {row['series']}"
    return Highlight(label, "", detail, event=row.to_dict())


def _series_highlight(events: pd.DataFrame, window: Window) -> Highlight:
    label = "Series on the move"
    card = series_scorecard(events, window)
    if card.empty:
        return Highlight(label, "n/a", "No series data yet.")
    growing = card[card["Status"] == "Growing"].dropna(subset=["Change"])
    if not growing.empty:
        row = growing.loc[growing["Change"].idxmax()]
        return Highlight(
            label,
            str(row["Series"]),
            f"Median RSVPs up {_pct(row['Change'])}, from {_fmt(row['Median RSVPs (before)'])} "
            f"to {_fmt(row['Median RSVPs (recent)'])}.",
        )
    new = card[card["Status"] == "New"]
    if not new.empty:
        row = new.iloc[0]
        held = int(row["Events (recent)"])
        count = f"{held} event{'s' if held != 1 else ''}"
        first_held = events.loc[events["series"] == row["Series"], "when"].min()
        if first_held > window.prior_start:
            detail = f"New in the {window.label()}: {count} so far."
        else:
            detail = (
                f"Back after a break: {count} in the {window.label()}, "
                f"none in the {window.months} months before."
            )
        return Highlight(label, str(row["Series"]), detail)
    active = card[card["Events (recent)"] > 0]
    if active.empty:
        return Highlight(label, "Quiet", f"No series ran in the {window.label()}.")
    row = active.loc[active["Events (recent)"].idxmax()]
    return Highlight(
        label,
        str(row["Series"]),
        f"The busiest series, with {int(row['Events (recent)'])} events in the "
        f"{window.label()}. No series grew its RSVPs by more than {_pct(CHANGE_THRESHOLD)}.",
    )


def _speaker_highlight(appearances: pd.DataFrame, window: Window) -> Highlight:
    label = "New speakers"
    new = first_time_speakers(appearances, window)
    if new.empty:
        return Highlight(label, "0", f"No first-time speakers in the {window.label()}.")
    names = new["Speaker"].head(3).tolist()
    more = len(new) - len(names)
    listed = ", ".join(names) + (f" and {more} more" if more > 0 else "")
    return Highlight(label, str(len(new)), f"First talks in the {window.label()}: {listed}.")


def home_highlights(
    events: pd.DataFrame, appearances: pd.DataFrame, window: Window
) -> list[Highlight]:
    """The home page's cards: how events are doing lately, not of all time."""
    return [
        _trend_highlight(events, window),
        _crowd_highlight(events, window),
        _series_highlight(events, window),
        _speaker_highlight(appearances, window),
    ]
