"""OAuth 2.0 user access for the posting account (BrainShare #750).

The refresh token is sealed in the credstore as X_REFRESH_TOKEN. It is read from the
credstore file every time, never from $CREDENTIALS_DIRECTORY, because a refresh may
return a new one: whatever X returns is sealed back before the access token is used.
The access token lives only in this process's memory (X gives it 7200 s).
"""

from __future__ import annotations

import base64
import fcntl
import os
import subprocess
import threading
import time
import urllib.parse

import requests

from config import CREDSTORE, settings

TOKEN_URL = "https://api.x.com/2/oauth2/token"
REFRESH_NAME = "X_REFRESH_TOKEN"
_SKEW = 120  # refresh this many seconds before X's expiry

_lock = threading.Lock()
_access: dict[str, float | str] = {"token": "", "expires": 0.0}


def _cred_path(name: str):
    return CREDSTORE / f"{name}.cred"


def refresh_token_sealed() -> bool:
    return _cred_path(REFRESH_NAME).is_file()


def _unseal(name: str) -> str:
    out = subprocess.run(
        ["systemd-creds", "--user", "decrypt", f"--name={name}", str(_cred_path(name)), "-"],
        capture_output=True,
        text=True,
        check=False,
    )
    if out.returncode != 0 or not out.stdout.strip():
        raise RuntimeError(f"{name} is not sealed or does not open")
    return out.stdout.strip()


def _seal(name: str, value: str) -> None:
    path = _cred_path(name)
    tmp = path.with_suffix(".cred.tmp")
    subprocess.run(
        ["systemd-creds", "--user", "encrypt", f"--name={name}", "-", str(tmp)],
        input=value,
        text=True,
        check=True,
        capture_output=True,
    )
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _basic() -> str:
    if not (settings.X_CLIENT_ID and settings.X_CLIENT_SECRET):
        raise RuntimeError("X_CLIENT_ID / X_CLIENT_SECRET are not sealed")
    pair = (
        f"{urllib.parse.quote(settings.X_CLIENT_ID, safe='')}:"
        f"{urllib.parse.quote(settings.X_CLIENT_SECRET, safe='')}"
    )
    return "Basic " + base64.b64encode(pair.encode()).decode()


def _refresh() -> None:
    # One refresh at a time across processes: a rotated token used twice is dead.
    with open(CREDSTORE / ".x_refresh.lock", "w") as lockf:
        fcntl.flock(lockf, fcntl.LOCK_EX)
        resp = requests.post(
            TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "refresh_token": _unseal(REFRESH_NAME),
                "client_id": settings.X_CLIENT_ID,
            },
            headers={"Authorization": _basic()},
            timeout=20,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"X token refresh refused: {resp.status_code} {resp.text[:200]}")
        tok = resp.json()
        if tok.get("refresh_token"):
            _seal(REFRESH_NAME, tok["refresh_token"])
    _access["token"] = tok["access_token"]
    _access["expires"] = time.time() + float(tok.get("expires_in") or 7200)


def access_token() -> str:
    with _lock:
        if not _access["token"] or time.time() > float(_access["expires"]) - _SKEW:
            _refresh()
        return str(_access["token"])


def auth_header() -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token()}"}
