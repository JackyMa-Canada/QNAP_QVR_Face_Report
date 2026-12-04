"""Turn raw detections into visits and report figures.

QVR Face logs the same person every few seconds while they stand in front of a
camera. A *visit* is one person's run of detections with no gap longer than
VISIT_WINDOW_MINUTES: a new visit starts only after the person has been away
longer than that (so 09:29:59 and 09:30:01 are the same visit).

A person is identified by person_id (profile key for registered profiles, stranger
number for strangers; see ingest.classify). Two people with the same name but
different profile keys are different people. Detections without a stable
identity are not guessed at: they are left out of visits and visitors and
reported as "unidentified" so the gap is visible.

Gender and emotion use the most common value in the visit, age the average.
"""
from __future__ import annotations

import sqlite3
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

AGE_GROUPS = ["<18", "18-24", "25-34", "35-44", "45-54", "55+"]
ALGORITHM_VERSION = "3"  # bump when visit counting changes (monthly reports are rebuilt if their data is complete)


def age_group(age: float | None) -> str | None:
    if age is None:
        return None
    for limit, label in ((18, "<18"), (25, "18-24"), (35, "25-34"), (45, "35-44"), (55, "45-54")):
        if age < limit:
            return label
    return "55+"


def _mode(values: list) -> str | None:
    values = [v for v in values if v]
    if not values:
        return None
    counts = Counter(values)
    top = max(counts.values())
    for v in values:  # first value reaching the top count wins ties
        if counts[v] == top:
            return v
    return None


def _visit(person: str, recs: list) -> dict:
    ages = [r["age"] for r in recs if r["age"] is not None]
    avg_age = round(sum(ages) / len(ages)) if ages else None
    first = datetime.strptime(recs[0]["ts"], "%Y-%m-%d %H:%M:%S")
    last = datetime.strptime(recs[-1]["ts"], "%Y-%m-%d %H:%M:%S")
    return {
        "person_id": person,
        "name": _mode([r["name"] for r in recs]) or person,
        "first_seen": first,
        "last_seen": last,
        "detections": len(recs),
        "gender": _mode([r["gender"] for r in recs]) or "Unknown",
        "age": avg_age,
        "age_group": age_group(avg_age),
        "camera": _mode([r["camera"] for r in recs]) or "-",
        "emotion": _mode([r["emotion"] for r in recs]),
        "mask": _mode([r["mask"] for r in recs]),
        "visitor_type": _mode([r["visitor_type"] for r in recs]) or "Unregistered",
    }


def build_visits(rows: list[sqlite3.Row], window_minutes: int) -> tuple[list[dict], int]:
    """Return (visits, unidentified_detections)."""
    gap = timedelta(minutes=max(1, window_minutes))
    by_person: dict[str, list] = defaultdict(list)
    unidentified = 0
    for r in rows:
        if not r["stable"]:
            unidentified += 1
            continue
        by_person[r["person_id"]].append(r)

    visits = []
    for person, recs in by_person.items():
        recs.sort(key=lambda r: r["ts"])
        current = [recs[0]]
        prev = datetime.strptime(recs[0]["ts"], "%Y-%m-%d %H:%M:%S")
        for r in recs[1:]:
            ts = datetime.strptime(r["ts"], "%Y-%m-%d %H:%M:%S")
            if ts - prev > gap:
                visits.append(_visit(person, current))
                current = []
            current.append(r)
            prev = ts
        visits.append(_visit(person, current))
    visits.sort(key=lambda v: v["first_seen"])
    return visits, unidentified


def load_visits(conn: sqlite3.Connection, start: date | None, end: date | None,
                cameras: list[str] | None, visitor_type: str | None, window_minutes: int) -> tuple[list[dict], int]:
    """Visits (and the count of unidentified detections) for a date range / cameras / visitor type."""
    sql = ("SELECT ts, camera, name, gender, age, emotion, mask, visitor_type, person_id, stable "
           "FROM detections WHERE 1=1")
    args: list = []
    if start:
        sql += " AND ts >= ?"
        args.append(start.strftime("%Y-%m-%d 00:00:00"))
    if end:
        sql += " AND ts < ?"
        args.append((end + timedelta(days=1)).strftime("%Y-%m-%d 00:00:00"))
    if cameras:
        sql += f" AND camera IN ({','.join('?' * len(cameras))})"
        args.extend(cameras)
    if visitor_type in ("Registered", "Unregistered"):
        sql += " AND visitor_type = ?"
        args.append(visitor_type)
    return build_visits(conn.execute(sql, args).fetchall(), window_minutes)


def summarize(visits: list[dict], start: date | None, end: date | None, unidentified: int = 0,
              coverage: dict | None = None) -> dict:
    """coverage: result of coverage.info() for the period; days without data are marked
    'missing' in the daily series instead of being shown as zero visits."""
    total = len(visits)

    def pct(n: int) -> float | None:
        return round(n * 100 / total, 1) if total else None

    gender = Counter(v["gender"] for v in visits)
    ages = [v["age"] for v in visits if v["age"] is not None]
    hourly = Counter(v["first_seen"].hour for v in visits)
    peak_hour = max(hourly, key=lambda h: (hourly[h], -h)) if hourly else None

    age_by_gender = {g: {"Male": 0, "Female": 0, "Unknown": 0} for g in AGE_GROUPS}
    for v in visits:
        if v["age_group"]:
            age_by_gender[v["age_group"]][v["gender"] if v["gender"] in ("Male", "Female") else "Unknown"] += 1

    daily_counter = Counter(v["first_seen"].date() for v in visits)
    if coverage:
        d0, d1 = date.fromisoformat(coverage["start"]), date.fromisoformat(coverage["end"])
        days = [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1)]
    elif visits:
        d0 = start or min(daily_counter)
        d1 = end or max(daily_counter)
        if (d1 - d0).days > 400:  # keep the chart readable on "all time"
            d0 = d1 - timedelta(days=400)
        days = [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1)]
    else:
        days = []

    heat = [[0] * 24 for _ in range(7)]  # Monday=0
    for v in visits:
        heat[v["first_seen"].weekday()][v["first_seen"].hour] += 1

    unique_people = {v["person_id"] for v in visits}
    missing = set(coverage["missing"]) if coverage else set()
    return {
        "kpis": {
            "total_visits": total,
            "unique_visitors": len(unique_people),
            "male_pct": pct(gender.get("Male", 0)),
            "female_pct": pct(gender.get("Female", 0)),
            "avg_age": round(sum(ages) / len(ages)) if ages else None,
            "peak_hour": peak_hour,
            "unregistered_pct": pct(sum(1 for v in visits if v["visitor_type"] == "Unregistered")),
            "mask_pct": pct(sum(1 for v in visits if v["mask"] == "Yes")),
            "detections": sum(v["detections"] for v in visits),
            "unidentified_detections": unidentified,
        },
        "gender": {k: gender.get(k, 0) for k in ("Male", "Female", "Unknown")},
        "age_groups": [{"group": g, **age_by_gender[g]} for g in AGE_GROUPS],
        "hourly": [hourly.get(h, 0) for h in range(24)],
        "daily": [{"date": d.isoformat(), "visits": daily_counter.get(d, 0),
                   **({"missing": True} if coverage and d.isoformat() in missing else {})} for d in days],
        "heatmap": heat,
        "emotion": dict(Counter(v["emotion"] or "Unknown" for v in visits).most_common()),
        "visitor_type": dict(Counter(v["visitor_type"] for v in visits)),
        "cameras": dict(Counter(v["camera"] for v in visits).most_common()),
        "coverage": coverage,
    }
