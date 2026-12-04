"""QVR Face Report: a small web app that turns QVR Face CSV logs into a dashboard.

Runs as a single container on a QNAP NAS (Container Station). Passwords and the
QVR Face connection are set on the web setup page (stored in /data/settings.json);
other options come from environment variables, see docker-compose.yml.
"""
from __future__ import annotations

import csv
import io
import logging
import os
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from pydantic import BaseModel
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles

import analytics
import coverage
import ingest
import pdf_report
import qvr_api
import reports
import settings

VERSION = "1.6"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("qvr")

DATA_DIR = Path(os.getenv("DATA_DIR", "/data"))
INBOX_DIR = Path(os.getenv("INBOX_DIR", str(DATA_DIR / "inbox")))
DB_PATH = DATA_DIR / "qvr_face.db"
VISIT_WINDOW = int(os.getenv("VISIT_WINDOW_MINUTES", "30"))
SCAN_INTERVAL = int(os.getenv("SCAN_INTERVAL_SECONDS", "60"))
DAYFIRST = ingest.env_flag("DATE_DAY_FIRST", False)
DEFAULT_LANG = os.getenv("DEFAULT_LANG", "zh")
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "50"))
API_SYNC_MINUTES = int(os.getenv("QVR_SYNC_MINUTES", "10"))

DATA_DIR.mkdir(parents=True, exist_ok=True)
(INBOX_DIR / "uploads").mkdir(parents=True, exist_ok=True)

app = FastAPI(title="QVR Face Report", docs_url=None, redoc_url=None)


@app.middleware("http")
async def _no_stale_files(request, call_next):
    """Make browsers check for a newer page/script after the app is updated."""
    response = await call_next(request)
    if request.url.path == "/" or request.url.path in ("/setup", "/settings") or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response
security = HTTPBasic(auto_error=False)
_state = {"last_scan": None, "last_results": [],
          "api": {"enabled": False, "last_sync": None, "last_result": None, "error": None}}
_api_lock = threading.Lock()
_report_lock = threading.Lock()


def _run_reports() -> dict | None:
    """Build/refresh monthly reports and apply retention. Safe to call often."""
    with _report_lock:
        conn = ingest.connect(str(DB_PATH))
        try:
            return reports.maintain(conn, VISIT_WINDOW)
        except Exception:
            log.exception("Monthly report housekeeping failed")
            return None
        finally:
            conn.close()


def _report_loop() -> None:
    while True:
        _run_reports()
        time.sleep(3600)


def _run_api_sync() -> dict:
    client = qvr_api.QvrClient()
    _state["api"]["enabled"] = client.enabled
    if not client.enabled:
        raise HTTPException(400, "QVR Face API is not configured: open Settings and fill in the NAS connection")
    with _api_lock:
        conn = ingest.connect(str(DB_PATH))
        try:
            result = qvr_api.sync(conn, client)
            _state["api"].update(last_result=result, error=None)
            log.info("API sync: %s", result)
            if result["rows_new"] or result.get("full_resync"):
                _run_reports()
            return result
        except qvr_api.QvrApiError as exc:
            _state["api"]["error"] = str(exc)
            log.warning("API sync failed: %s", exc)
            raise
        finally:
            _state["api"]["last_sync"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            conn.close()


_api_wake = threading.Event()


def _api_loop() -> None:
    while True:
        if qvr_api.QvrClient().enabled:
            try:
                _run_api_sync()
            except Exception:
                pass  # error already recorded in _state; retry next round
        _api_wake.wait(max(1, API_SYNC_MINUTES) * 60)  # settings page can wake it early
        _api_wake.clear()


def db():
    conn = ingest.connect(str(DB_PATH))
    try:
        yield conn
    finally:
        conn.close()


def require_login(creds: HTTPBasicCredentials | None = Depends(security)) -> None:
    if not settings.login_configured():
        raise HTTPException(status.HTTP_403_FORBIDDEN, "setup_required")
    if creds is None or not settings.check_login(creds.username, creds.password):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Login required",
                            headers={"WWW-Authenticate": 'Basic realm="QVR Face Report"'})


def _scan_loop() -> None:
    while True:
        try:
            conn = ingest.connect(str(DB_PATH))
            results = ingest.scan_folder(conn, str(INBOX_DIR), DAYFIRST)
            conn.close()
            _state["last_scan"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            if results:
                _state["last_results"] = results
                if any(r.get("rows_new") for r in results):
                    _run_reports()
        except Exception:
            log.exception("Folder scan failed")
        time.sleep(max(10, SCAN_INTERVAL))


@app.on_event("startup")
def _startup() -> None:
    conn = ingest.connect(str(DB_PATH))
    reports.ensure_schema(conn)
    conn.close()
    threading.Thread(target=_report_loop, daemon=True).start()
    if not settings.login_configured():
        log.warning("Not set up yet. Open the dashboard in a browser. SETUP CODE: %s "
                    "(also in data/SETUP_CODE.txt)", settings.setup_code())
    threading.Thread(target=_scan_loop, daemon=True).start()
    _state["api"]["enabled"] = qvr_api.QvrClient().enabled
    threading.Thread(target=_api_loop, daemon=True).start()
    log.info("QVR Face API sync every %s min (when configured)", API_SYNC_MINUTES)
    log.info("Watching %s every %ss, visit window %s min", INBOX_DIR, SCAN_INTERVAL, VISIT_WINDOW)


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(400, f"Bad date: {value}")


def _filters(start: str | None, end: str | None, camera: list[str] | None, visitor_type: str | None):
    return _parse_date(start), _parse_date(end), [c for c in (camera or []) if c], visitor_type or None


@app.get("/api/config", dependencies=[Depends(require_login)])
def config():
    return {"title": settings.public_view()["title"], "default_lang": DEFAULT_LANG,
            "visit_window": VISIT_WINDOW, "version": VERSION}


@app.get("/api/status", dependencies=[Depends(require_login)])
def status_(conn=Depends(db)):
    row = conn.execute("SELECT COUNT(*) n, MIN(ts) first, MAX(ts) last FROM detections").fetchone()
    files = [dict(r) for r in conn.execute(
        "SELECT path, rows_read, rows_new, imported_at, error FROM files ORDER BY imported_at DESC LIMIT 20")]
    cameras = [r[0] for r in conn.execute(
        "SELECT DISTINCT camera FROM detections WHERE camera IS NOT NULL ORDER BY camera")]
    return {
        "detections": row["n"], "first": row["first"], "last": row["last"],
        "cameras": cameras, "files": files, "last_scan": _state["last_scan"], "api": _state["api"],
    }


@app.post("/api/sync", dependencies=[Depends(require_login)])
def sync_now():
    try:
        return _run_api_sync()
    except qvr_api.QvrApiError as exc:
        raise HTTPException(502, str(exc))


@app.get("/api/summary", dependencies=[Depends(require_login)])
def summary(start: str | None = None, end: str | None = None,
            camera: list[str] | None = Query(None), visitor_type: str | None = None, conn=Depends(db)):
    s, e, cams, vt = _filters(start, end, camera, visitor_type)
    visits, unidentified = analytics.load_visits(conn, s, e, cams, vt, VISIT_WINDOW)
    first, last = conn.execute("SELECT MIN(ts), MAX(ts) FROM detections").fetchone()
    cov = None
    if first:
        c_start = s or date.fromisoformat(first[:10])
        c_end = e or max(date.fromisoformat(last[:10]), date.today())
        if (c_end - c_start).days > 400:  # keep "all time" readable
            c_start = c_end - timedelta(days=400)
        cov = coverage.info(conn, c_start, c_end)
    return analytics.summarize(visits, s, e, unidentified, cov)


@app.get("/api/visits.csv", dependencies=[Depends(require_login)])
def visits_csv(start: str | None = None, end: str | None = None,
               camera: list[str] | None = Query(None), visitor_type: str | None = None, conn=Depends(db)):
    s, e, cams, vt = _filters(start, end, camera, visitor_type)
    visits, _ = analytics.load_visits(conn, s, e, cams, vt, VISIT_WINDOW)
    buf = io.StringIO()
    buf.write("﻿")  # BOM so Excel opens UTF-8 correctly
    cols = ["first_seen", "last_seen", "name", "visitor_type", "gender", "age", "age_group", "camera",
            "emotion", "mask", "detections"]
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for v in visits:
        w.writerow({**v, "first_seen": v["first_seen"].strftime("%Y-%m-%d %H:%M:%S"),
                    "last_seen": v["last_seen"].strftime("%Y-%m-%d %H:%M:%S")})
    buf.seek(0)
    name = f"qvr_face_visits_{datetime.now():%Y%m%d}.csv"
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.post("/api/upload", dependencies=[Depends(require_login)])
async def upload(files: list[UploadFile] = File(...), conn=Depends(db)):
    results = []
    for f in files:
        raw = await f.read()
        if len(raw) > MAX_UPLOAD_MB * 1024 * 1024:
            results.append({"file": f.filename, "error": f"File larger than {MAX_UPLOAD_MB} MB"})
            continue
        safe = "".join(ch for ch in Path(f.filename or "upload.csv").name if ch.isalnum() or ch in "._- ") or "upload.csv"
        if not safe.lower().endswith(".csv"):
            safe += ".csv"
        dest = INBOX_DIR / "uploads" / f"{datetime.now():%Y%m%d_%H%M%S}_{safe}"
        dest.write_bytes(raw)
        try:
            res = ingest.import_bytes(conn, raw, str(dest.relative_to(INBOX_DIR)), DAYFIRST)
            st = dest.stat()
            conn.execute(
                "INSERT OR REPLACE INTO files (path, size, mtime, rows_read, rows_new, imported_at, error) VALUES (?,?,?,?,?,?,NULL)",
                (str(dest.relative_to(INBOX_DIR)), st.st_size, st.st_mtime, res["rows_read"], res["rows_new"],
                 datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
            conn.commit()
            results.append({"file": f.filename, **res, "error": None})
        except Exception as exc:
            dest.unlink(missing_ok=True)
            results.append({"file": f.filename, "error": str(exc)})
    if any(r.get("rows_new") for r in results):
        threading.Thread(target=_run_reports, daemon=True).start()
    return {"results": results}


@app.post("/api/rescan", dependencies=[Depends(require_login)])
def rescan(conn=Depends(db)):
    results = ingest.scan_folder(conn, str(INBOX_DIR), DAYFIRST)
    _state["last_scan"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return {"results": results}


@app.get("/api/reports", dependencies=[Depends(require_login)])
def list_reports(conn=Depends(db)):
    return {"reports": reports.list_reports(conn), "keep_months": reports.keep_months()}


@app.get("/api/reports/{period}", dependencies=[Depends(require_login)])
def get_report(period: str, camera: str | None = None, visitor_type: str | None = None, conn=Depends(db)):
    _check_period(period)
    rep = reports.get_report(conn, period, camera, visitor_type)
    if not rep:
        raise HTTPException(404, "Report not found")
    return rep


def _check_period(period: str) -> None:
    if not (len(period) == 7 and period[4] == "-" and period.replace("-", "").isdigit()):
        raise HTTPException(400, "Bad period")


@app.get("/api/reports/{period}/summary.csv", dependencies=[Depends(require_login)])
def report_csv(period: str, camera: str | None = None, visitor_type: str | None = None, conn=Depends(db)):
    """CSV of the stored report figures: always matches what the report screen shows."""
    _check_period(period)
    rep = reports.get_report(conn, period, camera, visitor_type)
    if not rep:
        raise HTTPException(404, "Report not found")
    name = f"qvr_face_report_{period}.csv"
    return StreamingResponse(iter([reports.summary_csv(rep, camera, visitor_type)]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/api/reports/{period}/report.pdf", dependencies=[Depends(require_login)])
def report_pdf(period: str, camera: str | None = None, visitor_type: str | None = None,
               lang: str | None = None, conn=Depends(db)):
    """Management PDF (summary page + details) built from the stored report."""
    _check_period(period)
    rep = reports.get_report(conn, period, camera, visitor_type)
    if not rep:
        raise HTTPException(404, "Report not found")
    y, m = int(period[:4]), int(period[5:7])
    prev_period = f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"
    prev = reports.get_report(conn, prev_period, camera, visitor_type)
    pdf = pdf_report.build(rep, prev, settings.public_view()["title"], lang if lang in ("zh", "en") else DEFAULT_LANG,
                           camera, visitor_type, VERSION)
    return StreamingResponse(iter([pdf]), media_type="application/pdf",
                             headers={"Content-Disposition": f'attachment; filename="qvr_face_report_{period}.pdf"'})


@app.post("/api/reports/{period}/regenerate", dependencies=[Depends(require_login)])
def regenerate_report(period: str, conn=Depends(db)):
    _check_period(period)
    with _report_lock:
        try:
            return reports.generate(conn, period, VISIT_WINDOW)
        except reports.ReportFrozen:
            raise HTTPException(409, "report_frozen: raw records for this month were deleted, the stored report is kept as it is")


@app.get("/healthz")
def healthz():
    return JSONResponse({"ok": True})


STATIC = Path(__file__).parent / "static"


def _page(name: str) -> HTMLResponse:
    """Serve a page with ?v=VERSION on its CSS/JS links, so an update never mixes old and new files."""
    html = (STATIC / name).read_text(encoding="utf-8")
    for asset in ("/static/style.css", "/static/app.js", "/static/vendor/chart.umd.js"):
        html = html.replace(f'"{asset}"', f'"{asset}?v={VERSION}"')
    return HTMLResponse(html)


@app.get("/")
def index(creds: HTTPBasicCredentials | None = Depends(security)):
    if not settings.login_configured():
        return RedirectResponse("/setup", status_code=303)
    require_login(creds)
    return _page("index.html")


@app.get("/setup")
def setup_page():
    if settings.login_configured():
        return RedirectResponse("/", status_code=303)
    return _page("settings.html")


@app.get("/settings", dependencies=[Depends(require_login)])
def settings_page():
    return _page("settings.html")


class SettingsIn(BaseModel):
    setup_code: str | None = None        # first-time setup only
    title: str | None = None
    app_user: str | None = None
    app_password: str | None = None      # empty = keep current
    qvr_host: str | None = None
    qvr_port: str | None = None
    qvr_https: bool | None = None
    qvr_user: str | None = None
    qvr_password: str | None = None      # empty = keep current


def _apply_settings(body: SettingsIn) -> None:
    values: dict = {}
    for key in ("title", "app_user", "qvr_host", "qvr_port", "qvr_user"):
        v = getattr(body, key)
        if v is not None:
            values[key] = v.strip()
    if body.qvr_https is not None:
        values["qvr_https"] = "true" if body.qvr_https else "false"
    if body.app_password:
        if len(body.app_password) < 8:
            raise HTTPException(400, "password_too_short")
        values["app_password_hash"] = settings.hash_password(body.app_password)
    if body.qvr_password:
        values["qvr_password"] = body.qvr_password
    if values.get("app_user") == "":
        raise HTTPException(400, "user_required")
    settings.save(values)
    _api_wake.set()  # sync straight away with the new connection


def _test_connection(body: SettingsIn) -> dict:
    current = settings.qvr()
    https = current["https"] if body.qvr_https is None else body.qvr_https
    cfg = {
        "host": (body.qvr_host or current["host"]).strip(),
        "port": (body.qvr_port or current["port"] or ("443" if https else "8080")).strip(),
        "https": https,
        "user": body.qvr_user or current["user"],
        "password": body.qvr_password or current["password"],
    }
    client = qvr_api.QvrClient(cfg)
    if not client.enabled:
        return {"ok": False, "error": "missing_fields"}
    try:
        client.login()
        tasks = client._api("/stream_tasks", {}).get("tasks", [])
        return {"ok": True, "tasks": [t.get("name") for t in tasks]}
    except qvr_api.QvrApiError as exc:
        return {"ok": False, "error": str(exc)}


@app.get("/api/setup/state")
def setup_state():
    return {"login_configured": settings.login_configured()}


def _require_setup_code(body: SettingsIn) -> None:
    if settings.login_configured():
        raise HTTPException(409, "already_set_up")
    if not settings.check_setup_code(body.setup_code):
        log.warning("Wrong setup code entered. Current code: %s", settings.setup_code())
        raise HTTPException(403, "bad_setup_code")


@app.post("/api/setup")
def setup(body: SettingsIn):
    _require_setup_code(body)
    if not body.app_password:
        raise HTTPException(400, "password_required")
    _apply_settings(body)
    settings.clear_setup_code()
    log.info("Initial setup completed")
    return {"ok": True}


@app.post("/api/setup/test")
def setup_test(body: SettingsIn):
    _require_setup_code(body)
    return _test_connection(body)


@app.get("/api/settings", dependencies=[Depends(require_login)])
def get_settings():
    return {**settings.public_view(), "api": _state["api"]}


@app.post("/api/settings", dependencies=[Depends(require_login)])
def post_settings(body: SettingsIn):
    _apply_settings(body)
    return {"ok": True}


@app.post("/api/settings/test", dependencies=[Depends(require_login)])
def settings_test(body: SettingsIn):
    return _test_connection(body)


app.mount("/static", StaticFiles(directory=STATIC), name="static")
