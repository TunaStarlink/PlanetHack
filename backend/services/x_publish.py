"""X publish: one post with the plate image and its caption, then one reply.

X rules for the posting account (Steven, BrainShare #750): the post carries no link.
The reply carries the plate link and nothing else, unless GROKBOT_NEWS_ENABLED is on.
Then the reply is "Check the plate on my space television: " plus the plate link.
One attempt per call: a refusal (403, 429, anything) stops the run and is raised,
never retried with reworded text. A run that already has a post is never posted again.
Posts with OAuth 2.0 (services/x_auth.py).
"""

from __future__ import annotations

import importlib.util
import json
import logging
import re
import subprocess
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from config import settings
from services import art_store

log = logging.getLogger("tuna-starlink.x_publish")
_TWEET_MAX = 4000
_PLATE_ORIGIN = "https://planethack.space"
_PLATE_REPLY_PREFIX = "Check the plate on my space television: "
_RUN_ID = re.compile(r"^[A-Za-z0-9_-]+$")
API = "https://api.x.com/2"


def x_credentials_ready() -> bool:
    from services import x_auth

    return bool(settings.X_CLIENT_ID and settings.X_CLIENT_SECRET and x_auth.refresh_token_sealed())


def _clip(text: str, limit: int = _TWEET_MAX) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[: max(limit - 1, 1)].rsplit(" ", 1)[0].rstrip(",;:·-–—")
    if not cut:
        cut = text[: max(limit - 1, 1)]
    return cut + "…"


def plate_url_for(run_id: str | None) -> str | None:
    """Public glass for one plate. The path is a 7-character code, not the run id."""
    rid = (run_id or "").strip()
    if not _RUN_ID.fullmatch(rid):
        return None
    return f"{_PLATE_ORIGIN}/p/{_export_module().plate_code(rid)}"


def build_main_post(meta: dict[str, Any] | None = None) -> str:
    """Main X body: the Tuna Starlink caption only. No link, no hashtags."""
    meta = meta or {}
    from services.xai_chat import _clean_post_body

    body = (meta.get("caption") or meta.get("stream_slug") or "").strip()
    if not body:
        for line in (meta.get("events") or "").splitlines():
            line = line.strip().lstrip("-• ").strip()
            if line:
                body = line
                break
    if not body:
        body = "A live story from the wire."
    # The cleaner strips URLs and hashtags; strip any URL it let through as well.
    body = _clean_post_body(body, _TWEET_MAX) or "A live story from the wire."
    body = re.sub(r"https?://\S+", "", re.sub(r"#\w+", "", body))
    body = re.sub(r"[ \t]{2,}", " ", body).strip()
    return _clip(body or "A live story from the wire.", _TWEET_MAX)


def build_link_reply(run_id: str | None) -> str | None:
    """The reply under the post. Flag off: the plate link alone. Flag on: the studio line plus the link."""
    link = plate_url_for(run_id)
    if not link:
        return None
    if settings.GROKBOT_NEWS_ENABLED:
        return f"{_PLATE_REPLY_PREFIX}{link}"
    return link


def _x_error(what: str, resp: requests.Response) -> RuntimeError:
    return RuntimeError(f"X {what} refused: {resp.status_code} {resp.text[:300]}")


def _upload_image(img_path: str) -> str:
    from services import x_auth

    with open(img_path, "rb") as fh:
        resp = requests.post(
            f"{API}/media/upload",
            headers=x_auth.auth_header(),
            files={"media": (Path(img_path).name, fh)},
            data={"media_category": "tweet_image"},
            timeout=120,
        )
    if resp.status_code not in (200, 201):
        raise _x_error("media upload", resp)
    return str(resp.json()["data"]["id"])


def _create_post(body: dict[str, Any]) -> str:
    from services import x_auth

    resp = requests.post(f"{API}/tweets", headers=x_auth.auth_header(), json=body, timeout=30)
    if resp.status_code not in (200, 201):
        raise _x_error("post", resp)
    return str(resp.json()["data"]["id"])


def _post_url(post_id: str) -> str:
    handle = settings.X_ACCOUNT_HANDLE.lstrip("@") or "i"  # x.com/i/status/<id> works without a handle
    return f"https://x.com/{handle}/status/{post_id}"


def _post_link_reply(meta: dict[str, Any]) -> dict[str, Any]:
    """One reply under meta's post with the plate link. Saved in meta; never twice."""
    if meta.get("x_reply_id"):
        return {"x_reply_id": meta["x_reply_id"], "reply_failed": False}
    link = build_link_reply(str(meta.get("run_id") or ""))
    if not link:
        return {"x_reply_id": None, "reply_failed": False, "reply_error": "no plate link"}
    try:
        reply_id = _create_post({"text": link, "reply": {"in_reply_to_tweet_id": meta["x_post_id"]}})
    except Exception as e:
        log.warning("link reply failed run=%s: %s", meta.get("run_id"), e)
        meta["x_reply_error"] = f"{type(e).__name__}: {e}"
        art_store.save_run(meta)
        return {"x_reply_id": None, "reply_failed": True, "reply_error": meta["x_reply_error"]}
    meta["x_reply_id"] = reply_id
    meta["x_reply_text"] = link
    meta.pop("x_reply_error", None)
    art_store.save_run(meta)
    return {"x_reply_id": reply_id, "reply_failed": False}


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _art_root() -> Path:
    art = Path(settings.ART_STORAGE_PATH).expanduser()
    if art.is_absolute():
        return art
    from_backend = (_repo_root() / "backend" / art).resolve()
    if from_backend.is_dir():
        return from_backend
    return (Path.cwd() / art).resolve()


def _export_module():
    path = _repo_root() / "scripts" / "export_public_feed.py"
    spec = importlib.util.spec_from_file_location("export_public_feed", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def export_public_feed() -> dict[str, Any]:
    module = _export_module()
    return module.export_feed(_art_root(), _repo_root() / "public" / "public")


def _sync_site(args: list[str]) -> None:
    script = _repo_root() / "scripts" / "sync-public-site.sh"
    proc = subprocess.run(
        [str(script), *args],
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"site sync failed ({' '.join(args)}): {detail}")


def _http_get(url: str) -> bytes:
    req = urllib.request.Request(
        url,
        headers={"Cache-Control": "no-cache", "Pragma": "no-cache"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            if resp.status != 200:
                raise RuntimeError(f"{url} returned {resp.status}")
            return resp.read()
    except urllib.error.URLError as e:
        raise RuntimeError(f"{url} failed: {e}") from e


def require_plate_on_site(run_id: str) -> None:
    """The jpg is really an image, and feed.json lists this id. Then we may tweet."""
    if not _RUN_ID.fullmatch(run_id):
        raise RuntimeError(f"refusing to check a bad run id: {run_id}")
    jpg = _http_get(f"{_PLATE_ORIGIN}/media/{run_id}.jpg")
    if not jpg.startswith(b"\xff\xd8"):
        raise RuntimeError(f"media/{run_id}.jpg is not a jpeg")
    raw = _http_get(f"{_PLATE_ORIGIN}/feed.json")
    try:
        feed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise RuntimeError(f"feed.json is not json: {e}") from e
    posts = feed.get("posts") if isinstance(feed, dict) else None
    ids = [p.get("id") for p in posts or [] if isinstance(p, dict)]
    if run_id not in ids:
        raise RuntimeError(f"feed.json has no plate {run_id}")


def _push_plate_before_tweet(run_id: str) -> None:
    export_public_feed()
    _sync_site(["plate", run_id])
    require_plate_on_site(run_id)


def _refresh_feed_after_tweet(run_id: str) -> str | None:
    """One more export so the plate's x_url is on the set. No retry loop."""
    try:
        export_public_feed()
        _sync_site(["feed"])
    except Exception as e:
        log.warning("feed refresh after tweet failed run=%s: %s", run_id, e)
        return f"{type(e).__name__}: {e}"
    return None


def publish_run(run_id: str, with_comments: bool = False) -> dict[str, Any]:
    """Put the plate on the site, then upload art.png + the caption and link."""
    meta = art_store.load_run(run_id)
    if not meta:
        raise FileNotFoundError(f"run not found: {run_id}")
    if meta.get("status") != "complete":
        raise RuntimeError(f"run not complete: {meta.get('status')}")

    img = art_store.image_path(run_id)
    if not img.is_file():
        raise FileNotFoundError(f"image missing: {img}")

    post_text = build_main_post(meta)
    if not post_text:
        raise RuntimeError("run has no X caption")

    if meta.get("x_post_id"):
        return {
            "ok": True,
            "already_posted": True,
            "run_id": run_id,
            "x_post_id": meta.get("x_post_id"),
            "x_url": meta.get("x_url"),
            "handle": settings.X_ACCOUNT_HANDLE,
            "post_text": meta.get("x_caption_posted") or post_text,
            "x_reply_id": meta.get("x_reply_id"),
        }

    _push_plate_before_tweet(run_id)

    media_id = _upload_image(str(img))
    post_id = _create_post({"text": post_text, "media": {"media_ids": [media_id]}})
    x_url = _post_url(post_id)

    meta["x_post_id"] = post_id
    meta["x_url"] = x_url
    meta["x_handle"] = settings.X_ACCOUNT_HANDLE
    meta["x_posted_at"] = datetime.now(timezone.utc).isoformat()
    meta["x_caption_posted"] = post_text
    art_store.save_run(meta)
    reply = _post_link_reply(meta)
    feed_refresh_error = _refresh_feed_after_tweet(run_id)

    # Permanent retire — posted wire must never be re-picked on the next generate
    try:
        from services import events as events_svc

        events_svc.mark_run_stories_used(meta, posted=True)
    except Exception as e:
        log.warning("failed to mark posted story used run=%s: %s", run_id, e)

    result = {
        "ok": True,
        "already_posted": False,
        "run_id": run_id,
        "x_post_id": post_id,
        "x_url": x_url,
        "handle": settings.X_ACCOUNT_HANDLE,
        "caption": post_text,  # API compat
        "post_text": post_text,
        "plate_url": plate_url_for(run_id),
        **reply,
    }
    if feed_refresh_error:
        result["feed_refresh_error"] = feed_refresh_error
    return result


def reply_to_existing(run_id: str) -> dict[str, Any]:
    """Repair: post the link reply under a run's post when it is missing. Never twice."""
    meta = art_store.load_run(run_id)
    if not meta:
        raise FileNotFoundError(f"run not found: {run_id}")
    if not meta.get("x_post_id"):
        raise RuntimeError("run has no X post to reply under")
    return {"ok": True, "run_id": run_id, "x_url": meta.get("x_url"), **_post_link_reply(meta)}


def preview_post(run_id: str) -> dict[str, Any]:
    meta = art_store.load_run(run_id)
    if not meta:
        raise FileNotFoundError(f"run not found: {run_id}")
    posted = build_main_post(meta)
    return {
        "run_id": run_id,
        "handle": settings.X_ACCOUNT_HANDLE,
        "credentials_ready": x_credentials_ready(),
        "has_image": art_store.image_path(run_id).is_file(),
        "already_posted": bool(meta.get("x_post_id")),
        "x_url": meta.get("x_url"),
        "main_post": posted,
        "main_chars": len(posted),
        "link_reply": build_link_reply(run_id),
        "x_reply_id": meta.get("x_reply_id"),
        "stream_slug": meta.get("stream_slug"),
        "events_source": meta.get("events_source"),
        "limits": {
            "chars_per_tweet": _TWEET_MAX,
            "note": (
                "Post: caption on the image, no link, no hashtags. Reply: "
                "Check the plate on my space television, then the plate link."
                if settings.GROKBOT_NEWS_ENABLED
                else "Post: caption on the image, no link, no hashtags. Reply: the plate link only."
            ),
        },
    }
