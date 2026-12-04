"""Settings kept in /data/settings.json, edited from the web setup/settings page.

Passwords never need to go in docker-compose.yml:
  * the dashboard password is stored only as a salted PBKDF2 hash;
  * the QVR Face account password is stored in settings.json, which is written
    with permissions 600 (readable only by the app) and never sent back to the browser.

Environment variables still work as a fallback (and VAR_FILE, e.g. QVR_PASSWORD_FILE,
for Docker secrets), but values saved on the settings page take priority.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import tempfile
import threading
from pathlib import Path

DATA_DIR = Path(os.getenv("DATA_DIR", "/data"))
PATH = DATA_DIR / "settings.json"
_lock = threading.Lock()
_ITER = 240_000


def load() -> dict:
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def save(values: dict) -> None:
    with _lock:
        data = load()
        data.update(values)
        PATH.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=PATH.parent, prefix=".settings-")
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            os.replace(tmp, PATH)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)


def env(name: str, default: str = "") -> str:
    """Environment variable, or the contents of the file named by NAME_FILE."""
    file_path = os.getenv(f"{name}_FILE")
    if file_path:
        try:
            return Path(file_path).read_text(encoding="utf-8").strip()
        except OSError:
            pass
    return os.getenv(name, default)


def get(key: str, env_name: str, default: str = "") -> str:
    value = load().get(key)
    if value not in (None, ""):
        return str(value)
    return env(env_name, default)


# ---- dashboard login -------------------------------------------------------

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITER)
    return f"pbkdf2_sha256${_ITER}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def _verify_hash(password: str, stored: str) -> bool:
    try:
        _algo, iterations, salt_b64, digest_b64 = stored.split("$")
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                     base64.b64decode(salt_b64), int(iterations))
        return hmac.compare_digest(digest, base64.b64decode(digest_b64))
    except (ValueError, TypeError):
        return False


def app_user() -> str:
    return get("app_user", "APP_USER", "admin")


def login_configured() -> bool:
    return bool(load().get("app_password_hash") or env("APP_PASSWORD"))


def check_login(user: str, password: str) -> bool:
    if not hmac.compare_digest(user.encode("utf-8"), app_user().encode("utf-8")):
        return False
    stored = load().get("app_password_hash")
    if stored:
        return _verify_hash(password, stored)
    env_pw = env("APP_PASSWORD")
    return bool(env_pw) and hmac.compare_digest(password.encode("utf-8"), env_pw.encode("utf-8"))


# ---- one-time setup code ---------------------------------------------------
# Before the first login exists, the setup page asks for a code that is only
# visible to whoever installed the app (container log, or data/SETUP_CODE.txt).
# That stops anyone else on the network from claiming the dashboard first.

CODE_PATH = DATA_DIR / "SETUP_CODE.txt"
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I
_failures = {"n": 0}


def setup_code(rotate: bool = False) -> str:
    if not rotate:
        try:
            code = CODE_PATH.read_text(encoding="utf-8").split()[0].strip()
            if code:
                return code
        except (FileNotFoundError, IndexError):
            pass
    code = "".join(secrets.choice(_ALPHABET) for _ in range(8))
    CODE_PATH.parent.mkdir(parents=True, exist_ok=True)
    CODE_PATH.write_text(code + "\n\nEnter this code on the QVR Face Report setup page. "
                         "This file is deleted automatically after setup.\n", encoding="utf-8")
    _failures["n"] = 0
    return code


def check_setup_code(code: str | None) -> bool:
    ok = bool(code) and hmac.compare_digest(code.strip().upper().encode(), setup_code().encode())
    if not ok:
        _failures["n"] += 1
        if _failures["n"] >= 10:  # too many wrong guesses: new code (in log / file)
            setup_code(rotate=True)
    return ok


def clear_setup_code() -> None:
    try:
        CODE_PATH.unlink()
    except FileNotFoundError:
        pass


# ---- QVR Face connection ---------------------------------------------------

def qvr() -> dict:
    https = get("qvr_https", "QVR_HTTPS", "false").strip().lower() in ("1", "true", "yes", "on")
    return {
        "host": get("qvr_host", "QVR_HOST").strip(),
        "port": get("qvr_port", "QVR_PORT", "443" if https else "8080").strip(),
        "https": https,
        "user": get("qvr_user", "QVR_USER"),
        "password": get("qvr_password", "QVR_PASSWORD"),
    }


def public_view() -> dict:
    """Settings safe to show in the browser (no passwords)."""
    q = qvr()
    return {
        "title": get("title", "REPORT_TITLE", "QVR Face Report"),
        "app_user": app_user(),
        "qvr_host": q["host"], "qvr_port": q["port"], "qvr_https": q["https"], "qvr_user": q["user"],
        "qvr_password_set": bool(q["password"]),
        "login_configured": login_configured(),
    }
