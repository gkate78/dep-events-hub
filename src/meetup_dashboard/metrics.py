import re
import unicodedata
from collections.abc import Mapping

import pandas as pd

INVALID_SPEAKERS = {"", "-", "nan", "none", "null", "na", "n/a"}
SPEAKER_CREDENTIALS = {
    "cpa",
    "cfa",
    "dba",
    "jd",
    "mba",
    "md",
    "ms",
    "msds",
    "msc",
    "phd",
    "pmp",
}
SPEAKER_HONORIFICS = {"dr", "engr", "mr", "mrs", "ms", "prof"}


def _clean_speaker_name(value):
    if value is None or (isinstance(value, float) and pd.isna(value)):
        text = ""
    else:
        text = str(value)
    text = text.replace("<br/>", "\n").replace("<br>", "\n")
    text = re.sub(r"<[^>]+>", " ", text)
    # Keep Unicode letters in the display value; the identity key later folds
    # accents only for matching.
    text = re.sub(r"[^\w .,'&/-]", " ", text, flags=re.UNICODE)
    text = re.sub(r"\s+", " ", text)
    return text.strip(" -_,.")


def _is_credential(value):
    token = str(value).strip(" .").casefold()
    return token in SPEAKER_CREDENTIALS


def speaker_identity_key(value):
    """Return a conservative comparison key for a single speaker name.

    This is deliberately not a fuzzy matcher: initials and differently spelled
    names remain distinct until an explicitly reviewed alias links them.
    """
    name = _clean_speaker_name(value)
    name = unicodedata.normalize("NFKD", name)
    name = "".join(char for char in name if not unicodedata.combining(char))
    tokens = [token.casefold().strip(".") for token in re.findall(r"[A-Za-z0-9]+", name)]
    while tokens and tokens[0] in SPEAKER_HONORIFICS:
        tokens.pop(0)
    while tokens and tokens[-1] in SPEAKER_CREDENTIALS:
        tokens.pop()
    return " ".join(tokens)


def split_speaker_names(value):
    """Split stored speaker text into person names without treating credentials as names."""
    text = _clean_speaker_name(value)
    if text.casefold() in INVALID_SPEAKERS:
        return []

    chunks = []
    for line_part in re.split(r"[;\n]+", text):
        comma_parts = [part.strip() for part in str(line_part).split(",") if part.strip()]
        merged = []
        for part in comma_parts:
            if merged and _is_credential(part):
                merged[-1] = f"{merged[-1]}, {part.strip()}"
            else:
                merged.append(part)
        chunks.extend(merged)

    names = []
    seen = set()
    for chunk in chunks:
        for part in re.split(r"\s+(?:and|&)\s+", chunk):
            name = _clean_speaker_name(part)
            key = name.casefold()
            if name and key not in INVALID_SPEAKERS and key not in seen:
                seen.add(key)
                names.append(name)
    return names


def build_sparkline(values):
    bars = "▁▂▃▄▅▆▇█"
    clean = [v for v in values if pd.notna(v)]
    if len(clean) < 2:
        return "n/a"
    low = min(clean)
    high = max(clean)
    if high == low:
        return bars[3] * len(clean)
    out = []
    for v in clean:
        idx = int(((v - low) / (high - low)) * (len(bars) - 1))
        out.append(bars[idx])
    return "".join(out)


def safe_metric(series, agg="count"):
    if series is None or series.dropna().empty:
        return 0
    if agg == "count":
        return int(series.dropna().count())
    if agg == "mean":
        return int(series.dropna().mean())
    if agg == "max":
        return int(series.dropna().max())
    if agg == "min":
        return int(series.dropna().min())
    return 0


def clamp(value, lower=0, upper=100):
    return max(lower, min(upper, value))


def speaker_appearances(df, speaker_aliases: Mapping[str, tuple[str, str]] | None = None):
    """One row per (event, speaker), with "Speaker Key" and "Canonical Speaker" resolved.

    Co-speakers are split, credentials are not names, and reviewed aliases merge
    spellings of one person. Returns an empty frame when no speaker is listed.
    """
    if df is None or df.empty or "Speakers" not in df.columns:
        return pd.DataFrame()

    base = df.copy()
    base["No. of Attendees"] = pd.to_numeric(base.get("No. of Attendees"), errors="coerce")
    base["Date and Time"] = pd.to_datetime(base.get("Date and Time"), errors="coerce")
    source_column = "Speakers Raw" if "Speakers Raw" in base.columns else "Speakers"
    base["Speaker"] = base[source_column].apply(split_speaker_names)
    expanded = base.explode("Speaker")
    expanded["Speaker"] = expanded["Speaker"].fillna("").astype(str).str.strip()
    expanded = expanded[~expanded["Speaker"].str.casefold().isin(INVALID_SPEAKERS)]
    if expanded.empty:
        return pd.DataFrame()

    aliases = speaker_aliases or {}

    def resolve_speaker(name):
        identity_key = speaker_identity_key(name)
        match = aliases.get(identity_key)
        if match:
            speaker_id, canonical_name = match
            return str(speaker_id), str(canonical_name)
        # The normalized key automatically handles harmless formatting changes,
        # but never tries to guess that two spellings refer to one person.
        return f"name:{identity_key or str(name).casefold()}", str(name)

    resolved = expanded["Speaker"].apply(resolve_speaker)
    expanded[["Speaker Key", "Canonical Speaker"]] = pd.DataFrame(
        resolved.tolist(), index=expanded.index
    )
    return expanded


def build_speaker_leaderboard(
    df, speaker_aliases: Mapping[str, tuple[str, str]] | None = None, *, latest_first=False
):
    """One row per speaker; most sessions first, or most recent talk first."""
    expanded = speaker_appearances(df, speaker_aliases)
    if expanded.empty:
        return pd.DataFrame(columns=["Speaker", "Sessions", "Avg RSVPs", "Last Session"])
    grouped = expanded.groupby("Speaker Key", as_index=False).agg(
        Speaker=("Canonical Speaker", "first"),
        Sessions=("Event Title", "count"),
        Avg_Attendance=("No. of Attendees", "mean"),
        Last_Session=("Date and Time", "max"),
    )

    grouped["Avg_Attendance"] = grouped["Avg_Attendance"].fillna(0)
    order = ["Sessions", "Avg_Attendance", "Last_Session", "Speaker"]
    if latest_first:
        order = ["Last_Session", "Sessions", "Avg_Attendance", "Speaker"]
    grouped = grouped.sort_values(by=order, ascending=[False, False, False, True]).reset_index(
        drop=True
    )

    grouped["Avg RSVPs"] = grouped["Avg_Attendance"].round().astype(int)
    grouped["Last Session"] = grouped["Last_Session"].dt.strftime("%b %d, %Y").fillna("-")
    return grouped[["Speaker", "Sessions", "Avg RSVPs", "Last Session"]]


def compute_pulse(member_count, df_up, df_past):
    upcoming_count = len(df_up) if df_up is not None else 0
    base_df = df_past if df_past is not None else pd.DataFrame()
    attendance = pd.to_numeric(base_df.get("No. of Attendees"), errors="coerce")
    avg_attendance = safe_metric(attendance, agg="mean")

    community_score = clamp((member_count / 5000) * 100)
    activity_score = clamp((upcoming_count / 6) * 100)
    attendance_score = clamp((avg_attendance / 80) * 100)

    momentum_score = 50
    sparkline = "n/a"
    if df_past is not None and not df_past.empty and "Date and Time" in df_past.columns:
        momentum_df = df_past[["Date and Time", "No. of Attendees"]].copy()
        momentum_df["Date and Time"] = pd.to_datetime(momentum_df["Date and Time"], errors="coerce")
        momentum_df["No. of Attendees"] = pd.to_numeric(
            momentum_df["No. of Attendees"], errors="coerce"
        )
        momentum_df = momentum_df.dropna().sort_values("Date and Time")
        sparkline = build_sparkline(momentum_df.tail(10)["No. of Attendees"].tolist())
        if len(momentum_df) >= 6:
            recent = momentum_df.tail(3)["No. of Attendees"].mean()
            prior = momentum_df.tail(6).head(3)["No. of Attendees"].mean()
            delta = recent - prior
            momentum_score = clamp(50 + (delta * 1.5))

    pulse_score = round(
        (0.25 * community_score)
        + (0.25 * activity_score)
        + (0.30 * attendance_score)
        + (0.20 * momentum_score)
    )

    if pulse_score >= 80:
        pulse_label = "High Momentum"
    elif pulse_score >= 60:
        pulse_label = "Healthy Growth"
    elif pulse_score >= 40:
        pulse_label = "Steady"
    else:
        pulse_label = "Needs Activation"

    return {
        "score": int(pulse_score),
        "label": pulse_label,
        "community": int(round(community_score)),
        "activity": int(round(activity_score)),
        "attendance": int(round(attendance_score)),
        "momentum": int(round(momentum_score)),
        "sparkline": sparkline,
    }
