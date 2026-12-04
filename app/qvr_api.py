"""Pull detections straight from the QVR Face API (no CSV export needed).

Uses two calls, both documented in the QVR Face API 2.3 swagger:
  * QTS login  -> /cgi-bin/authLogin.cgi  (returns the session id "sid")
  * detections -> {base}/logs/detection_log?sid=...&sort_field=detected_timestamp&dir=asc
                  with start/end date and start/max_results paging

Sync is incremental: it remembers the last detection time it stored and asks for
everything from one day before that (duplicates are ignored by uid).
"""
from __future__ import annotations

import base64
import json
import logging
import os
import re
import ssl
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date, datetime, timedelta

import coverage
import ingest
import settings

log = logging.getLogger("qvr.api")

PAGE_SIZE = 1000
MAPPING_VERSION = "4"  # bump when to_record() changes: the backfill window is re-pulled once


class QvrApiError(RuntimeError):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status  # HTTP status code, when the error came from an HTTP reply


class QvrClient:
    def __init__(self, cfg: dict | None = None) -> None:
        cfg = cfg if cfg is not None else settings.qvr()
        self.host = cfg["host"]
        self.port = cfg["port"]
        self.https = cfg["https"]
        self.verify_ssl = ingest.env_flag("QVR_VERIFY_SSL", False)
        self.user = cfg["user"]
        self.password = cfg["password"]
        self.base_path = os.getenv("QVR_BASE_PATH", "/qvrfaceinsight/apis").rstrip("/")
        self.timeout = int(os.getenv("QVR_TIMEOUT_SECONDS", "60"))
        self.sid: str | None = None
        self._ctx = ssl.create_default_context()
        if not self.verify_ssl:  # NAS usually has a self-signed certificate
            self._ctx.check_hostname = False
            self._ctx.verify_mode = ssl.CERT_NONE

    @property
    def enabled(self) -> bool:
        return bool(self.host and self.user and self.password)

    @property
    def root(self) -> str:
        return f"{'https' if self.https else 'http'}://{self.host}:{self.port}"

    def _get(self, url: str) -> bytes:
        req = urllib.request.Request(url, headers={"User-Agent": "qvr-face-report"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self._ctx) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            body = exc.read()[:300].decode("utf-8", "replace")
            raise QvrApiError(f"HTTP {exc.code} from {url.split('?')[0]}: {body}", status=exc.code) from exc
        except urllib.error.URLError as exc:
            raise QvrApiError(f"Cannot reach {self.root}: {exc.reason}") from exc

    def login(self) -> str:
        params = urllib.parse.urlencode({
            "user": self.user,
            "pwd": base64.b64encode(self.password.encode("utf-8")).decode("ascii"),
            "serviceKey": "1",
        })
        xml = self._get(f"{self.root}/cgi-bin/authLogin.cgi?{params}").decode("utf-8", "replace")
        sid = re.search(r"<authSid><!\[CDATA\[(.*?)\]\]></authSid>", xml)
        passed = re.search(r"<authPassed><!\[CDATA\[(\d)\]\]></authPassed>", xml)
        if passed and passed.group(1) == "1" and sid and sid.group(1):
            self.sid = sid.group(1)
            return self.sid
        if "need_2sv" in xml or "<need_2sv>" in xml or "emergencyTryCount" in xml:
            raise QvrApiError("This NAS account uses 2-step verification. Use a separate account without 2-step verification for the report app.")
        raise QvrApiError("NAS login failed: check QVR_USER / QVR_PASSWORD (the account must be in the administrators group)")

    def _api(self, path: str, params: dict) -> dict:
        if not self.sid:
            self.login()
        for attempt in (1, 2):
            query = urllib.parse.urlencode({"sid": self.sid, **params})
            try:
                raw = self._get(f"{self.root}{self.base_path}{path}?{query}")
            except QvrApiError as exc:
                if attempt == 1 and exc.status == 401:  # HTTP 401: session expired -> log in again once
                    self.login()
                    continue
                raise
            try:
                data = json.loads(raw.decode("utf-8"))
            except ValueError as exc:
                raise QvrApiError(f"Unexpected reply from QVR Face API {path}: {raw[:200]!r}") from exc
            code = data.get("error_code", 0)
            if code in (0, "0", None):
                return data
            if attempt == 1 and str(code).lower() in ("3221488647", "0xc0040407"):  # Unauthorized -> sid expired
                self.login()
                continue
            raise QvrApiError(f"QVR Face API {path} error {code}: {data.get('error_message')}")
        raise QvrApiError("QVR Face API: unauthorized after re-login")

    def ping(self) -> bool:
        raw = self._get(f"{self.root}{self.base_path}/ping")
        return json.loads(raw.decode("utf-8")).get("error_code", 1) in (0, "0")

    def detection_logs(self, start: date, end: date):
        """Yield raw log items between two dates (inclusive), oldest first."""
        offset = 0
        while True:
            data = self._api("/logs/detection_log", {
                "sort_field": "detected_timestamp", "dir": "asc",
                "start": offset, "max_results": PAGE_SIZE,
                "start_year": f"{start.year:04d}", "start_month": f"{start.month:02d}", "start_day": f"{start.day:02d}",
                "end_year": f"{end.year:04d}", "end_month": f"{end.month:02d}", "end_day": f"{end.day:02d}",
            })
            items = data.get("items") or data.get("logs") or []
            total = data.get("totalItems") or data.get("total") or 0
            yield from items
            offset += len(items)
            if not items or offset >= total:
                break


def to_record(item: dict) -> dict | None:
    ts_text = item.get("detected_time")
    ts = None
    if ts_text:
        try:
            ts = datetime.strptime(ts_text[:19], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            ts = None
    if ts is None and item.get("detected_timestamp"):
        ts = datetime.fromtimestamp(int(item["detected_timestamp"]) / 1000)  # container TZ
    if ts is None:
        return None
    age = item.get("age")
    gender = str(item.get("gender") or "").strip().lower()
    emotion = str(item.get("emotion") or "").strip()
    rec = {
        "number": str(item.get("sequence")) if item.get("sequence") not in (None, "") else None,
        "ts": ts.strftime("%Y-%m-%d %H:%M:%S"),
        "camera": item.get("task_name") or None,
        "name": item.get("profile_name") or None,
        "profile_key": item.get("profile_key") or item.get("key") or None,
        "grp": item.get("group_name") or None,
        "gender": ingest.GENDER_MAP.get(gender, gender.capitalize() or None),
        "age": age if isinstance(age, int) and age >= 0 else None,
        "emotion": emotion.capitalize() if emotion and emotion != "--" else None,
        "mask": item.get("mask") if item.get("mask") in ("Yes", "No") else None,
    }
    sno = item.get("stranger_no")
    sid = item.get("stranger_id")
    ingest.classify(rec, object_type=str(item.get("object_type") or "") or None,
                    stranger_no=str(sno) if sno not in (None, "") else None,
                    stranger_id=str(sid) if sid not in (None, "") else None,
                    fallback=f"api|{item.get('sequence')}|{item.get('detected_timestamp')}")
    return rec


def _meta_get(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else None


def _meta_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))
    conn.commit()


def sync(conn: sqlite3.Connection, client: QvrClient) -> dict:
    """Pull new detections. After a mapping change, the whole backfill window is
    downloaded first and then applied in one transaction. Local history is never
    deleted: an old row is only replaced when the NAS re-sent that same detection."""
    backfill_days = int(os.getenv("QVR_BACKFILL_DAYS", "90"))
    full = _meta_get(conn, "api_mapping_version") != MAPPING_VERSION
    last = None if full else _meta_get(conn, "api_last_ts")
    today = date.today()
    start = (datetime.strptime(last[:10], "%Y-%m-%d").date() - timedelta(days=1)) if last \
        else today - timedelta(days=backfill_days)
    read = new = 0
    newest = last
    batch: list[dict] = []
    seen_types: Counter = Counter()
    for item in client.detection_logs(start, today):
        seen_types[str(item.get("object_type"))] += 1
        rec = to_record(item)
        if not rec:
            continue
        batch.append(rec)
        read += 1
        if newest is None or rec["ts"] > newest:
            newest = rec["ts"]
        if not full and len(batch) >= PAGE_SIZE:
            new += ingest.insert_records(conn, batch, "api")
            batch = []
    if full:
        new = ingest.replace_superseded(conn, batch, "api")
    elif batch:
        new += ingest.insert_records(conn, batch, "api")
    if newest:
        _meta_set(conn, "api_last_ts", newest)
    coverage.record(conn, "api", start, today)  # the whole requested range arrived successfully
    _meta_set(conn, "api_mapping_version", MAPPING_VERSION)
    conn.execute("DELETE FROM meta WHERE key='api_resync_pending'")  # flag used by v1.4, no longer needed
    conn.commit()
    return {"from": start.isoformat(), "to": today.isoformat(), "rows_read": read, "rows_new": new,
            "full_resync": full, "object_types": dict(seen_types)}
