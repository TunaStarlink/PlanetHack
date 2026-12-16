"""Grok steps: art director brief + Tuna Starlink X post.

Art director may metaphorize the still. News facts in the X body must appear in the wire.
"""

from __future__ import annotations

import html
import re

import httpx

from config import settings
from services.wire_quality import expand_handles
from services.xai_client import client

# The posting account comes from config (X_ACCOUNT_HANDLE), never from code.
_HANDLE = settings.X_ACCOUNT_HANDLE or "the posting account"

# The picture is the chosen skin. This brief is the record of that plate, not a second scene.
ART_DIRECTOR_SYSTEM = f"""You are the art director for Planet Hack ({_HANDLE}).
The user message is the skin. Stay inside it. Do not add a second world.

Write a SHOT of one or two sentences, under 40 words. Name the camera and the subject already in the skin. Wide 16:9. No people, no logos, no readable text. Do not write the word pink. Do not add debris, fractures, extreme FOV, motion shred, or a cyan-magenta-acid-green flood. A clear skin stays photoreal and clear. Neon skins keep only the neon that skin already names.

If the story names Starship, Falcon 9, a Starlink satellite, a Cybertruck, a Cybercab, Optimus, or a Tesla car, that object is in the picture, inside this world. It is not a product shot, and it is not the whole world.

The user message names the last plate of this skin. Stay on this skin. Do not invent a different world.

OUTPUT ONLY:
SHOT: <the picture>
HERO: <one line>
METAPHOR: <one line, how this story's data moves>
"""

# Ledger line: source text only, no LLM invent. The X body is craft_tuna_post.
STREAM_SLUG_MAX = 900
POST_MIN_CHARS = 160
POST_TARGET_MAX = 480
POST_HARD_MAX = 4000

TUNA_POST_SYSTEM = f"""You write the X post for {_HANDLE} (Tuna Starlink).
Bio: I do stuff with AI and Data. Powered by Starlink.

Write the news only. One paragraph, finished sentences. Then stop.
Do not write a URL. No link is added after the post. No second paragraph.

Use the wire's own words: the name, the verb, the number, and the quote.
Do not shorten "freezes at awkward Tesla Argentina launch: 'I don't know
what to say'" into "froze at the launch". Do not add a poem, a plate
description, or a delivery line.

Shape to copy (facts here are only an example):

Falcon 9 B1103-5 just put Starlink Group 17-49 up from Vandenberg.

Rules:
- Every news fact MUST appear in the WIRE. No invented dates, orbits, outcomes,
  counts, or extra news.
- Do not claim the subject of the wire uses Starlink unless the wire says so.
- No plate poem. Do not write "Plate inbound", "Dish open", "Not done",
  or "Delivered. Plate on the glass."
- No hashtags. No URLs. No @handles.
- No grok slop ("this architecture is a metaphor for…").
- Output ONLY the post body.
"""


async def craft_art_brief(events: str, style: dict) -> str:
    from services import styles as styles_svc

    sid = str(style.get("id") or "")
    world = str(style.get("prompt_seed") or "").strip() or styles_svc.core_prompt_seed(sid)
    if settings.DRY_RUN:
        return (
            f"SHOT: {world} This run's data is the story, moving.\n"
            f"HERO: {style.get('label')}\n"
            f"METAPHOR: the wire as data falling from Starlink\n"
        )

    last = styles_svc.last_plate_line(sid) or "none yet"
    obj = styles_svc.named_object_line(style, events or "")
    obj_line = f"\nThe story names this object. Put it inside the world: {obj}\n" if obj else ""
    user = f"""World: {style.get('label')}
{world}

Last plate of this world:
{last}
{obj_line}
Story (this is the only one to use):
{events}

Write a different picture in this world. The story is data moving from Starlink toward Earth.
"""

    model = (settings.XAI_ART_MODEL or settings.XAI_CHAT_MODEL).strip()
    if settings.EDGE_TEXT == "lemonade":
        return await _lemonade_chat(ART_DIRECTOR_SYSTEM, user, max_tokens=420)
    return await _xai_chat(
        ART_DIRECTOR_SYSTEM,
        user,
        max_tokens=420,
        temperature=0.7,
        model=model,
    )


def _clean_headline_piece(s: str) -> str:
    """Normalize one headline for the source-only ledger line."""
    s = html.unescape(s or "")
    s = s.replace("\xa0", " ")
    s = expand_handles(s.strip())
    s = re.sub(r"#\w+", "", s)
    s = re.sub(
        r"^(the poster|someone|this user|the author)\s+(reported|said|shared|posted)\s+",
        "",
        s,
        flags=re.I,
    ).strip()
    s = re.sub(
        r"^[\U0001F300-\U0001FAFF\U00002700-\U000027BF\s🚨🔴⚠️]+",
        "",
        s,
    ).strip()
    s = re.sub(
        r"^(JUST IN|BREAKING(?: NEWS)?|UPDATE|NEW)\s*[:\-–—]?\s*",
        "",
        s,
        flags=re.I,
    ).strip()
    s = re.sub(r"https?://\S+", "", s)
    # Unknown leftover @handles: keep the word, drop only the @ (no grammar holes).
    s = re.sub(r"@(\w+)", r"\1", s)
    s = re.sub(r"\s+", " ", s).strip(" ·|-–—")
    if s and s[0].islower():
        s = s[0].upper() + s[1:]
    return s


def _fit_text(s: str, limit: int) -> str:
    """Word-boundary fit; only ellipsis when we actually cut."""
    s = (s or "").strip()
    if limit <= 0:
        return ""
    if len(s) <= limit:
        return s
    cut = s[: max(limit - 1, 1)].rsplit(" ", 1)[0].rstrip(",;:·-–—")
    if not cut:
        cut = s[: max(limit - 1, 1)]
    return cut + "…"


def pack_stream_slug(headlines: list[str], max_chars: int = STREAM_SLUG_MAX) -> str:
    """Single primary story — only text present in the wire, clipped to max_chars."""
    junk_re = re.compile(
        r"\b(day\s*\d+|leetcode|follow me|link in bio|becoming better|"
        r"jimothy|frog-like|tokenized|perp game|watch until the end|"
        r"launch your own|in 60 seconds)\b",
        re.I,
    )
    primary = ""
    for h in headlines:
        piece = _clean_headline_piece(h)
        if len(piece) < 12 or junk_re.search(piece):
            continue
        primary = piece
        break

    if not primary:
        return "A live story from the wire."

    body = _fit_text(primary, max_chars)
    # Terminal period only when the source already ends mid-sentence punctuation-less
    # and we didn't ellipsis-cut — never invent trailing content.
    if body and body[-1] not in ".!?…" and not body.endswith("…"):
        if len(body) + 1 <= max_chars:
            body = body + "."
    return body


def _primary_wire(events: str) -> str:
    source = ""
    for line in (events or "").splitlines():
        line = line.strip().lstrip("-• ").strip()
        if not line:
            continue
        line = html.unescape(line).replace("\xa0", " ")
        line = re.sub(r"https?://\S+", "", line).strip()
        line = expand_handles(line)
        line = re.sub(r"@(\w+)", r"\1", line).strip()
        line = re.sub(r"\s+", " ", line)
        if line:
            source = line
            break
    return source


async def craft_stream_slug(
    events: str, max_chars: int = STREAM_SLUG_MAX
) -> str:
    """Ledger / never-reuse line from the wire only — never LLM-expand.

    Expanding short headlines invented launch dates, "still in orbit," and other
    bullshit. Facts stay source-only. The public X body is craft_tuna_post.
    """
    source = _primary_wire(events)
    if not source and settings.DRY_RUN:
        source = "Dry-run: SpaceX Starship stacks for next flight test."
    return pack_stream_slug([source] if source else [], max_chars=max_chars)


def _clean_post_body(text: str, limit: int = POST_HARD_MAX) -> str:
    body = (text or "").strip()
    body = re.sub(r"^```(?:\w+)?\s*|\s*```$", "", body).strip()
    body = re.sub(r"#\w+", "", body)
    body = re.sub(r"https?://\S+", "", body)
    body = re.sub(r"@(\w+)", r"\1", body)
    body = re.sub(r"[ \t]+\n", "\n", body)
    body = re.sub(r"\n{3,}", "\n\n", body)
    body = re.sub(r"[^\S\n]+", " ", body).strip()
    if len(body) <= limit:
        return body
    cut = body[: max(limit - 1, 1)].rsplit(" ", 1)[0].rstrip(",;:·-–—")
    if not cut:
        cut = body[: max(limit - 1, 1)]
    return cut + "…"


_DRY_TUNA_POST = "SpaceX Starship stacks for the next flight test."


async def craft_tuna_post(
    events: str,
    style: dict | None = None,
    art_brief: str = "",
) -> str:
    """X body: the news caption only. No plate poem."""
    wire = _primary_wire(events)
    if not wire and settings.DRY_RUN:
        wire = "Dry-run: SpaceX Starship stacks for next flight test."

    if settings.DRY_RUN:
        return _DRY_TUNA_POST

    del art_brief, style
    user = f"""WIRE (facts you may use — nothing else is a fact):
{wire}

Write the news caption now. No plate poem."""

    model = (settings.XAI_CHAT_MODEL or "").strip()
    if settings.EDGE_TEXT == "lemonade":
        raw = await _lemonade_chat(TUNA_POST_SYSTEM, user, max_tokens=400)
    else:
        raw = await _xai_chat(
            TUNA_POST_SYSTEM,
            user,
            max_tokens=400,
            temperature=0.55,
            model=model,
        )
    body = _clean_post_body(raw, POST_HARD_MAX)
    return finish_robot_post(body, wire)


_OUTLET_TAIL = re.compile(
    r"\s+[-–|]\s+(?:[A-Z][\w.&'+-]*|\w+\.[A-Za-z]{2,})"
    r"(?:\s+(?:[A-Z][\w.&'+-]*|\w+\.[A-Za-z]{2,})){0,3}\s*$"
)
def article_from_wire(wire: str) -> str:
    """The share line, in the wire's words. Drop the outlet and a repeated title."""
    text = html.unescape(wire or "").replace("\xa0", " ")
    text = re.sub(r"\s+", " ", text).strip()
    if " — " in text:
        left, right = text.split(" — ", 1)
        left_key = re.sub(r"\W+", "", left.lower())[:40]
        right_key = re.sub(r"\W+", "", right.lower())[:40]
        if left_key and right_key.startswith(left_key[:24]):
            text = left.strip()
    text = _OUTLET_TAIL.sub("", text).strip(" -–—|")
    text = re.sub(r"\s+", " ", text).strip()
    if text and text[-1] not in ".!?…":
        text += "."
    return text


def _clip_to_sentence(text: str, limit: int) -> str:
    """Longest prefix of whole sentences that fits. A hard cut is not a caption."""
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    window = text[: limit + 1]
    last = max(window.rfind(". "), window.rfind("! "), window.rfind("? "))
    if last >= 0:
        return window[: last + 1].strip()
    if text[limit - 1 : limit] in ".!?":
        return text[:limit].strip()
    return text[:limit].strip()


def finish_robot_post(body: str, wire: str, style_label: str = "") -> str:
    """The wire's news caption, and nothing after it.

    The model rewrite is not the share line. A plate poem is never added,
    including when the headline is short. News length is the routine's job.
    """
    del body, style_label
    head = article_from_wire(wire)
    if not head:
        head = pack_stream_slug([wire], max_chars=220) or "A live story from the wire."
    text = " ".join(head.split())
    if len(text) > POST_TARGET_MAX:
        text = _clip_to_sentence(text, POST_TARGET_MAX)
    return text


async def _xai_chat(
    system: str,
    user: str,
    max_tokens: int,
    temperature: float,
    model: str | None = None,
) -> str:
    c = client()
    resp = c.chat.completions.create(
        model=(model or settings.XAI_CHAT_MODEL).strip(),
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        max_tokens=max_tokens,
        temperature=temperature,
    )
    return (resp.choices[0].message.content or "").strip()


async def _lemonade_chat(system: str, user: str, max_tokens: int) -> str:
    url = f"{settings.LEMONADE_URL.rstrip('/')}/api/v1/chat/completions"
    payload = {
        "model": settings.LEMONADE_MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user + "\n\n/no_think"},
        ],
        "max_tokens": max_tokens,
    }
    async with httpx.AsyncClient(timeout=60.0) as http:
        r = await http.post(url, json=payload)
        r.raise_for_status()
        body = r.json()
    msg = body["choices"][0]["message"]
    content = (msg.get("content") or "").strip()
    if not content:
        content = (msg.get("reasoning_content") or "").strip()[-400:]
    return content
