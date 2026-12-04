"""Which days do we actually have data for?

"No detections on a day" can mean nobody came, or that no data arrived (NAS
offline, sync stopped, CSV not imported). Reports must not show the second case
as zero visitors, so every successful data intake records the days it covered:

  * API sync:  from the first day requested to today
  * CSV file:  from its first to its last record date
  * legacy:    data stored before v1.6 is assumed covered from its first to its
               last record date (recorded once, on upgrade)

Days before the retention cut-off (raw records deleted) count as not covered.
Inside covered days, a run of 3+ days with no detections at all is reported as a
warning: the data arrived, but the camera may not have been working.
"""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta

SCHEMA = """
CREATE TABLE IF NOT EXISTS coverage (
    id      INTEGER PRIMARY KEY,
    source  TEXT NOT NULL,      -- api / csv / legacy
    start   TEXT NOT NULL,      -- YYYY-MM-DD, inclusive
    end     TEXT NOT NULL,      -- YYYY-MM-DD, inclusive
    added   TEXT DEFAULT CURRENT_TIMESTAMP
);
"""
ZERO_RUN_DAYS = 3


def ensure(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    if conn.execute("SELECT value FROM meta WHERE key='coverage_init'").fetchone() is None:
        first, last = conn.execute("SELECT MIN(ts), MAX(ts) FROM detections").fetchone()
        if first:
            conn.execute("INSERT INTO coverage (source, start, end) VALUES ('legacy', ?, ?)", (first[:10], last[:10]))
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('coverage_init', '1')")
        conn.commit()


def record(conn: sqlite3.Connection, source: str, start: date | str, end: date | str) -> None:
    s = start if isinstance(start, str) else start.isoformat()
    e = end if isinstance(end, str) else end.isoformat()
    if s > e:
        s, e = e, s
    conn.execute("INSERT INTO coverage (source, start, end) VALUES (?, ?, ?)", (source, s[:10], e[:10]))
    conn.commit()


def covered_days(conn: sqlite3.Connection, start: date, end: date) -> set[date]:
    days: set[date] = set()
    for r in conn.execute("SELECT start, end FROM coverage WHERE end >= ? AND start <= ?",
                          (start.isoformat(), end.isoformat())):
        d = max(date.fromisoformat(r[0]), start)
        last = min(date.fromisoformat(r[1]), end)
        while d <= last:
            days.add(d)
            d += timedelta(days=1)
    purged = conn.execute("SELECT value FROM meta WHERE key='purged_before'").fetchone()
    if purged and purged[0]:
        cutoff = date.fromisoformat(purged[0][:10])
        days = {d for d in days if d >= cutoff}
    return days


def info(conn: sqlite3.Connection, start: date, end: date) -> dict:
    """Coverage of [start, end]: covered/missing days and suspicious zero-detection runs."""
    covered = covered_days(conn, start, end)
    counts = {r[0]: r[1] for r in conn.execute(
        "SELECT substr(ts, 1, 10), COUNT(*) FROM detections WHERE ts >= ? AND ts < ? GROUP BY 1",
        (f"{start.isoformat()} 00:00:00", f"{(end + timedelta(days=1)).isoformat()} 00:00:00"))}
    total = (end - start).days + 1
    missing, zero_runs, run = [], [], []
    for i in range(total):
        d = start + timedelta(days=i)
        if d not in covered:
            missing.append(d.isoformat())
        if d in covered and not counts.get(d.isoformat()):
            run.append(d)
            continue
        if len(run) >= ZERO_RUN_DAYS:
            zero_runs.append([run[0].isoformat(), run[-1].isoformat(), len(run)])
        run = []
    if len(run) >= ZERO_RUN_DAYS:
        zero_runs.append([run[0].isoformat(), run[-1].isoformat(), len(run)])
    return {"start": start.isoformat(), "end": end.isoformat(), "days": total,
            "covered": total - len(missing), "missing": missing, "zero_runs": zero_runs}


def ranges(days: list[str]) -> list[tuple[str, str]]:
    """['2026-11-11', '2026-11-12', '2026-11-14'] -> [('2026-11-11', '2026-11-12'), ('2026-11-14', '2026-11-14')]"""
    out: list[list[str]] = []
    for d in sorted(days):
        if out and date.fromisoformat(d) - date.fromisoformat(out[-1][1]) == timedelta(days=1):
            out[-1][1] = d
        else:
            out.append([d, d])
    return [(a, b) for a, b in out]
