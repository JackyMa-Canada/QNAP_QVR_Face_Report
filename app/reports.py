"""Monthly report snapshots.

After a month ends, its figures are calculated and stored. Each snapshot holds the
summary for every camera / visitor-type combination, so filters still work when
viewing an old report. Snapshots contain counts only, no names.

Rules that keep a report both stable and correct:
  * A report is FROZEN (never rebuilt, automatically or by request) when
      - any raw record of its month may have been deleted by DATA_KEEP_DAYS
        (meta 'purged_before' is later than the month's first day), or
      - the month now has FEWER raw records than the report was built from
        (records were lost some other way, e.g. cleaned up by an older version).
        Such a report is marked locked permanently.
    So deleting or losing old data can never change or erase a stored report.
  * Otherwise a report is rebuilt whenever its data changes (fingerprint of every
    record, so edits count, not just new rows) or the counting method changes.

Housekeeping runs hourly and after each sync/import, in this order:
  1. build/refresh reports for finished months (BEFORE anything is deleted);
  2. delete reports older than REPORT_KEEP_MONTHS (default 12);
  3. delete raw detections older than DATA_KEEP_DAYS (default 0 = keep; minimum 35
     so the previous month is always reported before its records are removed).
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import os
import sqlite3
from calendar import monthrange
from datetime import date, datetime, timedelta

import analytics
import coverage

log = logging.getLogger("qvr.reports")

SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
    period        TEXT PRIMARY KEY,      -- 'YYYY-MM'
    start         TEXT NOT NULL,
    end           TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    visit_window  INTEGER NOT NULL,
    detections    INTEGER NOT NULL,      -- raw records the snapshot was built from
    data_from     TEXT,
    data_to       TEXT,
    cameras       TEXT NOT NULL,         -- JSON list
    data          TEXT NOT NULL          -- JSON {"camera|visitor_type": summary}
);
"""
EXTRA_COLUMNS = {"content_hash": "TEXT", "algorithm": "TEXT", "locked": "INTEGER DEFAULT 0"}
MIN_KEEP_DAYS = 35
TYPES = ["", "Registered", "Unregistered"]


class ReportFrozen(Exception):
    """The month's raw records were (partly) deleted, so its report must not be rebuilt."""


def keep_months() -> int:
    return max(1, int(os.getenv("REPORT_KEEP_MONTHS", "12")))


def keep_days() -> int:
    days = max(0, int(os.getenv("DATA_KEEP_DAYS", "0")))
    if 0 < days < MIN_KEEP_DAYS:
        log.warning("DATA_KEEP_DAYS=%s is too short; using %s so last month is reported before deletion",
                    days, MIN_KEEP_DAYS)
        return MIN_KEEP_DAYS
    return days


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(reports)")}
    for col, typ in EXTRA_COLUMNS.items():
        if col not in cols:  # upgrade from v1.3
            conn.execute(f"ALTER TABLE reports ADD COLUMN {col} {typ}")
    conn.commit()


def _meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else None


def _month_bounds(period: str) -> tuple[date, date]:
    y, m = int(period[:4]), int(period[5:7])
    return date(y, m, 1), date(y, m, monthrange(y, m)[1])


def _add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 1)


def _range(start: date, end: date) -> tuple[str, str]:
    return start.strftime("%Y-%m-%d 00:00:00"), (end + timedelta(days=1)).strftime("%Y-%m-%d 00:00:00")


def is_frozen(conn: sqlite3.Connection, period: str) -> bool:
    row = conn.execute("SELECT locked FROM reports WHERE period = ?", (period,)).fetchone()
    if row and row["locked"]:
        return True
    purged_before = _meta(conn, "purged_before")
    start, _ = _month_bounds(period)
    return bool(purged_before) and purged_before > start.strftime("%Y-%m-%d 00:00:00")


def _lock_if_records_lost(conn: sqlite3.Connection, period: str, count: int) -> bool:
    """True (and lock the report for good) if the month has fewer records than the report used."""
    row = conn.execute("SELECT detections FROM reports WHERE period = ?", (period,)).fetchone()
    if row and count < row["detections"]:
        conn.execute("UPDATE reports SET locked = 1 WHERE period = ?", (period,))
        conn.commit()
        log.warning("Report %s locked: month now has %s raw records, report was built from %s",
                    period, count, row["detections"])
        return True
    return False


def fingerprint(conn: sqlite3.Connection, start: date, end: date) -> tuple[str, int, str | None, str | None]:
    """Hash of every record in the month (any edit changes it) and of the month's data
    coverage (newly arrived days change it), plus count / first / last."""
    h = hashlib.sha1()
    h.update(",".join(sorted(d.isoformat() for d in coverage.covered_days(conn, start, end))).encode("utf-8"))
    count, first, last = 0, None, None
    for r in conn.execute(
            "SELECT uid, ts, camera, person_id, stable, visitor_type, gender, age, emotion, mask "
            "FROM detections WHERE ts >= ? AND ts < ? ORDER BY uid", _range(start, end)):
        h.update("|".join("" if v is None else str(v) for v in r).encode("utf-8"))
        h.update(b"\n")
        count += 1
        first = r["ts"] if first is None or r["ts"] < first else first
        last = r["ts"] if last is None or r["ts"] > last else last
    return h.hexdigest(), count, first, last


def generate(conn: sqlite3.Connection, period: str, window: int) -> dict:
    if is_frozen(conn, period):
        raise ReportFrozen(period)
    start, end = _month_bounds(period)
    digest, count, first, last = fingerprint(conn, start, end)
    if _lock_if_records_lost(conn, period, count):
        raise ReportFrozen(period)
    cams = [r[0] for r in conn.execute(
        "SELECT DISTINCT camera FROM detections WHERE ts >= ? AND ts < ? AND camera IS NOT NULL ORDER BY camera",
        _range(start, end))]
    cov = coverage.info(conn, start, end)
    data = {}
    for cam in [""] + cams:
        for vt in TYPES:
            visits, unidentified = analytics.load_visits(conn, start, end, [cam] if cam else None, vt or None, window)
            data[f"{cam}|{vt}"] = analytics.summarize(visits, start, end, unidentified, cov)
    conn.execute(
        """INSERT OR REPLACE INTO reports
           (period, start, end, created_at, visit_window, detections, data_from, data_to, cameras, data,
            content_hash, algorithm, locked)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,0)""",
        (period, start.isoformat(), end.isoformat(), datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
         window, count, first, last, json.dumps(cams, ensure_ascii=False), json.dumps(data, ensure_ascii=False),
         digest, analytics.ALGORITHM_VERSION),
    )
    conn.commit()
    log.info("Monthly report %s built from %s records", period, count)
    return {"period": period, "detections": count}


def maintain(conn: sqlite3.Connection, window: int, today: date | None = None) -> dict:
    ensure_schema(conn)
    today = today or date.today()
    this_month = today.replace(day=1)
    oldest_kept = _add_months(this_month, -keep_months())
    created, refreshed, locked = [], [], []

    # 1. build / refresh finished months BEFORE anything is deleted
    existing = {r["period"]: r for r in conn.execute("SELECT period, content_hash, algorithm FROM reports")}
    first = conn.execute("SELECT MIN(ts) FROM detections").fetchone()[0]
    months = set(existing)
    if first:
        month = max(date.fromisoformat(first[:10]).replace(day=1), oldest_kept)
        while month < this_month:
            months.add(month.strftime("%Y-%m"))
            month = _add_months(month, 1)
    for period in sorted(months):
        if period >= this_month.strftime("%Y-%m") or period < oldest_kept.strftime("%Y-%m") or is_frozen(conn, period):
            continue
        start, end = _month_bounds(period)
        digest, count, _, _ = fingerprint(conn, start, end)
        rep = existing.get(period)
        if rep is None:
            if count:
                generate(conn, period, window)
                created.append(period)
        elif rep["content_hash"] != digest or rep["algorithm"] != analytics.ALGORITHM_VERSION:
            try:
                generate(conn, period, window)
                refreshed.append(period)
            except ReportFrozen:
                locked.append(period)

    # 2. retention
    removed = conn.execute("DELETE FROM reports WHERE period < ?", (oldest_kept.strftime("%Y-%m"),)).rowcount
    purged = 0
    if keep_days():
        cutoff = (today - timedelta(days=keep_days())).strftime("%Y-%m-%d 00:00:00")
        purged = conn.execute("DELETE FROM detections WHERE ts < ?", (cutoff,)).rowcount
        if cutoff > (_meta(conn, "purged_before") or ""):
            conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('purged_before', ?)", (cutoff,))
    conn.commit()

    if created or refreshed or locked or removed or purged:
        log.info("Reports: created %s refreshed %s locked %s removed %s; raw records purged %s",
                 created, refreshed, locked, removed, purged)
    return {"created": created, "refreshed": refreshed, "locked": locked, "removed": removed, "purged": purged}


def list_reports(conn: sqlite3.Connection) -> list[dict]:
    ensure_schema(conn)
    out = []
    for r in conn.execute("SELECT period, start, end, created_at, detections, data_from, data_to, data FROM reports ORDER BY period DESC"):
        total = json.loads(r["data"]).get("|", {}).get("kpis", {}).get("total_visits", 0)
        out.append({"period": r["period"], "start": r["start"], "end": r["end"], "created_at": r["created_at"],
                    "detections": r["detections"], "data_from": r["data_from"], "data_to": r["data_to"],
                    "total_visits": total, "frozen": is_frozen(conn, r["period"])})
    return out


def get_report(conn: sqlite3.Connection, period: str, camera: str | None, visitor_type: str | None) -> dict | None:
    ensure_schema(conn)
    r = conn.execute("SELECT * FROM reports WHERE period = ?", (period,)).fetchone()
    if not r:
        return None
    data = json.loads(r["data"])
    key = f"{camera or ''}|{visitor_type if visitor_type in TYPES else ''}"
    empty = analytics.summarize([], *_month_bounds(period), 0, data.get("|", {}).get("coverage"))
    return {
        "period": r["period"], "start": r["start"], "end": r["end"], "created_at": r["created_at"],
        "visit_window": r["visit_window"], "detections": r["detections"],
        "data_from": r["data_from"], "data_to": r["data_to"],
        "cameras": json.loads(r["cameras"]), "frozen": is_frozen(conn, period),
        "summary": data.get(key, empty),
    }


def summary_csv(rep: dict, camera: str | None, visitor_type: str | None) -> str:
    """The stored figures of a report as CSV, exactly what the report screen shows."""
    s = rep["summary"]
    buf = io.StringIO()
    buf.write("﻿")
    w = csv.writer(buf)
    w.writerow(["Monthly report", rep["period"]])
    w.writerow(["Period", f"{rep['start']} to {rep['end']}"])
    w.writerow(["Camera", camera or "All"])
    w.writerow(["Visitor type", visitor_type or "All"])
    w.writerow(["Created", rep["created_at"]])
    w.writerow([])
    w.writerow(["Figure", "Value"])
    for k, v in s["kpis"].items():
        w.writerow([k, "" if v is None else v])
    w.writerow([])
    w.writerow(["Gender", "Visits"])
    for k, v in s["gender"].items():
        w.writerow([k, v])
    w.writerow([])
    w.writerow(["Age group", "Male", "Female", "Unknown"])
    for a in s["age_groups"]:
        w.writerow([a["group"], a["Male"], a["Female"], a["Unknown"]])
    w.writerow([])
    w.writerow(["Hour", "Visits"])
    for h, v in enumerate(s["hourly"]):
        w.writerow([h, v])
    w.writerow([])
    cov = s.get("coverage")
    if cov:
        w.writerow(["Data coverage (days)", f"{cov['covered']} of {cov['days']}"])
        for a, b in coverage.ranges(cov["missing"]):
            w.writerow(["No data", a if a == b else f"{a} to {b}"])
        for a, b, n in cov["zero_runs"]:
            w.writerow(["No detections although data arrived (check camera)", f"{a} to {b} ({n} days)"])
        w.writerow([])
    w.writerow(["Date", "Visits"])
    for d in s["daily"]:
        w.writerow([d["date"], "no data" if d.get("missing") else d["visits"]])
    w.writerow([])
    w.writerow(["Weekday \\ Hour"] + list(range(24)))
    for name, row in zip(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], s["heatmap"]):
        w.writerow([name] + row)
    for title, section in (("Visitor type", s["visitor_type"]), ("Emotion", s["emotion"]), ("Camera", s["cameras"])):
        w.writerow([])
        w.writerow([title, "Visits"])
        for k, v in section.items():
            w.writerow([k, v])
    return buf.getvalue()
