"""Posts written by the Grok Bot news routine.

The routine commits queue/<YYYYMMDD-HHMM>-<slug>.json on branch grokbot-news.
Generate reads the next file for the style that was clicked. The file is marked
used only after the plate image exists. A failed image leaves the file for the
next Generate. Nothing here posts to X.

GROKBOT_QUEUE_DIR, when set, reads that folder instead of GitHub. Tests use it.
GROKBOT_LEDGER_PATH, when set, is the processed-id ledger.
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
_ROBOT = re.compile(r"plate inbound|delivered\. plate on the glass", re.I)


class QueueEmpty(RuntimeError):
    """No unprocessed queue file for this style. Do not draw and do not post."""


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
    override = (os.environ.get("GROKBOT_LEDGER_PATH") or "").strip()
    if override:
        return Path(override)
    from services import art_store

    return art_store.art_root() / _LEDGER_NAME


def _queue_dir() -> Path | None:
    raw = (os.environ.get("GROKBOT_QUEUE_DIR") or "").strip()
    if not raw:
        return None
    return Path(raw)


def load_ledger() -> dict[str, Any]:
    path = _ledger_path()
    if not path.is_file():
        return {"ids": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"ids": {}}
    if not isinstance(data, dict) or not isinstance(data.get("ids"), dict):
        return {"ids": {}}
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


def mark_done(queue_id: str, run_id: str) -> None:
    """Record a queue id after its plate image exists. A second call is a no-op."""
    if not queue_id:
        return
    data = load_ledger()
    ids = data.setdefault("ids", {})
    if queue_id in ids and (ids[queue_id] or {}).get("status") == "complete":
        return
    ids[queue_id] = {
        "status": "complete",
        "run_id": run_id,
        "processed_at": datetime.now(timezone.utc).isoformat(),
    }
    save_ledger(data)


def mark_invalid(queue_id: str) -> None:
    """A file that cannot be a plate. A read error must not call this."""
    if not queue_id:
        return
    data = load_ledger()
    ids = data.setdefault("ids", {})
    if queue_id in ids:
        return
    ids[queue_id] = {
        "status": "invalid",
        "run_id": "",
        "processed_at": datetime.now(timezone.utc).isoformat(),
    }
    save_ledger(data)


def pending_names(names: list[str], done: set[str] | None = None) -> list[str]:
    seen = done if done is not None else processed_ids()
    kept = [name for name in names if _NAME.fullmatch(name) and _stem(name) not in seen]
    kept.sort()
    return kept


def news_caption(text: str) -> str:
    """The routine's caption with any robot poem paragraphs removed."""
    kept: list[str] = []
    for part in (text or "").split("\n\n"):
        block = part.strip()
        if not block or _ROBOT.search(block):
            continue
        kept.append(block)
    return "\n\n".join(kept).strip()


def parse_queue_file(name: str, body: str) -> QueuePost | None:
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
    file_id = str(data.get("id") or "").strip()
    if file_id != stem:
        return None
    headline = " ".join(str(data.get("headline") or "").split())
    caption = news_caption(str(data.get("caption") or ""))
    plate = str(data.get("plate_type") or "").strip().lower()
    if not headline or not caption or plate not in PLATE_TYPES:
        return None
    sources: list[dict[str, str]] = []
    raw_sources = data.get("sources")
    if isinstance(raw_sources, list):
        for item in raw_sources:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            if not url:
                continue
            sources.append(
                {
                    "title": str(item.get("title") or "").strip(),
                    "url": url,
                    "source": str(item.get("source") or "").strip(),
                }
            )
    if not sources:
        return None
    return QueuePost(
        id=file_id,
        headline=headline,
        caption=caption,
        art_direction=" ".join(str(data.get("art_direction") or "").split()),
        plate_type=plate,
        sources=sources,
        written_at=str(data.get("written_at") or "").strip(),
        filename=name,
    )


def style_for_post(post: QueuePost) -> dict[str, Any]:
    """The queued plate type, walked to the next skin. The headline does not pick a different world."""
    from services import styles

    plate = post.plate_type
    looks = styles.recent_looks()
    last = next((row.get("version") for row in looks if row.get("id") == plate), None)
    style = styles.get_style(plate, version=styles.next_version(plate, last))
    if plate == "data-space":
        kind = styles.vehicle_kind(post.headline)
        if kind:
            style["vehicle"] = kind
    return style


def github_headers(*, raw: bool) -> dict[str, str]:
    token = (os.environ.get("GITHUB_TOKEN") or "").strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    headers = {
        "Accept": "application/vnd.github.raw" if raw else "application/vnd.github+json",
        "Cache-Control": "no-cache",
        "User-Agent": "PlanetHack/grokbot-news",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


async def list_queue_names() -> list[str]:
    folder = _queue_dir()
    if folder is not None:
        if not folder.is_dir():
            return []
        return sorted(path.name for path in folder.iterdir() if path.is_file() and _NAME.fullmatch(path.name))
    url = f"https://api.github.com/repos/{REPO}/contents/queue"
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.get(url, params={"ref": BRANCH}, headers=github_headers(raw=False))
    if resp.status_code == 404:
        return []
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, list):
        return []
    names = [
        str(item.get("name") or "")
        for item in data
        if isinstance(item, dict) and item.get("type") in (None, "file") and _NAME.fullmatch(str(item.get("name") or ""))
    ]
    names.sort()
    return names


async def read_queue_file(name: str) -> str:
    if not _NAME.fullmatch(name):
        raise ValueError("queue name refused")
    folder = _queue_dir()
    if folder is not None:
        return (folder / name).read_text(encoding="utf-8")
    url = f"https://api.github.com/repos/{REPO}/contents/queue/{name}"
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.get(url, params={"ref": BRANCH}, headers=github_headers(raw=True))
    resp.raise_for_status()
    return resp.text


async def next_post(style_id: str) -> QueuePost | None:
    """Oldest unprocessed file for this plate type. Does not mark it used.

    A file that cannot be a plate is marked invalid. A network or read error
    is raised and the file stays in the queue.
    """
    wanted = (style_id or "").strip().lower()
    if wanted not in PLATE_TYPES:
        return None
    names = await list_queue_names()
    for name in pending_names(names):
        raw = await read_queue_file(name)
        post = parse_queue_file(name, raw)
        if post is None:
            log.warning("grokbot queue file invalid name=%s", name)
            mark_invalid(_stem(name))
            continue
        if post.plate_type != wanted:
            continue
        return post
    return None
