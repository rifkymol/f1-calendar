import os
from typing import List, Dict

import streamlit as st
import pandas as pd
import fastf1
from fastf1.events import get_event_schedule

st.set_page_config(page_title="F1 Calendar (WIP)", page_icon="🏁", layout="wide")
st.title("🏁 F1 Calendar — WIP")
st.caption("Click a race to expand its sessions (FP/Quali/Sprint/Race)")

# ---- FastF1 cache
CACHE_DIR = "cache"
os.makedirs(CACHE_DIR, exist_ok=True)
fastf1.Cache.enable_cache(CACHE_DIR)

# ---- Sidebar controls
with st.sidebar:
    st.header("Controls")
    year = st.number_input("Season", min_value=1950, max_value=2100, value=2025, step=1)
    st.caption("Finished races will appear with strikethrough.")

# ---- Utilities
def strike(text: str) -> str:
    # Unicode combining strike-through overlay
    return "".join(ch + "\u0336" for ch in text)

def to_utc(ts) -> pd.Timestamp | None:
    """Return a UTC-aware timestamp; if ts is NaT/None -> None.
    If ts is naive, assume it's already UTC (best-effort fallback)."""
    if ts is None or pd.isna(ts):
        return None
    ts = pd.to_datetime(ts, errors="coerce")
    if ts is None or pd.isna(ts):
        return None
    if ts.tzinfo is None or ts.tz is None:
        # FastF1 sometimes returns naive local times; we can't know the TZ easily here.
        # Fallback: treat as UTC to allow a consistent comparison.
        return ts.tz_localize("UTC")
    return ts.tz_convert("UTC")

def event_is_finished(ev: Dict) -> bool:
    """An event is 'finished' if the latest known session start is in the past.
    If no sessions: use EventDate as a proxy."""
    now_utc = pd.Timestamp.now(tz="UTC")


    # Prefer sessions
    if ev.get("sessions"):
        starts_utc = [to_utc(s["start"]) for s in ev["sessions"]]
        starts_utc = [t for t in starts_utc if t is not None]
        if starts_utc:
            last_start = max(starts_utc)
            return last_start < now_utc

    # Fallback to EventDate
    ed = to_utc(ev.get("EventDate"))
    if ed is not None:
        return ed < now_utc

    return False

# ---- Data loader
@st.cache_data(show_spinner=True)
def load_schedule(season: int) -> pd.DataFrame:
    df = get_event_schedule(season, include_testing=False)
    return pd.DataFrame(df).reset_index(drop=True)

schedule = load_schedule(int(year))

# ---- Reshape schedule into per-event with sessions
def make_event_sessions(df: pd.DataFrame) -> List[Dict]:
    events: List[Dict] = []
    session_name_cols = [c for c in df.columns if c.startswith("Session") and not c.endswith("Date")]
    max_idx = 0
    for c in session_name_cols:
        try:
            max_idx = max(max_idx, int(c.replace("Session", "")))
        except ValueError:
            pass

    for _, row in df.iterrows():
        event = {
            "RoundNumber": int(row.get("RoundNumber", 0)),
            "EventName": row.get("EventName", "Unknown Event"),
            "Country": row.get("Country", row.get("Location", "")),
            "Location": row.get("Location", ""),
            "EventDate": row.get("EventDate"),
            "EventFormat": row.get("EventFormat", ""),
            "sessions": []
        }

        for i in range(1, max_idx + 1):
            name_col = f"Session{i}"
            date_col = f"Session{i}Date"
            if name_col in df.columns and date_col in df.columns:
                s_name = row.get(name_col)
                s_dt = row.get(date_col)
                if pd.notna(s_name) and pd.notna(s_dt):
                    event["sessions"].append({
                        "name": str(s_name),
                        "start": pd.to_datetime(s_dt, utc=False, errors="coerce")
                    })

        # sort sessions by start
        event["sessions"] = sorted(
            [s for s in event["sessions"] if pd.notna(s["start"])],
            key=lambda x: x["start"]
        )
        events.append(event)

    events.sort(key=lambda e: e["RoundNumber"])
    return events

events = make_event_sessions(schedule)

# ---- UI
st.subheader(f"Season {year} — {len(events)} races")
legend_cols = st.columns(2)
legend_cols[0].write("**Legend:** ~~strikethrough~~ = already finished")
legend_cols[1].caption("Times rendered as returned by FastF1 (local to event); we’ll add TZ toggle later.")

for ev in events:
    # Build base title
    if pd.notna(ev["EventDate"]):
        try:
            race_day = pd.to_datetime(ev["EventDate"])
            date_txt = race_day.strftime("%a, %d %b")
        except Exception:
            date_txt = str(ev["EventDate"])
    else:
        date_txt = "TBA"

    base_title = f"Round {ev['RoundNumber']:02d} {ev['EventName']} ({ev['Country']}) · {date_txt}"

    # Apply strikethrough if finished
    finished = event_is_finished(ev)
    title = strike(base_title) if finished else base_title

    with st.expander(title, expanded=False):
        if ev["sessions"]:
            sess_df = pd.DataFrame([
                {
                    "Session": s["name"],
                    "Start (local)": s["start"].strftime("%Y-%m-%d %H:%M"),
                }
                for s in ev["sessions"]
            ])
            st.dataframe(sess_df, use_container_width=True, hide_index=True)
        else:
            st.info("No sessions listed for this event (yet).")

        meta_cols = st.columns(3)
        meta_cols[0].metric("Format", ev.get("EventFormat") or "—")
        meta_cols[1].metric("Location", ev.get("Location") or "—")
        meta_cols[2].metric("Country", ev.get("Country") or "—")
