"""Queue of posts written by the Grok Bot routine.

The routine runs on its own schedule. When a story is worth a plate it commits
queue/<YYYYMMDD-HHMM>-<slug>.json on branch grokbot-news. This module lists that
folder once and reads only the next file the local ledger has not processed.

GROKBOT_NEWS_ENABLED off: nothing here runs. The app gathers the wire itself.
DRY_RUN does not call GitHub.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from config import settings

log = logging.getLogger("tuna-starlink.grokbot-news")

REPO = "TunaStarlink/PlanetHack"
BRANCH = "grokbot-news"
_LEDGER_NAME = ".grokbot_queue.json"
_NAME = re.compile(r"^[0-9]{8}-[0-9]{4}-[a-z0-9]+(?:-[a-z0-9]+)*\.json$")
PLATE_TYPES = (
    "data-space",
    "space-datacenter",
    "planet-core",
    "data-tunnel",
    "signal-cathedral",
    "rootkit-city",
)


class QueueEmpty(RuntimeError):
    """No unprocessed queue file. The run should not draw or post."""


def auto_publish_active() -> bool:
    """AUTO_PUBLISH posts only while the Grok Bot approval hold is off."""
    return bool(settings.AUTO_PUBLISH) and not settings.GROKBOT_NEWS_ENABLED


def github_token() -> str:
    token = (settings.GITHUB_TOKEN or "").strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    return token


def github_headers(*, raw: bool) -> dict[str, str]:
    """Headers for one GitHub contents read. Authorization only when a token is set."""
    headers = {
        "Accept": "application/vnd.github.raw" if raw else "application/vnd.github+json",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
        "User-Agent": "PlanetHack/grokbot-news",
    }
    token = github_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


@dataclass
class QueuePost:
    id: str
    headline: str
    caption: str
    art_direction: str = ""
    plate_type: str = ""
    sources: list[dict[str, str]] = field(default_factory=list)
    written_at: str = ""
    filename: str = ""


def _stem(name: str) -> str:
    return name[:-5] if name.endswith(".json") else name


def _ledger_path() -> Path:
    from services import art_store

    return art_store.art_root() / _LEDGER_NAME


def load_ledger() -> dict[str, Any]:
    path = _ledger_path()
    if not path.is_file():
        return {"ids": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"ids": {}}
    if not isinstance(data, dict):
        return {"ids": {}}
    ids = data.get("ids")
    if not isinstance(ids, dict):
        data["ids"] = {}
    return data


def save_ledger(data: dict[str, Any]) -> None:
    path = _ledger_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2) + "\n"
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def processed_ids() -> set[str]:
    ids = load_ledger().get("ids") or {}
    return {str(key) for key in ids}


def remember(queue_id: str, *, status: str, run_id: str = "") -> bool:
    """Record one queue id. False when it was already recorded."""
    if not queue_id:
        return False
    data = load_ledger()
    ids = data.setdefault("ids", {})
    if queue_id in ids:
        return False
    ids[queue_id] = {
        "status": status,
        "run_id": run_id,
        "processed_at": datetime.now(timezone.utc).isoformat(),
    }
    save_ledger(data)
    return True


def note_run(queue_id: str, run_id: str) -> None:
    data = load_ledger()
    row = (data.get("ids") or {}).get(queue_id)
    if not isinstance(row, dict):
        return
    row["run_id"] = run_id
    row["status"] = "processed"
    save_ledger(data)


def pending_names(names: list[str], done: set[str] | None = None) -> list[str]:
    """Filename order is timestamp order for YYYYMMDD-HHMM-slug.json."""
    seen = done if done is not None else processed_ids()
    kept = [name for name in names if _NAME.fullmatch(name) and _stem(name) not in seen]
    kept.sort()
    return kept


def parse_queue_file(name: str, body: str) -> QueuePost | None:
    """A usable queue post, or None when the file should not become a plate."""
    if not _NAME.fullmatch(name):
        return None
    text = (body or "").lstrip("\ufeff").strip()
    if not text:
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    stem = _stem(name)
    file_id = str(data.get("id") or stem).strip()
    if file_id != stem:
        return None
    headline = " ".join(str(data.get("headline") or "").split())
    caption = str(data.get("caption") or "").strip()
    if not headline or not caption:
        return None
    sources: list[dict[str, str]] = []
    raw_sources = data.get("sources")
    if isinstance(raw_sources, list):
        for item in raw_sources:
            if not isinstance(item, dict):
                continue
            sources.append(
                {
                    "title": str(item.get("title") or ""),
                    "url": str(item.get("url") or ""),
                    "source": str(item.get("source") or ""),
                }
            )
    return QueuePost(
        id=file_id,
        headline=headline,
        caption=caption,
        art_direction=str(data.get("art_direction") or "").strip(),
        plate_type=str(data.get("plate_type") or "").strip().lower(),
        sources=sources,
        written_at=str(data.get("written_at") or "").strip(),
        filename=name,
    )


def style_for_post(post: QueuePost) -> dict[str, Any]:
    """Use plate_type when it names a core. Otherwise match the headline to a plate."""
    from services import styles

    plate = (post.plate_type or "").strip().lower()
    if plate in PLATE_TYPES:
        looks = styles.recent_looks()
        last = next((row["version"] for row in looks if row.get("id") == plate), None)
        style = styles.get_style(plate, version=styles.next_version(plate, last))
        if plate == "data-space":
            kind = styles.vehicle_kind(post.headline)
            if kind:
                style["vehicle"] = kind
        return style
    return styles.style_for_story(post.headline)


async def list_queue_names() -> list[str]:
    """One directory listing. 404 (no branch or no folder) is an empty queue."""
    url = f"https://api.github.com/repos/{REPO}/contents/queue"
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.get(
            url,
            params={"ref": BRANCH},
            headers=github_headers(raw=False),
        )
    if resp.status_code == 404:
        return []
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, list):
        return []
    names: list[str] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        if item.get("type") not in (None, "file"):
            continue
        name = str(item.get("name") or "")
        if _NAME.fullmatch(name):
            names.append(name)
    names.sort()
    return names


async def read_queue_file(name: str) -> str:
    if not _NAME.fullmatch(name):
        raise ValueError("queue name refused")
    url = f"https://api.github.com/repos/{REPO}/contents/queue/{name}"
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.get(
            url,
            params={"ref": BRANCH},
            headers=github_headers(raw=True),
        )
    resp.raise_for_status()
    return resp.text


async def has_unprocessed() -> bool:
    """True when the listing has a file the ledger does not know. Does not download it.

    A GitHub error is raised. An empty folder and a 404 are False.
    """
    if not settings.GROKBOT_NEWS_ENABLED or settings.DRY_RUN:
        return False
    names = await list_queue_names()
    return bool(pending_names(names))


async def take_next() -> QueuePost | None:
    """List the queue once, then read only the oldest file not in the ledger.

    A file that cannot be a plate is recorded as invalid and this call returns
    None, so the next run moves on instead of reading it again.
    """
    try:
        names = await list_queue_names()
    except Exception as exc:
        log.warning("grokbot queue list failed err=%s", type(exc).__name__)
        raise
    pending = pending_names(names)
    if not pending:
        return None
    name = pending[0]
    try:
        raw = await read_queue_file(name)
    except Exception as exc:
        log.warning("grokbot queue read failed name=%s err=%s", name, type(exc).__name__)
        remember(_stem(name), status="invalid")
        return None
    post = parse_queue_file(name, raw)
    if post is None:
        log.warning("grokbot queue file invalid name=%s", name)
        remember(_stem(name), status="invalid")
        return None
    if not remember(post.id, status="processing"):
        return None
    log.info("grokbot queue take id=%s plate=%s", post.id, post.plate_type or "from-headline")
    return post
