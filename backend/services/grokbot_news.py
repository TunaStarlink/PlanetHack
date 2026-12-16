"""Grok Bot news caption.

When GROKBOT_NEWS_ENABLED is on, a generation run posts its story shortlist to the
routine webhook, then reads captions/<run_id>.json on branch grokbot-news.
The first read waits GROKBOT_NEWS_INITIAL_DELAY_SECONDS (default 150), then one
read every GROKBOT_NEWS_POLL_SECONDS (default 60), at most GROKBOT_NEWS_MAX_CHECKS
times (default 10), and never past GROKBOT_NEWS_TIMEOUT_SECONDS (default 750).
The routine picks the story and writes the caption before the art director runs.

The webhook header is the one the routine panel copies: Authorization: Bearer <key>
(https://docs.grok.com/grok-bot/routine-triggers). GROKBOT_NEWS_WEBHOOK_HEADER
overrides the header name. The sender key is never logged and never put in the body.

DRY_RUN does not call the webhook. A rejected file skips the run. Timeout, a failed
webhook, or an invalid file falls back to the cleaned wire headline.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from config import settings

log = logging.getLogger("tuna-starlink.grokbot-news")

REPO = "TunaStarlink/PlanetHack"
BRANCH = "grokbot-news"
_RUN_ID = re.compile(r"^[A-Za-z0-9_-]+$")
_PUBLIC_FIELDS = ("title", "text", "source", "url", "published", "lane")


def auto_publish_active() -> bool:
    """AUTO_PUBLISH posts only while the Grok Bot approval hold is off.

    Flag off, this is settings.AUTO_PUBLISH. Flag on, generate never posts by itself.
    The scheduler has its own hold; it does not consult AUTO_PUBLISH.
    """
    return bool(settings.AUTO_PUBLISH) and not settings.GROKBOT_NEWS_ENABLED


class WebhookError(RuntimeError):
    """The webhook was not called. The detail is safe to store in meta."""


@dataclass
class NewsOutcome:
    status: str
    caption: str = ""
    art_direction: str = ""
    chosen_story: str = ""
    reject_reason: str = ""
    detail: str = ""
    sources: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class PollResult:
    kind: str
    data: dict[str, Any] | None = None


def webhook_headers(key: str, header_name: str | None = None) -> dict[str, str]:
    """Sender key in the header the routine panel shows.

    Authorization is sent as Bearer <key>. Any other header name gets the key as-is,
    so a routine that asks for a different name can be pointed at it without a code change.
    """
    name = (header_name or "Authorization").strip() or "Authorization"
    token = (key or "").strip()
    if name.lower() == "authorization":
        value = token if token.lower().startswith("bearer ") else f"Bearer {token}"
    else:
        value = token
    return {
        "Accept": "application/json",
        "Content-Type": "application/json",
        name: value,
    }


def public_candidate(item: dict[str, Any]) -> dict[str, str]:
    """The six fields the routine prompt names. Nothing else, so secrets cannot ride along."""
    return {key: str(item.get(key) or "") for key in _PUBLIC_FIELDS}


def candidates_for_payload(meta: dict[str, Any]) -> list[dict[str, str]]:
    tap = meta.get("events_tap") or {}
    rows = tap.get("grokbot_shortlist") or []
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in rows:
        if not isinstance(item, dict):
            continue
        row = public_candidate(item)
        key = re.sub(r"\W+", "", (row["title"] or row["text"])[:80].lower())
        if not key or key in seen:
            continue
        if not (row["title"] or row["text"]):
            continue
        seen.add(key)
        out.append(row)
    if out:
        return out
    from services.xai_chat import _primary_wire

    text = _primary_wire(str(meta.get("events") or ""))
    if not text:
        return []
    primary = tap.get("headlines") or []
    head = primary[0] if primary and isinstance(primary[0], dict) else {}
    lanes = tap.get("lanes")
    if isinstance(lanes, list) and lanes:
        lane = str(lanes[0] or "")
    else:
        lane = str(tap.get("lane") or "")
    return [
        public_candidate(
            {
                "title": tap.get("primary_title") or text,
                "text": text,
                "source": tap.get("primary_source") or head.get("source") or "",
                "url": head.get("url") or "",
                "published": "",
                "lane": lane,
            }
        )
    ]


def build_payload(meta: dict[str, Any], style: dict[str, Any]) -> dict[str, Any]:
    return {
        "run_id": str(meta.get("run_id") or ""),
        "created_at": str(meta.get("created_at") or ""),
        "style_id": str(style.get("id") or meta.get("style_id") or ""),
        "style_label": str(style.get("label") or meta.get("style_label") or ""),
        "candidates": candidates_for_payload(meta),
    }


def github_token() -> str:
    """Optional token for caption reads. Empty means those reads stay unauthenticated."""
    token = (settings.GITHUB_TOKEN or "").strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    return token


def caption_fetch_spec(run_id: str) -> tuple[str, dict[str, str], dict[str, str]]:
    """GitHub contents API for one caption file. No cache validators, so a miss is not stored as a hit.

    Authorization is set only when GITHUB_TOKEN is set. The webhook key is a different secret.
    """
    url = f"https://api.github.com/repos/{REPO}/contents/captions/{run_id}.json"
    params = {"ref": BRANCH}
    headers = {
        "Accept": "application/vnd.github.raw",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
        "User-Agent": "PlanetHack/grokbot-news",
    }
    token = github_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return url, params, headers


def parse_caption_file(run_id: str, body: str) -> dict[str, Any] | None:
    """A ready or rejected caption object, or None when the file is not usable."""
    text = (body or "").lstrip("\ufeff").strip()
    if not text:
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    if (
        data.get("encoding") == "base64"
        and isinstance(data.get("content"), str)
        and "status" not in data
    ):
        try:
            raw = base64.b64decode(data["content"]).decode("utf-8")
            data = json.loads(raw.lstrip("\ufeff").strip())
        except (ValueError, json.JSONDecodeError, UnicodeDecodeError):
            return None
        if not isinstance(data, dict):
            return None
    status = str(data.get("status") or "").strip().lower()
    if status not in ("ready", "rejected"):
        return None
    file_run = str(data.get("run_id") or "").strip()
    if file_run and file_run != run_id:
        return None
    caption = str(data.get("caption") or "").strip()
    if status == "ready" and not caption:
        return None
    sources = data.get("sources") if isinstance(data.get("sources"), list) else []
    clean_sources = [item for item in sources if isinstance(item, dict)]
    return {
        "status": status,
        "caption": caption,
        "art_direction": str(data.get("art_direction") or "").strip(),
        "chosen_story": str(data.get("chosen_story") or "").strip(),
        "reject_reason": str(data.get("reject_reason") or "").strip(),
        "sources": clean_sources,
    }


def _norm_story(text: str) -> str:
    folded = (text or "").lower()
    folded = re.sub(r"https?://\S+", " ", folded)
    folded = re.sub(r"[^a-z0-9]+", " ", folded)
    return re.sub(r"\s+", " ", folded).strip()


def same_story(left: str, right: str) -> bool:
    a = _norm_story(left)
    b = _norm_story(right)
    if not a or not b:
        return not a and not b
    if a == b or a in b or b in a:
        return True
    aw = a.split()
    bw = b.split()
    n = min(len(aw), len(bw), 8)
    return n >= 4 and aw[:n] == bw[:n]


def match_shortlist(chosen: str, rows: list[Any]) -> dict[str, Any] | None:
    for item in rows:
        if not isinstance(item, dict):
            continue
        for field_name in ("text", "title"):
            if same_story(chosen, str(item.get(field_name) or "")):
                return item
    return None


def apply_chosen_story(meta: dict[str, Any], chosen: str, events: str) -> str:
    """Use the routine's story when it is not the one the app ranked first."""
    chosen = re.sub(r"\s+", " ", (chosen or "").strip())
    if not chosen:
        return events
    meta["chosen_story"] = chosen
    from services.xai_chat import _primary_wire

    current = _primary_wire(events)
    if same_story(chosen, current):
        return events
    meta["story_override"] = True
    meta["app_story"] = current
    tap = meta.get("events_tap")
    if not isinstance(tap, dict):
        tap = {}
        meta["events_tap"] = tap
    matched = match_shortlist(chosen, list(tap.get("grokbot_shortlist") or []))
    if matched:
        tap["item_ids"] = [matched["id"]] if matched.get("id") else []
        tap["primary_title"] = matched.get("title") or chosen[:160]
        tap["primary_source"] = matched.get("source")
        tap["headlines"] = [
            {
                "title": matched.get("title"),
                "source": matched.get("source"),
                "url": matched.get("url"),
            }
        ]
    else:
        tap["item_ids"] = []
        tap["primary_title"] = chosen[:160]
        tap["primary_source"] = "grokbot"
        tap["headlines"] = [{"title": chosen[:160], "source": "grokbot", "url": ""}]
    from services.events import format_bullets

    updated = format_bullets([chosen])
    meta["events"] = updated
    return updated


def retire_rejected_candidates(meta: dict[str, Any]) -> int:
    """Mark every story sent in this run's shortlist used, so the next run does not send it."""
    from services.events import mark_stories_used

    tap = meta.get("events_tap") or {}
    rows: list[dict[str, Any]] = []
    for item in tap.get("grokbot_shortlist") or []:
        if isinstance(item, dict) and (item.get("id") or item.get("title") or item.get("text")):
            rows.append(item)
    if not rows:
        title = str(tap.get("primary_title") or "").strip()
        ids = [str(i) for i in (tap.get("item_ids") or []) if i]
        if title or ids:
            rows.append(
                {
                    "id": ids[0] if ids else "",
                    "title": title,
                    "source": tap.get("primary_source") or "",
                }
            )
    if not rows:
        return 0
    mark_stories_used(rows, run_id=str(meta.get("run_id") or "") or None, posted=False)
    return len(rows)


def fit_plate_to_story(meta: dict[str, Any], style: dict[str, Any], events: str) -> dict[str, Any]:
    """Pick the plate again when the chosen story belongs to a different core.

    The same object is returned when the story still fits this plate. The caller
    stamps the new style and keeps style_original, which this records.
    """
    from services.styles import core_for_story, primary_line, style_for_story

    chosen = str(meta.get("chosen_story") or "").strip()
    text = primary_line(events) or chosen
    if not text:
        return style
    wanted = core_for_story(text)
    current = str(style.get("story_core") or style.get("id") or "")
    if not wanted or wanted == current:
        return style
    meta["style_original"] = {
        "style_id": style.get("id"),
        "style_label": style.get("label"),
        "story_core": current,
        "news_lane": style.get("lane") or "",
    }
    meta["style_repick"] = True
    return style_for_story(events or chosen)


def wire_headline_caption(events: str) -> str:
    from services.xai_chat import _primary_wire, article_from_wire

    text = article_from_wire(_primary_wire(events))
    return text or "A live story from the wire."


async def post_webhook(payload: dict[str, Any]) -> int:
    url = (settings.GROKBOT_NEWS_WEBHOOK_URL or "").strip()
    key = (settings.GROKBOT_NEWS_WEBHOOK_KEY or "").strip()
    if not url or not key:
        raise WebhookError("webhook_not_configured")
    headers = webhook_headers(key, settings.GROKBOT_NEWS_WEBHOOK_HEADER)
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(url, json=payload, headers=headers)
    return resp.status_code


async def fetch_caption(run_id: str) -> tuple[int, str]:
    if not _RUN_ID.fullmatch(run_id):
        return 0, ""
    url, params, headers = caption_fetch_spec(run_id)
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.get(url, params=params, headers=headers)
    return resp.status_code, resp.text


async def poll_caption(
    run_id: str,
    *,
    sleep: Any = None,
    monotonic: Any = None,
) -> PollResult:
    """A few caption reads, not a tight loop.

    Wait the initial delay, then read once per interval, stopping at max checks
    or at the timeout, whichever comes first. sleep and monotonic are injected
    by tests; production uses asyncio.sleep and time.monotonic.
    """
    if not _RUN_ID.fullmatch(run_id or ""):
        return PollResult(kind="invalid")
    pause = sleep or asyncio.sleep
    now = monotonic or time.monotonic
    initial = max(0, int(settings.GROKBOT_NEWS_INITIAL_DELAY_SECONDS or 0))
    interval = max(0, int(settings.GROKBOT_NEWS_POLL_SECONDS or 0))
    timeout = max(0, int(settings.GROKBOT_NEWS_TIMEOUT_SECONDS or 0))
    max_checks = max(1, int(settings.GROKBOT_NEWS_MAX_CHECKS or 1))
    deadline = now() + timeout
    log.info(
        "grokbot news poll run=%s wait=%ss every=%ss checks=%s timeout=%ss",
        run_id,
        initial,
        interval,
        max_checks,
        timeout,
    )

    async def _wait(seconds: float) -> bool:
        remaining = deadline - now()
        if remaining <= 0:
            return False
        step = min(seconds, remaining) if seconds > 0 else 0
        if step > 0:
            await pause(step)
        return now() < deadline

    if initial > 0 and not await _wait(initial):
        return PollResult(kind="timeout")

    checks = 0
    while checks < max_checks:
        if now() >= deadline:
            return PollResult(kind="timeout")
        checks += 1
        try:
            status, body = await fetch_caption(run_id)
        except Exception as exc:
            log.warning(
                "grokbot news poll failed run=%s check=%s err=%s",
                run_id,
                checks,
                type(exc).__name__,
            )
            status, body = 0, ""
        if status == 200:
            parsed = parse_caption_file(run_id, body)
            if parsed is None:
                return PollResult(kind="invalid")
            return PollResult(kind="ok", data=parsed)
        if checks >= max_checks:
            return PollResult(kind="timeout")
        if not await _wait(interval):
            return PollResult(kind="timeout")
    return PollResult(kind="timeout")


async def resolve(meta: dict[str, Any], style: dict[str, Any]) -> NewsOutcome:
    """Ask the routine for a caption. Does not post to X and does not call the webhook on DRY_RUN."""
    if not settings.GROKBOT_NEWS_ENABLED:
        return NewsOutcome(status="off")
    if settings.DRY_RUN:
        return NewsOutcome(status="skipped", detail="dry_run")

    payload = build_payload(meta, style)
    run_id = str(meta.get("run_id") or "")
    log.info(
        "grokbot news webhook run=%s candidates=%s",
        run_id,
        len(payload["candidates"]),
    )
    try:
        code = await post_webhook(payload)
    except WebhookError as exc:
        log.warning("grokbot news webhook skipped run=%s detail=%s", run_id, exc)
        return NewsOutcome(status="fallback", detail=str(exc))
    except Exception as exc:
        log.warning(
            "grokbot news webhook failed run=%s err=%s", run_id, type(exc).__name__
        )
        return NewsOutcome(status="fallback", detail=f"webhook_error:{type(exc).__name__}")
    if code != 200:
        log.warning("grokbot news webhook status run=%s http=%s", run_id, code)
        return NewsOutcome(status="fallback", detail=f"webhook_http_{code}")

    polled = await poll_caption(run_id)
    if polled.kind == "timeout":
        return NewsOutcome(status="timeout", detail="poll_timeout")
    if polled.kind != "ok" or not polled.data:
        return NewsOutcome(status="fallback", detail="invalid_caption_file")
    data = polled.data
    if data["status"] == "rejected":
        # One decision for this run. The caller skips the image and does not ask again.
        return NewsOutcome(
            status="rejected",
            reject_reason=data.get("reject_reason") or "rejected",
            chosen_story=data.get("chosen_story") or "",
            detail="rejected",
        )
    return NewsOutcome(
        status="ready",
        caption=data["caption"],
        art_direction=data.get("art_direction") or "",
        chosen_story=data.get("chosen_story") or "",
        sources=list(data.get("sources") or []),
        detail="ready",
    )
