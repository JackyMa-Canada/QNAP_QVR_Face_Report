"""Read QVR Face CSV exports and store detections in SQLite.

The importer is deliberately forgiving: column names are matched loosely,
several text encodings are tried, the header row does not have to be the first
line, and dates are parsed with dateutil so that different regional formats
work.

Every detection is classified once, when it is stored:
  * visitor_type  Registered / Unregistered
  * person_id     who it is: "p:<profile key>" for registered profiles,
                  "s:<stranger no./id>" for strangers, "u:<hash>" when QVR gave
                  no stable identity (stable = 0; such rows are not counted as
                  visits or visitors, only reported)
  * uid           hash of time + camera + person_id, so the same detection gets
                  the same uid from the API or any CSV layout. When one source
                  (API, or one CSV kind) has two detections of the same person
                  in the same second with different sequence numbers, the second
                  one gets its own uid (time + camera + person + sequence).

Reconciliation when records arrive from different sources:
  * an unidentified stranger row and an identified stranger row for the same
    detection (same time, camera, gender, age, and the only candidate) are merged
    into the identified one; never when both carry sequence numbers from the same
    kind of source and those differ (then they are two different detections);
  * a full API re-sync never deletes history. An old row is replaced only when the
    NAS re-sent the same QVR record (same sequence number). Rows stored before
    sequence numbers were kept are replaced only on an unambiguous 1-to-1 match
    (one old row, one re-sent record, same second, camera, gender, age and type).
    Anything uncertain is kept.

Coverage: every successful API sync and every CSV import records which days it
covered (table coverage), so reports can tell "no visitors" from "no data".
"""
from __future__ import annotations

import csv
import hashlib
import io
import logging
import os
import re
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

from dateutil import parser as dtparser

import coverage

log = logging.getLogger("qvr.ingest")

SCHEMA = """
CREATE TABLE IF NOT EXISTS detections (
    id           INTEGER PRIMARY KEY,
    uid          TEXT UNIQUE NOT NULL,
    ts           TEXT NOT NULL,            -- local time, 'YYYY-MM-DD HH:MM:SS'
    camera       TEXT,
    name         TEXT,
    profile_key  TEXT,
    grp          TEXT,
    gender       TEXT,
    age          INTEGER,
    emotion      TEXT,
    mask         TEXT,
    visitor_type TEXT,                     -- Registered / Unregistered
    person_id    TEXT,                     -- p:<key> / s:<stranger> / u:<hash>
    stable       INTEGER NOT NULL DEFAULT 1,
    source_file  TEXT,
    seq          TEXT,                     -- QVR sequence / CSV Number, when known
    seq_src      TEXT                      -- 'api' or 'csv': sequences only compare within one kind
);
CREATE INDEX IF NOT EXISTS idx_detections_ts ON detections(ts);
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS files (
    path         TEXT PRIMARY KEY,
    size         INTEGER,
    mtime        REAL,
    rows_read    INTEGER,
    rows_new     INTEGER,
    imported_at  TEXT,
    error        TEXT
);
"""

# normalised header -> internal field. Normalising = lower case, keep a-z0-9 only.
COLUMN_ALIASES = {
    "number": "number", "no": "number", "id": "number", "index": "number", "eventid": "number",
    "taskname": "camera", "task": "camera", "camera": "camera", "cameraname": "camera",
    "channel": "camera", "channelname": "camera", "source": "camera",
    "datetime": "ts", "dateandtime": "ts", "time": "ts", "timestamp": "ts",
    "date": "ts", "eventtime": "ts", "detectiontime": "ts",
    "name": "name", "personname": "name", "profilename": "name",
    "profilekey": "profile_key", "key": "profile_key", "profileid": "profile_key",
    "group": "grp", "groupname": "grp",
    "gender": "gender", "sex": "gender",
    "age": "age",
    "emotion": "emotion", "expression": "emotion",
    "mask": "mask", "wearmask": "mask", "maskdetection": "mask",
    "strangerno": "stranger_no", "strangerid": "stranger_id",
}

GENDER_MAP = {"m": "Male", "male": "Male", "man": "Male", "男": "Male",
              "f": "Female", "female": "Female", "woman": "Female", "女": "Female"}

# Profile keys that mean "no registered profile"
UNREGISTERED_KEYS = {"", "--", "-", "none", "null", "unknown"}
# API object_type values that mean "registered profile"; anything else is a stranger
REGISTERED_TYPES = {"register", "registered", "profile", "profiles", "face", "member"}
# "Unregistered face 8" / "Stranger 8" -> "8"
STRANGER_NAME = re.compile(r"^\s*(?:unregistered\s*face|stranger)\s*(?:no\.?)?\s*#?\s*(\S.*?)\s*$", re.I)

_lock = threading.RLock()


def connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    with _lock:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(detections)")}
        if cols and "person_id" not in cols:
            migrate(conn)
            cols = {r[1] for r in conn.execute("PRAGMA table_info(detections)")}
        if cols and "seq" not in cols:  # v1.4 -> v1.5
            conn.execute("ALTER TABLE detections ADD COLUMN seq TEXT")
            conn.execute("ALTER TABLE detections ADD COLUMN seq_src TEXT")
            conn.commit()
        conn.executescript(SCHEMA)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_detections_ts_cam ON detections(ts, camera)")
        coverage.ensure(conn)
    return conn


def classify(rec: dict, object_type: str | None = None, stranger_no: str | None = None,
             stranger_id: str | None = None, fallback: str = "") -> dict:
    """Fill visitor_type, person_id, stable and uid on a record (in place)."""
    key = (rec.get("profile_key") or "").strip()
    name = (rec.get("name") or "").strip()
    if object_type:
        stranger = object_type.strip().lower() not in REGISTERED_TYPES
    else:
        stranger = key.lower() in UNREGISTERED_KEYS
    person = None
    if not stranger:
        rec["visitor_type"] = "Registered"
        if key and key.lower() not in UNREGISTERED_KEYS:
            person = "p:" + key
        elif name:
            person = "n:" + name
    else:
        rec["visitor_type"] = "Unregistered"
        rec["profile_key"] = "--"
        m = STRANGER_NAME.match(name) if name else None
        ref = (stranger_no or "").strip() or (m.group(1) if m else "") or (stranger_id or "").strip()
        if ref:
            person = "s:" + ref
            if not name:
                rec["name"] = f"Unregistered face {ref}"
    rec["stable"] = 1 if person else 0
    if not person:  # QVR gave nothing that identifies the person across detections
        person = "u:" + hashlib.sha1(fallback.encode("utf-8")).hexdigest()[:20]
        rec["name"] = rec.get("name") or "Unidentified"
    rec["person_id"] = person
    rec["uid"] = make_uid(rec)
    return rec


def migrate(conn: sqlite3.Connection) -> None:
    """Upgrade a database from v1.3 or earlier: add identity columns, recompute uids
    with the new key and drop duplicate detections that the old key let in."""
    log.info("Upgrading database to identity-based records ...")
    conn.execute("ALTER TABLE detections RENAME TO detections_old")
    conn.execute("DROP INDEX IF EXISTS idx_detections_ts")
    conn.executescript(SCHEMA)
    rows = conn.execute("SELECT * FROM detections_old ORDER BY id").fetchall()
    batch = []
    for r in rows:
        rec = {k: r[k] for k in ("ts", "camera", "name", "profile_key", "grp", "gender", "age", "emotion", "mask")}
        classify(rec, fallback=r["uid"])
        batch.append({**rec, "source": r["source_file"]})
    conn.executemany(
        """INSERT OR IGNORE INTO detections
           (uid, ts, camera, name, profile_key, grp, gender, age, emotion, mask, visitor_type, person_id, stable, source_file)
           VALUES (:uid, :ts, :camera, :name, :profile_key, :grp, :gender, :age, :emotion, :mask,
                   :visitor_type, :person_id, :stable, :source)""", batch)  # seq unknown for old rows
    kept = conn.execute("SELECT COUNT(*) FROM detections").fetchone()[0]
    conn.execute("DROP TABLE detections_old")
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', '2')")
    conn.commit()
    log.info("Database upgraded: %s records, %s duplicates removed", kept, len(batch) - kept)


def _norm(header: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (header or "").strip().lower())


def _decode(raw: bytes) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    for enc in ("utf-8-sig", "big5", "gb18030", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _find_header(rows: list[list[str]]) -> tuple[int, dict[str, int]]:
    """Return (header_row_index, {field: column_index}) for the first row that
    looks like a header (has at least a time column and a name or gender column)."""
    for i, row in enumerate(rows[:20]):
        mapping: dict[str, int] = {}
        for col, cell in enumerate(row):
            field = COLUMN_ALIASES.get(_norm(cell))
            if field and field not in mapping:
                mapping[field] = col
        if "ts" in mapping and ({"name", "gender", "stranger_no"} & mapping.keys()):
            return i, mapping
    raise ValueError("Could not find a header row with a date/time column and a name or gender column")


def _parse_ts(value: str, dayfirst: bool) -> datetime | None:
    value = (value or "").strip()
    if not value:
        return None
    try:
        return dtparser.parse(value, dayfirst=dayfirst).replace(tzinfo=None, microsecond=0)
    except (ValueError, OverflowError):
        return None


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


def parse_csv(raw: bytes, dayfirst: bool = False) -> tuple[list[dict], int]:
    """Parse one CSV export. Returns (records, rows_skipped)."""
    text = _decode(raw)
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    header_idx, cols = _find_header(rows)

    def get(row: list[str], field: str) -> str | None:
        idx = cols.get(field)
        return row[idx] if idx is not None and idx < len(row) else None

    records, skipped = [], 0
    for row in rows[header_idx + 1:]:
        if not any(cell.strip() for cell in row):
            continue
        ts = _parse_ts(get(row, "ts") or "", dayfirst)
        if ts is None:
            skipped += 1
            continue
        gender_raw = (_clean(get(row, "gender")) or "").lower()
        age_raw = _clean(get(row, "age"))
        try:
            age = int(round(float(age_raw))) if age_raw else None
        except ValueError:
            age = None
        rec = {
            "number": _clean(get(row, "number")),
            "ts": ts.strftime("%Y-%m-%d %H:%M:%S"),
            "camera": _clean(get(row, "camera")),
            "name": _clean(get(row, "name")),
            "profile_key": _clean(get(row, "profile_key")),
            "grp": _clean(get(row, "grp")),
            "gender": GENDER_MAP.get(gender_raw, _clean(get(row, "gender"))),
            "age": age,
            "emotion": _clean(get(row, "emotion")),
            "mask": _clean(get(row, "mask")),
        }
        stranger_no = _clean(get(row, "stranger_no"))
        stranger_id = _clean(get(row, "stranger_id"))
        if (stranger_no or stranger_id) and not rec["profile_key"]:
            rec["profile_key"] = "--"  # QVR "strangers" / "all" report layout
        classify(rec, stranger_no=stranger_no, stranger_id=stranger_id, fallback="|".join(row))
        records.append(rec)
    return records, skipped


def make_uid(rec: dict) -> str:
    """Same detection -> same id from any source: time + camera + person."""
    key_src = f"{rec.get('ts') or ''}|{rec.get('camera') or ''}|{rec.get('person_id') or ''}"
    return hashlib.sha1(key_src.encode("utf-8")).hexdigest()


_INSERT = """INSERT INTO detections
   (uid, ts, camera, name, profile_key, grp, gender, age, emotion, mask, visitor_type, person_id, stable,
    source_file, seq, seq_src)
   VALUES (:uid, :ts, :camera, :name, :profile_key, :grp, :gender, :age, :emotion, :mask,
           :visitor_type, :person_id, :stable, :source, :seq, :seq_src)
   ON CONFLICT(uid) DO UPDATE SET
     name=excluded.name, profile_key=excluded.profile_key, grp=excluded.grp,
     gender=excluded.gender, age=excluded.age, emotion=excluded.emotion, mask=excluded.mask,
     visitor_type=excluded.visitor_type, stable=excluded.stable,
     seq=COALESCE(detections.seq, excluded.seq), seq_src=COALESCE(detections.seq_src, excluded.seq_src)"""


def _same_detection_stranger(conn: sqlite3.Connection, r: dict, stable: int) -> list:
    rows = conn.execute(
        """SELECT uid, seq, seq_src FROM detections WHERE ts = ? AND IFNULL(camera,'') = IFNULL(?,'')
           AND visitor_type = 'Unregistered' AND stable = ?
           AND IFNULL(gender,'') = IFNULL(?,'') AND IFNULL(age,-1) = IFNULL(?,-1)""",
        (r["ts"], r["camera"], stable, r["gender"], r["age"])).fetchall()
    # same kind of source, both numbered, different numbers -> provably a different detection
    return [x for x in rows
            if not (x["seq"] and r.get("seq") and x["seq_src"] == r.get("seq_src") and x["seq"] != r["seq"])]


def _prepare(conn: sqlite3.Connection, r: dict, seq_src: str) -> dict | None:
    """Final uid for one record, or None if it duplicates an identified row already stored."""
    r = {**r, "seq": str(r["number"]) if r.get("number") not in (None, "") else None, "seq_src": seq_src}
    # 4a: same person, same second, same camera, but a different sequence from the same kind of source
    row = conn.execute("SELECT seq, seq_src FROM detections WHERE uid = ?", (r["uid"],)).fetchone()
    if row and r["seq"] and row["seq"] and row["seq_src"] == seq_src and row["seq"] != r["seq"]:
        r["uid"] = hashlib.sha1(f"{r['uid']}|{r['seq']}".encode("utf-8")).hexdigest()
    # 4b: identified vs unidentified copy of the same stranger detection
    if r.get("visitor_type") == "Unregistered":
        if r["stable"]:
            twins = _same_detection_stranger(conn, r, 0)
            if len(twins) == 1:
                conn.execute("DELETE FROM detections WHERE uid = ?", (twins[0]["uid"],))
        elif len(_same_detection_stranger(conn, r, 1)) == 1:
            return None  # the identified copy is already stored
    return r


def insert_records(conn: sqlite3.Connection, records: list[dict], source: str) -> int:
    """Insert detections; an existing uid is updated (so a corrected re-sync fixes old rows).
    Returns the number of new rows."""
    seq_src = "api" if source == "api" else "csv"
    with _lock:
        before = conn.execute("SELECT COUNT(*) FROM detections").fetchone()[0]
        for r in records:
            prepared = _prepare(conn, r, seq_src)
            if prepared:
                conn.execute(_INSERT, {**prepared, "source": source})
        conn.commit()
        return conn.execute("SELECT COUNT(*) FROM detections").fetchone()[0] - before


def replace_superseded(conn: sqlite3.Connection, records: list[dict], source: str) -> int:
    """Full re-sync: upsert every record, then remove only old rows that are provably
    an earlier version of a re-sent record (see module docstring). Rows the NAS no
    longer has, and anything ambiguous, are KEPT. One transaction. Returns net new rows."""
    seq_src = "api" if source == "api" else "csv"
    with _lock:
        before = conn.execute("SELECT COUNT(*) FROM detections").fetchone()[0]
        conn.commit()
        try:
            conn.execute("BEGIN")
            conn.execute("DROP TABLE IF EXISTS temp.resync")
            conn.execute("CREATE TEMP TABLE resync (uid TEXT PRIMARY KEY, ts TEXT, camera TEXT, seq TEXT, "
                         "gender TEXT, age INTEGER, visitor_type TEXT)")
            for r in records:
                prepared = _prepare(conn, r, seq_src)
                if prepared:
                    conn.execute(_INSERT, {**prepared, "source": source})
                    conn.execute("INSERT OR IGNORE INTO temp.resync VALUES (?,?,?,?,?,?,?)",
                                 (prepared["uid"], prepared["ts"], prepared["camera"] or "", prepared["seq"],
                                  prepared["gender"], prepared["age"], prepared["visitor_type"]))
            # 1. same QVR record (same sequence number), stored under an older uid
            conn.execute(
                """DELETE FROM detections WHERE source_file = ? AND seq_src = ? AND seq IS NOT NULL
                   AND uid NOT IN (SELECT uid FROM temp.resync)
                   AND seq IN (SELECT seq FROM temp.resync WHERE seq IS NOT NULL)""", (source, seq_src))
            # 2. rows stored before sequence numbers were kept: only an unambiguous 1-to-1 match
            legacy = conn.execute(
                """SELECT uid, ts, IFNULL(camera,'') AS cam, gender, age, visitor_type FROM detections
                   WHERE source_file = ? AND seq IS NULL AND uid NOT IN (SELECT uid FROM temp.resync)
                   AND EXISTS (SELECT 1 FROM temp.resync t WHERE t.ts = detections.ts
                               AND t.camera = IFNULL(detections.camera,''))""", (source,)).fetchall()
            groups: dict = {}
            for row in legacy:
                groups.setdefault((row["ts"], row["cam"]), []).append(row)
            for (ts, cam), old_rows in groups.items():
                sent = conn.execute("SELECT gender, age, visitor_type FROM temp.resync WHERE ts = ? AND camera = ?",
                                    (ts, cam)).fetchall()
                if len(old_rows) == 1 and len(sent) == 1:
                    o, n = old_rows[0], sent[0]
                    if (o["gender"], o["age"], o["visitor_type"]) == (n["gender"], n["age"], n["visitor_type"]):
                        conn.execute("DELETE FROM detections WHERE uid = ?", (o["uid"],))
            conn.execute("DROP TABLE temp.resync")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        return conn.execute("SELECT COUNT(*) FROM detections").fetchone()[0] - before


def import_bytes(conn: sqlite3.Connection, raw: bytes, source: str, dayfirst: bool = False) -> dict:
    records, skipped = parse_csv(raw, dayfirst)
    new = insert_records(conn, records, source)
    if records:  # the file covers the days from its first to its last record
        coverage.record(conn, "csv", min(r["ts"] for r in records), max(r["ts"] for r in records))
    return {"rows_read": len(records), "rows_new": new, "rows_skipped": skipped}


def scan_folder(conn: sqlite3.Connection, folder: str, dayfirst: bool = False) -> list[dict]:
    """Import every new or changed *.csv under folder (recursively)."""
    results = []
    root = Path(folder)
    if not root.exists():
        return results
    known = {r["path"]: (r["size"], r["mtime"]) for r in conn.execute("SELECT path, size, mtime FROM files")}
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() != ".csv" or path.name.startswith("."):
            continue
        st = path.stat()
        rel = str(path.relative_to(root))
        if known.get(rel) == (st.st_size, st.st_mtime):
            continue
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            res = import_bytes(conn, path.read_bytes(), rel, dayfirst)
            error = None
            log.info("Imported %s: %s", rel, res)
        except Exception as exc:  # keep scanning other files
            res, error = {"rows_read": 0, "rows_new": 0, "rows_skipped": 0}, str(exc)
            log.warning("Could not import %s: %s", rel, exc)
        with _lock:
            conn.execute(
                "INSERT OR REPLACE INTO files (path, size, mtime, rows_read, rows_new, imported_at, error) VALUES (?,?,?,?,?,?,?)",
                (rel, st.st_size, st.st_mtime, res["rows_read"], res["rows_new"], now, error),
            )
            conn.commit()
        results.append({"file": rel, **res, "error": error})
    return results


def env_flag(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")
