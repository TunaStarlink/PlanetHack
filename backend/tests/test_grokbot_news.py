"""Grok Bot news caption: flag off stays the old path; ready, rejected, and fallback do not."""

from __future__ import annotations

import asyncio
import base64
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from config import Settings, settings  # noqa: E402
from services import events, grokbot_news, pipeline, scheduler, x_publish, xai_chat  # noqa: E402
from services.grokbot_news import (  # noqa: E402
    BRANCH,
    REPO,
    apply_chosen_story,
    caption_fetch_spec,
    parse_caption_file,
    public_candidate,
    webhook_headers,
)
from services.x_publish import build_link_reply, build_main_post, plate_url_for  # noqa: E402
from services.xai_chat import (  # noqa: E402
    POST_TARGET_MAX,
    _DRY_TUNA_POST,
    _primary_wire,
    article_from_wire,
)

APP_STORY = "SpaceX Starship launched from Starbase and the booster flew back."
EVENTS = f"- {APP_STORY}"
LONG_EVENTS = "- " + ("SpaceX Starship launched from Starbase before the window closed. " * 20)
CHOSEN = "NVIDIA Blackwell GPU is now available for the cloud clusters this week."
ART_DIRECTION = (
    "The catch data came in through Starlink, shredded into wireless data, and the plate "
    "is that data assembled: a slice of the stream at the moment the arms closed. "
    "Hero is Super Heavy. Neon-night, void black, cyan and magenta on steel."
)
READY_CAPTION = (
    "SpaceX caught the Super Heavy booster on the tower. The arms closed on the steel "
    "and the vehicle stayed upright, the first catch of this flight campaign. Four engines "
    "had lit, then cut, and the arms took the weight while the bay stayed clear of boats. "
    "The tower cameras showed the grid fins locked and the tank frost still on the skin.\n\n"
    "This plate is Data Space: the booster stands in a neon bay, brushed steel catching "
    "cyan along the seams, magenta on the catch arms, acid-green only in the small status "
    "lights. The bay is dark. The ship is the bright thing in it.\n\n"
    "The studio link stayed up for the whole catch, the same dish that carried the call."
)
SECRET = "super-secret-webhook-key"
ART_SHOT = (
    "SHOT: wide 16:9 void black bay, brushed steel booster, cyan seams, "
    "magenta on the catch arms, no people and no readable text.\n"
    "HERO: Super Heavy\n"
    "METAPHOR: the catch as light\n"
)
PREFIX = "Check the plate on my space television: "


def _shortlist() -> list[dict]:
    return [
        {
            "id": "story-1",
            "title": APP_STORY,
            "text": APP_STORY,
            "source": "gnews-spacex",
            "url": "https://example.com/a",
            "published": "2026-12-15T20:10:00+00:00",
            "lane": "space",
            "token": "must-not-leak",
        },
        {
            "id": "story-2",
            "title": "NVIDIA Blackwell GPU is now available",
            "text": CHOSEN,
            "source": "gnews-nvidia-ai",
            "url": "https://example.com/b",
            "published": "2026-12-15T18:00:00+00:00",
            "lane": "gpu",
        },
    ]


def _tap() -> dict:
    return {
        "item_ids": ["story-1"],
        "primary_title": APP_STORY,
        "primary_source": "gnews-spacex",
        "lane": "space",
        "headlines": [
            {"title": APP_STORY, "source": "gnews-spacex", "url": "https://example.com/a"}
        ],
        "grokbot_shortlist": _shortlist(),
    }


def _ready_body(run_id: str) -> tuple[int, str]:
    return 200, json.dumps(
        {
            "run_id": run_id,
            "status": "ready",
            "caption": READY_CAPTION,
            "art_direction": ART_DIRECTION,
            "sources": [
                {"title": APP_STORY, "url": "https://example.com/b", "source": "gnews-nvidia-ai"}
            ],
            "chosen_story": CHOSEN,
            "reject_reason": "",
            "written_at": "2026-12-16T01:00:00+00:00",
        }
    )


class Contract(unittest.TestCase):
    def test_defaults_are_off(self) -> None:
        fields = Settings.model_fields
        self.assertIs(fields["GROKBOT_NEWS_ENABLED"].default, False)
        self.assertEqual(fields["GROKBOT_NEWS_WEBHOOK_HEADER"].default, "Authorization")
        self.assertEqual(fields["GROKBOT_NEWS_INITIAL_DELAY_SECONDS"].default, 150)
        self.assertEqual(fields["GROKBOT_NEWS_POLL_SECONDS"].default, 60)
        self.assertEqual(fields["GROKBOT_NEWS_MAX_CHECKS"].default, 10)
        self.assertEqual(fields["GROKBOT_NEWS_TIMEOUT_SECONDS"].default, 750)
        self.assertEqual(fields["GITHUB_TOKEN"].default, "")
        self.assertEqual(fields["GROKBOT_NEWS_WEBHOOK_URL"].default, "")
        self.assertEqual(fields["GROKBOT_NEWS_WEBHOOK_KEY"].default, "")

    def test_webhook_header_is_authorization_bearer(self) -> None:
        headers = webhook_headers(SECRET, "Authorization")
        self.assertEqual(headers["Authorization"], f"Bearer {SECRET}")
        self.assertNotIn("X-Automation-Key", headers)
        doubled = webhook_headers(f"Bearer {SECRET}", "Authorization")
        self.assertEqual(doubled["Authorization"], f"Bearer {SECRET}")
        custom = webhook_headers(SECRET, "X-Routine-Key")
        self.assertEqual(custom["X-Routine-Key"], SECRET)
        self.assertNotIn("Authorization", custom)

    def test_public_candidate_drops_id_and_secrets(self) -> None:
        row = public_candidate(_shortlist()[0])
        self.assertEqual(set(row), {"title", "text", "source", "url", "published", "lane"})
        self.assertNotIn("must-not-leak", json.dumps(row))

    def test_caption_fetch_is_uncached_github_api_on_grokbot_news(self) -> None:
        url, params, headers = caption_fetch_spec("20261216_010101")
        self.assertEqual(params["ref"], BRANCH)
        self.assertEqual(BRANCH, "grokbot-news")
        self.assertIn(f"repos/{REPO}/contents/captions/20261216_010101.json", url)
        self.assertEqual(headers["Cache-Control"], "no-cache")
        self.assertEqual(headers["Pragma"], "no-cache")
        self.assertNotIn("If-None-Match", headers)
        self.assertEqual(headers["Accept"], "application/vnd.github.raw")

    def test_parse_ready_rejected_and_invalid(self) -> None:
        ready = parse_caption_file("run-1", _ready_body("run-1")[1])
        assert ready is not None
        self.assertEqual(ready["status"], "ready")
        self.assertEqual(ready["caption"], READY_CAPTION)
        rejected = parse_caption_file(
            "run-1",
            json.dumps({"run_id": "run-1", "status": "rejected", "reject_reason": "ads"}),
        )
        assert rejected is not None
        self.assertEqual(rejected["reject_reason"], "ads")
        self.assertIsNone(parse_caption_file("run-1", "{"))
        self.assertIsNone(parse_caption_file("run-1", json.dumps({"status": "later"})))
        self.assertIsNone(
            parse_caption_file("run-1", json.dumps({"run_id": "other", "status": "ready", "caption": "x"}))
        )
        self.assertIsNone(
            parse_caption_file("run-1", json.dumps({"run_id": "run-1", "status": "ready", "caption": "  "}))
        )
        raw = json.dumps({"run_id": "run-1", "status": "ready", "caption": "Kept."}).encode()
        wrapped = json.dumps(
            {"encoding": "base64", "content": base64.b64encode(raw).decode()}
        )
        parsed = parse_caption_file("run-1", wrapped)
        assert parsed is not None
        self.assertEqual(parsed["caption"], "Kept.")

    def test_art_director_prompt_is_unchanged_without_notes(self) -> None:
        user = "Story\n\nWrite a different picture in this world. The story is data moving from Starlink toward Earth.\n"
        self.assertEqual(xai_chat._with_grokbot_notes(user, "", ""), user)
        noted = xai_chat._with_grokbot_notes(user, ART_DIRECTION, READY_CAPTION)
        self.assertIn("CAPTION (shape the picture from this whole post):", noted)
        self.assertIn(READY_CAPTION, noted)
        self.assertIn("ART DIRECTION (notes for this picture):", noted)
        self.assertIn(ART_DIRECTION, noted)
        self.assertTrue(
            noted.strip().endswith(
                "Write a different picture in this world. The story is data moving from Starlink toward Earth."
            )
        )

    def test_reply_is_the_link_when_off_and_the_studio_line_when_on(self) -> None:
        url = plate_url_for("20261112_125109")
        with mock.patch.object(settings, "GROKBOT_NEWS_ENABLED", False):
            self.assertEqual(build_link_reply("20261112_125109"), url)
        with mock.patch.object(settings, "GROKBOT_NEWS_ENABLED", True):
            self.assertEqual(build_link_reply("20261112_125109"), f"{PREFIX}{url}")
        self.assertGreater(len(READY_CAPTION), POST_TARGET_MAX)
        self.assertNotIn("shredded", READY_CAPTION)
        self.assertNotIn("slice of the stream", READY_CAPTION)

    def test_publish_strips_urls_and_hashtags_without_the_480_cap(self) -> None:
        caption = READY_CAPTION + "\n\nhttps://example.com/secret #notag"
        text = build_main_post({"run_id": "20261216_010101", "caption": caption})
        self.assertNotIn("http", text)
        self.assertNotIn("#notag", text)
        self.assertGreater(len(text), POST_TARGET_MAX)
        self.assertIn("The studio link stayed up", text)


class Http(unittest.TestCase):
    def _client(self, handler):
        transport = httpx.MockTransport(handler)
        real = httpx.AsyncClient

        def factory(*args, **kwargs):
            kwargs["transport"] = transport
            return real(*args, **kwargs)

        return mock.patch.object(httpx, "AsyncClient", factory)

    def test_post_sends_bearer_and_keeps_the_key_out_of_the_body(self) -> None:
        seen: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["auth"] = request.headers.get("authorization")
            seen["body"] = json.loads(request.content.decode())
            return httpx.Response(200, json={"ok": True})

        payload = {
            "run_id": "20261216_010101",
            "created_at": "2026-12-16T01:01:01+00:00",
            "style_id": "data-space",
            "style_label": "Data Space",
            "candidates": [public_candidate(_shortlist()[0]), public_candidate(_shortlist()[1])],
        }
        with (
            mock.patch.object(settings, "GROKBOT_NEWS_WEBHOOK_URL", "https://hooks.example.test/hook"),
            mock.patch.object(settings, "GROKBOT_NEWS_WEBHOOK_KEY", SECRET),
            mock.patch.object(settings, "GROKBOT_NEWS_WEBHOOK_HEADER", "Authorization"),
            self._client(handler),
        ):
            code = asyncio.run(grokbot_news.post_webhook(payload))
        self.assertEqual(code, 200)
        self.assertEqual(seen["auth"], f"Bearer {SECRET}")
        body = json.dumps(seen["body"])
        self.assertNotIn(SECRET, body)
        self.assertNotIn("must-not-leak", body)
        self.assertEqual(len(seen["body"]["candidates"]), 2)
        self.assertNotIn("id", seen["body"]["candidates"][0])

    def test_fetch_sends_no_cache_and_does_not_use_a_stored_body(self) -> None:
        seen: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["url"] = str(request.url)
            seen["cache"] = request.headers.get("cache-control")
            seen["accept"] = request.headers.get("accept")
            self.assertIsNone(request.headers.get("if-none-match"))
            return httpx.Response(200, text=_ready_body("20261216_010101")[1])

        with self._client(handler):
            status, body = asyncio.run(grokbot_news.fetch_caption("20261216_010101"))
        self.assertEqual(status, 200)
        self.assertIn("ref=grokbot-news", seen["url"])
        self.assertIn(f"/repos/{REPO}/contents/captions/20261216_010101.json", seen["url"])
        self.assertEqual(seen["cache"], "no-cache")
        self.assertEqual(seen["accept"], "application/vnd.github.raw")
        parsed = parse_caption_file("20261216_010101", body)
        assert parsed is not None
        self.assertEqual(parsed["caption"], READY_CAPTION)
        status, body = asyncio.run(grokbot_news.fetch_caption("../etc/passwd"))
        self.assertEqual((status, body), (0, ""))


class WireShortlist(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        now = datetime.now(timezone.utc).isoformat()

        def story(i: int, title: str) -> dict:
            return {
                "id": f"id-{i}",
                "title": title,
                "line": title,
                "summary": title,
                "source": "gnews-spacex",
                "lane": "space",
                "link": f"https://news.example/{i}",
                "published_at": now,
                "published": now,
                "score": 50,
            }

        self.items = [
            story(1, "SpaceX Starship launched from Starbase before dawn today."),
            story(2, "Falcon 9 deployed a Starlink group from the California coast."),
        ]
        self.stream = {"items": self.items, "taps": 0, "schema": "cool-tech-v2"}

    def _patches(self, enabled: bool):
        async def ingest(force: bool = False):
            return {"cached": False, "new": 2}

        return (
            mock.patch.object(settings, "ART_STORAGE_PATH", self.tmp.name),
            mock.patch.object(settings, "DRY_RUN", False),
            mock.patch.object(settings, "GROKBOT_NEWS_ENABLED", enabled),
            mock.patch.object(settings, "X_SEARCH_ENABLED", False),
            mock.patch.object(events, "ingest_feeds", side_effect=ingest),
            mock.patch.object(events, "_load_stream", return_value=self.stream),
            mock.patch.object(events, "_mark_consumed", wraps=events._mark_consumed),
        )

    def test_flag_off_marks_the_pick_and_adds_no_shortlist(self) -> None:
        patches = self._patches(False)
        started = [p.start() for p in patches]
        try:
            mark = started[-1]
            text, _src, tap = asyncio.run(events.get_events(run_id="off1", lane="space"))
        finally:
            for p in patches:
                p.stop()
        self.assertTrue("Starship" in text or "Falcon 9" in text)
        self.assertNotIn("grokbot_shortlist", tap)
        self.assertEqual(mark.call_count, 1)

    def test_flag_on_keeps_several_unused_stories_for_the_routine(self) -> None:
        patches = self._patches(True)
        started = [p.start() for p in patches]
        try:
            mark = started[-1]
            _text, _src, tap = asyncio.run(events.get_events(run_id="on1", lane="space"))
        finally:
            for p in patches:
                p.stop()
        rows = tap["grokbot_shortlist"]
        self.assertGreaterEqual(len(rows), 2)
        blob = " ".join(row["text"] for row in rows)
        self.assertIn("Starship", blob)
        self.assertIn("Falcon 9", blob)
        self.assertEqual(mark.call_count, 0)
        with mock.patch.object(settings, "GROKBOT_NEWS_ENABLED", False):
            self.assertFalse(events.defer_story_mark())
        with mock.patch.object(settings, "GROKBOT_NEWS_ENABLED", True), mock.patch.object(
            settings, "DRY_RUN", False
        ):
            self.assertTrue(events.defer_story_mark())


class GeneratePaths(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        pipeline._current = None
        pipeline._history.clear()
        pipeline._batch = None
        self.payloads: list[dict] = []
        self.fetches: list[str] = []
        self.fetch_script: list = []
        self.post_result: int | Exception = 200
        self.chats: list[tuple[str, str]] = []
        self.images: list[str] = []
        self.published: list[str] = []
        self.events_text = EVENTS
        self.addCleanup(self._reset_pipeline)
        for patcher in (
            mock.patch.object(settings, "ART_STORAGE_PATH", self.tmp.name),
            mock.patch.object(settings, "DRY_RUN", False),
            mock.patch.object(settings, "GROKBOT_NEWS_ENABLED", False),
            mock.patch.object(settings, "AUTO_PUBLISH", False),
            mock.patch.object(settings, "EDGE_TEXT", "xai"),
            mock.patch.object(settings, "GROKBOT_NEWS_WEBHOOK_URL", "https://hooks.example.test/hook"),
            mock.patch.object(settings, "GROKBOT_NEWS_WEBHOOK_KEY", SECRET),
            mock.patch.object(settings, "GROKBOT_NEWS_WEBHOOK_HEADER", "Authorization"),
            mock.patch.object(settings, "GROKBOT_NEWS_INITIAL_DELAY_SECONDS", 0),
            mock.patch.object(settings, "GROKBOT_NEWS_POLL_SECONDS", 0),
            mock.patch.object(settings, "GROKBOT_NEWS_MAX_CHECKS", 4),
            mock.patch.object(settings, "GROKBOT_NEWS_TIMEOUT_SECONDS", 30),
            mock.patch.object(settings, "X_SEARCH_ENABLED", False),
            mock.patch.object(events, "get_events", self._fake_events),
            mock.patch.object(xai_chat, "_xai_chat", self._fake_chat),
            mock.patch.object(xai_chat, "finish_robot_post", wraps=xai_chat.finish_robot_post),
            mock.patch("services.xai_imagine.generate_image", self._fake_image),
            mock.patch.object(grokbot_news, "post_webhook", self._fake_post),
            mock.patch.object(grokbot_news, "fetch_caption", self._fake_fetch),
            mock.patch("services.x_publish.publish_run", self._fake_publish),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _reset_pipeline(self) -> None:
        pipeline._current = None
        pipeline._history.clear()
        pipeline._batch = None

    async def _fake_events(self, run_id=None, **kwargs):
        return self.events_text, "news-stream", _tap()

    async def _fake_chat(self, system, user, max_tokens, temperature, model=None):
        self.chats.append((system, user))
        if "art director" in system:
            return ART_SHOT
        return "Plate inbound. Dish open. Data Space on the Starlink link. Not done."

    def _fake_image(self, prompt, run_id, style_label):
        self.images.append(prompt)
        return b"\x89PNG", {"egress_bytes": 3, "model": "test", "source": "test"}

    async def _fake_post(self, payload):
        self.payloads.append(payload)
        if isinstance(self.post_result, Exception):
            raise self.post_result
        return self.post_result

    async def _fake_fetch(self, run_id):
        self.fetches.append(run_id)
        if not self.fetch_script:
            return 404, ""
        item = self.fetch_script.pop(0)
        return item(run_id) if callable(item) else item

    def _fake_publish(self, run_id, with_comments=False):
        self.published.append(run_id)
        return {"x_url": "https://x.com/i/status/1", "reply_count": 1}

    def _run(self) -> dict:
        return asyncio.run(pipeline.run_generate(style_id="data-space", force=True))

    def _art_user(self) -> str:
        art = [user for system, user in self.chats if "art director" in system]
        self.assertEqual(len(art), 1)
        return art[0]

    def test_flag_off_still_uses_the_robot_caption_and_can_auto_post(self) -> None:
        settings.AUTO_PUBLISH = True
        self.events_text = LONG_EVENTS
        meta = self._run()
        self.assertEqual(meta["status"], "complete")
        self.assertNotIn("grokbot_news", meta)
        self.assertEqual(self.payloads, [])
        self.assertEqual(self.fetches, [])
        self.assertLessEqual(len(meta["caption"]), POST_TARGET_MAX)
        self.assertTrue(meta["caption"].startswith("SpaceX"))
        self.assertEqual(self.published, [meta["run_id"]])
        self.assertGreaterEqual(xai_chat.finish_robot_post.call_count, 1)
        self.assertNotIn("CAPTION (shape the picture", self._art_user())
        self.assertNotIn(SECRET, json.dumps(meta))
        self.assertEqual(pipeline.pipeline_status()["auto_publish"], True)

    def test_ready_uses_the_routine_caption_and_art_direction_and_does_not_post(self) -> None:
        settings.GROKBOT_NEWS_ENABLED = True
        settings.AUTO_PUBLISH = True
        self.fetch_script = [_ready_body]
        meta = self._run()
        self.assertEqual(meta["status"], "complete")
        self.assertEqual(meta["grokbot_news"], "ready")
        self.assertEqual(meta["caption"], READY_CAPTION)
        self.assertGreater(len(meta["caption"]), POST_TARGET_MAX)
        self.assertEqual(meta["art_direction"], ART_DIRECTION)
        self.assertNotIn("shredded", meta["caption"])
        self.assertNotIn("slice of the stream", meta["caption"])
        self.assertNotIn("Plate inbound", meta["caption"])
        self.assertNotIn("Delivered. Plate on the glass.", meta["caption"])
        self.assertEqual(xai_chat.finish_robot_post.call_count, 0)
        self.assertTrue(all("art director" in system for system, _user in self.chats))
        art_user = self._art_user()
        self.assertIn(READY_CAPTION, art_user)
        self.assertIn(ART_DIRECTION, art_user)
        self.assertIn(CHOSEN, art_user)
        self.assertTrue(meta["story_override"])
        self.assertEqual(meta["chosen_story"], CHOSEN)
        self.assertIn("Starship", meta["app_story"])
        self.assertEqual(meta["events_tap"]["item_ids"], ["story-2"])
        self.assertEqual(len(self.payloads), 1)
        body = json.dumps(self.payloads[0])
        self.assertNotIn(SECRET, body)
        self.assertNotIn("must-not-leak", body)
        self.assertEqual(
            set(self.payloads[0]),
            {"run_id", "created_at", "style_id", "style_label", "candidates"},
        )
        self.assertGreaterEqual(len(self.payloads[0]["candidates"]), 2)
        self.assertEqual(set(self.payloads[0]["candidates"][0]), {"title", "text", "source", "url", "published", "lane"})
        self.assertEqual(self.payloads[0]["style_id"], "data-space")
        self.assertEqual(meta["style_original"]["style_id"], "data-space")
        self.assertEqual(meta["style_id"], "rootkit-city")
        self.assertEqual(meta["style_label"], "Rootkit City")
        self.assertEqual(meta["style_chosen"]["style_id"], "rootkit-city")
        self.assertEqual(meta["news_lane"], "gpu")
        self.assertEqual(len(self.images), 1)
        self.assertEqual(self.published, [])
        self.assertFalse(pipeline.pipeline_status()["auto_publish"])
        self.assertNotIn(SECRET, json.dumps(meta))
        saved = json.loads((Path(self.tmp.name) / meta["run_id"] / "meta.json").read_text())
        self.assertEqual(saved["grokbot_news"], "ready")
        self.assertEqual(saved["art_direction"], ART_DIRECTION)
        self.assertEqual(saved["caption"], READY_CAPTION)

    def test_rejected_skips_the_image_and_is_not_retried(self) -> None:
        settings.GROKBOT_NEWS_ENABLED = True
        settings.AUTO_PUBLISH = True
        self.fetch_script = [
            lambda run_id: (
                200,
                json.dumps(
                    {
                        "run_id": run_id,
                        "status": "rejected",
                        "caption": "",
                        "art_direction": "",
                        "reject_reason": "every candidate is an ad",
                    }
                ),
            )
        ]
        meta = self._run()
        self.assertEqual(meta["status"], "skipped")
        self.assertEqual(meta["grokbot_news"], "rejected")
        self.assertEqual(meta["reject_reason"], "every candidate is an ad")
        self.assertEqual(self.images, [])
        self.assertEqual(self.chats, [])
        self.assertEqual(self.published, [])
        self.assertEqual(xai_chat.finish_robot_post.call_count, 0)
        self.assertEqual(len(self.payloads), 1)
        self.assertEqual(len(self.fetches), 1)
        self.assertEqual(meta["grokbot_retired"], 2)
        self.assertTrue(events._is_story_used({"id": "story-1", "title": APP_STORY}))
        self.assertTrue(
            events._is_story_used(
                {"id": "story-2", "title": "NVIDIA Blackwell GPU is now available", "text": CHOSEN}
            )
        )
        self.assertFalse((Path(self.tmp.name) / meta["run_id"] / "art.png").exists())

    def test_timeout_falls_back_to_the_wire_headline_and_still_draws(self) -> None:
        settings.GROKBOT_NEWS_ENABLED = True
        settings.AUTO_PUBLISH = True
        settings.GROKBOT_NEWS_MAX_CHECKS = 1
        meta = self._run()
        expected = article_from_wire(_primary_wire(EVENTS))
        self.assertEqual(meta["grokbot_news"], "timeout")
        self.assertTrue(meta["grokbot_fallback"])
        self.assertEqual(meta["caption"], expected)
        self.assertEqual(meta["status"], "complete")
        self.assertEqual(len(self.images), 1)
        self.assertNotIn("CAPTION (shape the picture", self._art_user())
        self.assertEqual(xai_chat.finish_robot_post.call_count, 0)
        self.assertEqual(self.published, [])
        self.assertEqual(len(self.fetches), 1)

    def test_webhook_failure_and_invalid_file_fall_back_without_waiting(self) -> None:
        settings.GROKBOT_NEWS_ENABLED = True
        settings.GROKBOT_NEWS_TIMEOUT_SECONDS = 30
        self.post_result = 503
        failed = self._run()
        self.assertEqual(failed["grokbot_news"], "fallback")
        self.assertEqual(failed["grokbot_news_detail"], "webhook_http_503")
        self.assertTrue(failed["grokbot_fallback"])
        self.assertEqual(failed["caption"], article_from_wire(_primary_wire(EVENTS)))
        self.assertEqual(self.fetches, [])
        self.assertEqual(self.published, [])

        self.post_result = 200
        self.fetch_script = [(200, "{not json")]
        invalid = self._run()
        self.assertEqual(invalid["grokbot_news"], "fallback")
        self.assertEqual(invalid["grokbot_news_detail"], "invalid_caption_file")
        self.assertEqual(len(self.fetches), 1)
        self.assertEqual(invalid["caption"], article_from_wire(_primary_wire(EVENTS)))
        self.assertEqual(len(self.images), 2)

    def test_a_later_file_is_ready_after_a_miss(self) -> None:
        settings.GROKBOT_NEWS_ENABLED = True
        settings.GROKBOT_NEWS_TIMEOUT_SECONDS = 30
        self.fetch_script = [(404, ""), _ready_body]
        meta = self._run()
        self.assertEqual(meta["grokbot_news"], "ready")
        self.assertEqual(meta["caption"], READY_CAPTION)
        self.assertEqual(len(self.fetches), 2)

    def test_dry_run_does_not_call_the_webhook(self) -> None:
        settings.GROKBOT_NEWS_ENABLED = True
        settings.DRY_RUN = True
        settings.AUTO_PUBLISH = True
        meta = self._run()
        self.assertEqual(self.payloads, [])
        self.assertEqual(self.fetches, [])
        self.assertEqual(meta["grokbot_news"], "skipped")
        self.assertEqual(meta["grokbot_news_detail"], "dry_run")
        self.assertEqual(meta["caption"], _DRY_TUNA_POST)
        self.assertEqual(meta["status"], "complete")
        self.assertEqual(self.published, [])

class ResolveFallback(unittest.TestCase):
    def test_unconfigured_webhook_falls_back_without_a_request(self) -> None:
        with (
            mock.patch.object(settings, "GROKBOT_NEWS_ENABLED", True),
            mock.patch.object(settings, "DRY_RUN", False),
            mock.patch.object(settings, "GROKBOT_NEWS_WEBHOOK_URL", ""),
            mock.patch.object(settings, "GROKBOT_NEWS_WEBHOOK_KEY", SECRET),
        ):
            outcome = asyncio.run(
                grokbot_news.resolve(
                    {
                        "run_id": "20261216_010101",
                        "created_at": "2026-12-16T01:01:01+00:00",
                        "events": EVENTS,
                        "events_tap": _tap(),
                    },
                    {"id": "data-space", "label": "Data Space"},
                )
            )
        self.assertEqual(outcome.status, "fallback")
        self.assertEqual(outcome.detail, "webhook_not_configured")


class ChosenStory(unittest.TestCase):
    def test_a_different_story_replaces_the_wire(self) -> None:
        meta = {"events": EVENTS, "events_tap": _tap()}
        updated = apply_chosen_story(meta, CHOSEN, EVENTS)
        self.assertIn("NVIDIA", updated)
        self.assertTrue(meta["story_override"])
        self.assertIn("Starship", meta["app_story"])
        self.assertEqual(meta["events_tap"]["item_ids"], ["story-2"])

    def test_the_same_story_stays(self) -> None:
        meta = {"events": EVENTS, "events_tap": _tap()}
        updated = apply_chosen_story(meta, APP_STORY, EVENTS)
        self.assertEqual(updated, EVENTS)
        self.assertNotIn("story_override", meta)


class ApprovalHold(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        scheduler._fired_hour = None
        scheduler._inflight = False
        self.published: list[str] = []
        self.addCleanup(lambda: setattr(scheduler, "_fired_hour", None))
        self.addCleanup(lambda: setattr(scheduler, "_inflight", False))

    async def _generate(self, match_story=True, force=False):
        return {"run_id": "20261216_120000", "status": "complete", "dry_run": False}

    def _publish(self, run_id, with_comments=False):
        self.published.append(run_id)
        return {"x_url": "https://x.com/i/status/9"}

    def test_scheduled_run_does_not_post_while_enabled_and_does_when_disabled(self) -> None:
        with (
            mock.patch.object(settings, "ART_STORAGE_PATH", self.tmp.name),
            mock.patch.object(settings, "DRY_RUN", False),
            mock.patch.object(settings, "GROKBOT_NEWS_ENABLED", True),
            mock.patch.object(pipeline, "run_generate", self._generate),
            mock.patch("services.x_publish.publish_run", self._publish),
        ):
            asyncio.run(scheduler._job())
        self.assertEqual(self.published, [])

        scheduler._fired_hour = None
        scheduler._inflight = False
        with (
            mock.patch.object(settings, "ART_STORAGE_PATH", self.tmp.name),
            mock.patch.object(settings, "DRY_RUN", False),
            mock.patch.object(settings, "GROKBOT_NEWS_ENABLED", False),
            mock.patch.object(pipeline, "run_generate", self._generate),
            mock.patch("services.x_publish.publish_run", self._publish),
        ):
            asyncio.run(scheduler._job())
        self.assertEqual(self.published, ["20261216_120000"])


class ManualPostStillWorks(unittest.TestCase):
    def test_post_button_sends_the_studio_line_when_enabled(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        img = Path(tmp.name) / "art.png"
        img.write_bytes(b"\x89PNG fake")
        meta = {
            "run_id": "20261216_120000",
            "status": "complete",
            "caption": READY_CAPTION,
        }
        calls: list[tuple[str, dict]] = []

        class Resp:
            def __init__(self, status: int, data: dict):
                self.status_code = status
                self._data = data
                self.text = ""

            def json(self):
                return self._data

        replies = iter(
            [
                Resp(200, {"data": {"id": "77"}}),
                Resp(201, {"data": {"id": "100"}}),
                Resp(201, {"data": {"id": "101"}}),
            ]
        )

        def post(url, **kw):
            calls.append((url, kw))
            return next(replies)

        with (
            mock.patch.object(settings, "GROKBOT_NEWS_ENABLED", True),
            mock.patch.object(x_publish.art_store, "load_run", return_value=meta),
            mock.patch.object(x_publish.art_store, "image_path", return_value=img),
            mock.patch.object(x_publish.art_store, "save_run", return_value=meta),
            mock.patch.object(x_publish, "_push_plate_before_tweet"),
            mock.patch.object(x_publish, "_refresh_feed_after_tweet", return_value=None),
            mock.patch.object(x_publish, "plate_url_for", return_value="https://planethack.space/p/AbC1234"),
            mock.patch("services.x_auth.auth_header", return_value={"Authorization": "Bearer t"}),
            mock.patch("services.events.mark_run_stories_used"),
            mock.patch.object(x_publish.requests, "post", side_effect=post),
        ):
            out = x_publish.publish_run("20261216_120000")
        self.assertEqual(out["x_post_id"], "100")
        reply = calls[2][1]["json"]
        self.assertEqual(
            reply["text"],
            "Check the plate on my space television: https://planethack.space/p/AbC1234",
        )
        self.assertNotIn("http", calls[1][1]["json"]["text"])
        self.assertGreater(len(calls[1][1]["json"]["text"]), POST_TARGET_MAX)


class RejectedNotResent(unittest.TestCase):
    def test_a_second_gather_drops_the_rejected_shortlist(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        now = datetime.now(timezone.utc).isoformat()

        def story(i: int, title: str) -> dict:
            return {
                "id": f"id-{i}",
                "title": title,
                "line": title,
                "summary": title,
                "source": "gnews-spacex",
                "lane": "space",
                "link": f"https://news.example/{i}",
                "published_at": now,
                "published": now,
                "score": 50,
            }

        first = [
            story(1, "SpaceX Starship launched from Starbase before dawn today."),
            story(2, "Falcon 9 deployed a Starlink group from the California coast."),
        ]
        fresh = story(3, "SpaceX booster landed at Cape Canaveral after the orbital flight.")
        stream = {"items": list(first), "taps": 0, "schema": "cool-tech-v2"}

        async def ingest(force: bool = False):
            return {"cached": False, "new": len(stream["items"])}

        with (
            mock.patch.object(settings, "ART_STORAGE_PATH", tmp.name),
            mock.patch.object(settings, "DRY_RUN", False),
            mock.patch.object(settings, "GROKBOT_NEWS_ENABLED", True),
            mock.patch.object(settings, "X_SEARCH_ENABLED", False),
            mock.patch.object(events, "ingest_feeds", side_effect=ingest),
            mock.patch.object(events, "_load_stream", return_value=stream),
        ):
            _text, _src, tap = asyncio.run(events.get_events(run_id="rej1", lane="space"))
            sent = [row["title"] for row in tap["grokbot_shortlist"]]
            self.assertGreaterEqual(len(sent), 2)
            n = grokbot_news.retire_rejected_candidates(
                {"run_id": "rej1", "events_tap": tap}
            )
            self.assertEqual(n, len(sent))
            stream["items"] = list(first) + [fresh]
            _text2, _src2, tap2 = asyncio.run(events.get_events(run_id="rej2", lane="space"))
        again = [row["title"] for row in tap2["grokbot_shortlist"]]
        for title in sent:
            self.assertNotIn(title, again)
        self.assertIn(fresh["title"], again)


class PollSchedule(unittest.TestCase):
    def _clock(self):
        state = {"t": 1000.0}
        sleeps: list[float] = []

        def now() -> float:
            return state["t"]

        async def pause(seconds: float) -> None:
            sleeps.append(seconds)
            state["t"] += float(seconds)

        return now, pause, sleeps

    def _run(self, *, fetch, initial, interval, checks, timeout):
        now, pause, sleeps = self._clock()

        async def go():
            return await grokbot_news.poll_caption(
                "20261216_010101",
                sleep=pause,
                monotonic=now,
            )

        with (
            mock.patch.object(settings, "GROKBOT_NEWS_INITIAL_DELAY_SECONDS", initial),
            mock.patch.object(settings, "GROKBOT_NEWS_POLL_SECONDS", interval),
            mock.patch.object(settings, "GROKBOT_NEWS_MAX_CHECKS", checks),
            mock.patch.object(settings, "GROKBOT_NEWS_TIMEOUT_SECONDS", timeout),
            mock.patch.object(grokbot_news, "fetch_caption", fetch),
        ):
            result = asyncio.run(go())
        return result, sleeps

    def test_first_check_waits_then_the_interval_stops_at_the_cap(self) -> None:
        fetches: list[float] = []

        async def fetch(run_id: str):
            fetches.append(1)
            return 404, ""

        result, sleeps = self._run(
            fetch=fetch, initial=150, interval=60, checks=10, timeout=750
        )
        self.assertEqual(result.kind, "timeout")
        self.assertEqual(sleeps, [150, *([60] * 9)])
        self.assertEqual(len(fetches), 10)

    def test_a_ready_file_on_the_first_check_does_not_poll_again(self) -> None:
        fetches: list[int] = []

        async def fetch(run_id: str):
            fetches.append(1)
            return _ready_body(run_id)

        result, sleeps = self._run(
            fetch=fetch, initial=150, interval=60, checks=10, timeout=750
        )
        self.assertEqual(result.kind, "ok")
        assert result.data is not None
        self.assertEqual(result.data["caption"], READY_CAPTION)
        self.assertEqual(sleeps, [150])
        self.assertEqual(fetches, [1])

    def test_the_timeout_stops_the_cap_early(self) -> None:
        fetches: list[int] = []

        async def fetch(run_id: str):
            fetches.append(1)
            return 404, ""

        result, sleeps = self._run(
            fetch=fetch, initial=150, interval=60, checks=10, timeout=200
        )
        self.assertEqual(result.kind, "timeout")
        self.assertEqual(sleeps, [150, 50])
        self.assertEqual(fetches, [1])


class GithubToken(unittest.TestCase):
    def test_token_header_is_sent_only_when_set(self) -> None:
        seen: list[str | None] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request.headers.get("authorization"))
            return httpx.Response(404, text="missing")

        transport = httpx.MockTransport(handler)
        real = httpx.AsyncClient

        def factory(*args, **kwargs):
            kwargs["transport"] = transport
            return real(*args, **kwargs)

        with mock.patch.object(httpx, "AsyncClient", factory):
            with mock.patch.object(settings, "GITHUB_TOKEN", ""):
                _url, _params, headers = caption_fetch_spec("20261216_010101")
                self.assertNotIn("Authorization", headers)
                asyncio.run(grokbot_news.fetch_caption("20261216_010101"))
            with mock.patch.object(settings, "GITHUB_TOKEN", "ghp_example"):
                _url, _params, headers = caption_fetch_spec("20261216_010101")
                self.assertEqual(headers["Authorization"], "Bearer ghp_example")
                asyncio.run(grokbot_news.fetch_caption("20261216_010101"))
            with mock.patch.object(settings, "GITHUB_TOKEN", "Bearer ghp_example"):
                _url, _params, headers = caption_fetch_spec("20261216_010101")
                self.assertEqual(headers["Authorization"], "Bearer ghp_example")
        self.assertEqual(seen, [None, "Bearer ghp_example"])


class GalleryRejectReason(unittest.TestCase):
    def test_the_list_payload_includes_the_skip_reason(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        from routers.gallery import list_gallery
        from services import art_store

        meta = {
            "run_id": "20261216_010101",
            "status": "skipped",
            "reject_reason": "every candidate is an ad",
            "grokbot_news": "rejected",
            "style_id": "data-space",
            "style_label": "Data Space",
        }
        with mock.patch.object(settings, "ART_STORAGE_PATH", tmp.name):
            art_store.save_run(meta)
            payload = asyncio.run(list_gallery())
        row = payload["runs"][0]
        self.assertEqual(row["status"], "skipped")
        self.assertEqual(row["reject_reason"], "every candidate is an ad")
        self.assertEqual(row["grokbot_news"], "rejected")
        self.assertFalse(row["has_image"])


class PlateFollowsStory(unittest.TestCase):
    def test_same_core_keeps_the_plate(self) -> None:
        style = {"id": "data-space", "label": "Data Space", "lane": "space"}
        meta = {"chosen_story": APP_STORY, "events": EVENTS}
        fitted = grokbot_news.fit_plate_to_story(meta, style, EVENTS)
        self.assertIs(fitted, style)
        self.assertNotIn("style_original", meta)


if __name__ == "__main__":
    unittest.main()
