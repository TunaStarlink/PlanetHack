"""Grok Bot queue: the app takes the next unprocessed file and does not gather news."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
from fastapi import BackgroundTasks  # noqa: E402

from config import Settings, settings  # noqa: E402
from routers.generate import GenerateRequest, generate  # noqa: E402
from services import art_store, events, grokbot_news, pipeline, scheduler, x_publish, xai_chat  # noqa: E402
from services.grokbot_news import (  # noqa: E402
    BRANCH,
    REPO,
    QueuePost,
    github_headers,
    parse_queue_file,
    pending_names,
)
from services.x_publish import build_link_reply, plate_url_for  # noqa: E402
from services.xai_chat import POST_TARGET_MAX, _DRY_TUNA_POST  # noqa: E402

SHIP = "20261216-0900-starship-catch"
NVIDIA = "20261216-1100-blackwell"
SHIP_FILE = f"{SHIP}.json"
NVIDIA_FILE = f"{NVIDIA}.json"
SHIP_HEAD = "SpaceX caught the Super Heavy booster on the tower."
NVIDIA_HEAD = "NVIDIA Blackwell GPU is now available for cloud clusters."
ART_DIRECTION = (
    "The catch data came in through Starlink, shredded into wireless data, and the plate "
    "is that data assembled: a slice of the stream at the moment the arms closed."
)
CAPTION = (
    "SpaceX caught the Super Heavy booster on the tower. The arms closed on the steel "
    "and the vehicle stayed upright, the first catch of this flight campaign. Four engines "
    "had lit, then cut, and the arms took the weight while the bay stayed clear of boats. "
    "The tower cameras showed the grid fins locked and the tank frost still on the skin.\n\n"
    "This plate is Data Space: the booster stands in a neon bay, brushed steel catching "
    "cyan along the seams, magenta on the catch arms, acid-green only in the small status "
    "lights. The bay is dark. The ship is the bright thing in it.\n\n"
    "The studio link stayed up for the whole catch, the same dish that carried the call."
)
ART_SHOT = (
    "SHOT: wide 16:9 void black bay, brushed steel booster, cyan seams, "
    "magenta on the catch arms, no people and no readable text.\n"
    "HERO: Super Heavy\n"
    "METAPHOR: the catch as light\n"
)
PREFIX = "Check the plate on my space television: "


def _body(queue_id: str, headline: str, plate: str = "") -> str:
    return json.dumps(
        {
            "id": queue_id,
            "headline": headline,
            "caption": CAPTION,
            "art_direction": ART_DIRECTION,
            "plate_type": plate,
            "sources": [{"title": headline, "url": "https://example.com/a", "source": "spacex"}],
            "written_at": "2026-12-16T12:00:00+00:00",
        }
    )


class Defaults(unittest.TestCase):
    def test_only_the_flag_and_an_optional_token_remain(self) -> None:
        fields = Settings.model_fields
        self.assertIs(fields["GROKBOT_NEWS_ENABLED"].default, False)
        self.assertEqual(fields["GITHUB_TOKEN"].default, "")
        self.assertNotIn("GROKBOT_NEWS_WEBHOOK_URL", fields)
        self.assertNotIn("GROKBOT_NEWS_POLL_SECONDS", fields)
        self.assertNotIn("GROKBOT_NEWS_TIMEOUT_SECONDS", fields)
        self.assertGreater(len(CAPTION), POST_TARGET_MAX)
        self.assertNotIn("shredded", CAPTION)

    def test_github_token_header_is_sent_only_when_set(self) -> None:
        with mock.patch.object(settings, "GITHUB_TOKEN", ""):
            headers = github_headers(raw=True)
            self.assertNotIn("Authorization", headers)
        with mock.patch.object(settings, "GITHUB_TOKEN", "ghp_example"):
            headers = github_headers(raw=False)
            self.assertEqual(headers["Authorization"], "Bearer ghp_example")
        with mock.patch.object(settings, "GITHUB_TOKEN", "Bearer ghp_example"):
            self.assertEqual(github_headers(raw=True)["Authorization"], "Bearer ghp_example")

    def test_reply_names_the_plate_only_while_the_flag_is_on(self) -> None:
        url = plate_url_for("20261112_125109")
        with mock.patch.object(settings, "GROKBOT_NEWS_ENABLED", False):
            self.assertEqual(build_link_reply("20261112_125109"), url)
        with mock.patch.object(settings, "GROKBOT_NEWS_ENABLED", True):
            self.assertEqual(build_link_reply("20261112_125109"), f"{PREFIX}{url}")


class QueueOrder(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.reads: list[str] = []
        self.lists = 0
        self.files = {
            SHIP_FILE: _body(SHIP, SHIP_HEAD, "data-space"),
            NVIDIA_FILE: _body(NVIDIA, NVIDIA_HEAD, ""),
        }

    async def _list(self) -> list[str]:
        self.lists += 1
        return [NVIDIA_FILE, SHIP_FILE]

    async def _read(self, name: str) -> str:
        self.reads.append(name)
        return self.files[name]

    def _patches(self):
        return (
            mock.patch.object(settings, "ART_STORAGE_PATH", self.tmp.name),
            mock.patch.object(grokbot_news, "list_queue_names", self._list),
            mock.patch.object(grokbot_news, "read_queue_file", self._read),
        )

    def test_empty_queue_reads_no_file(self) -> None:
        async def empty() -> list[str]:
            self.lists += 1
            return []

        with (
            mock.patch.object(settings, "ART_STORAGE_PATH", self.tmp.name),
            mock.patch.object(grokbot_news, "list_queue_names", empty),
            mock.patch.object(grokbot_news, "read_queue_file", self._read),
        ):
            got = asyncio.run(grokbot_news.take_next())
        self.assertIsNone(got)
        self.assertEqual(self.reads, [])
        self.assertEqual(self.lists, 1)

    def test_next_unprocessed_file_is_the_earliest_name(self) -> None:
        with self._patches()[0], self._patches()[1], self._patches()[2]:
            first = asyncio.run(grokbot_news.take_next())
            self.assertIn(SHIP, grokbot_news.processed_ids())
        assert first is not None
        self.assertEqual(first.id, SHIP)
        self.assertEqual(self.reads, [SHIP_FILE])
        self.assertEqual(self.lists, 1)

    def test_ledger_skips_a_processed_file_after_restart(self) -> None:
        with (
            mock.patch.object(settings, "ART_STORAGE_PATH", self.tmp.name),
            mock.patch.object(grokbot_news, "list_queue_names", self._list),
            mock.patch.object(grokbot_news, "read_queue_file", self._read),
        ):
            grokbot_news.remember(SHIP, status="processed", run_id="old")
            nxt = asyncio.run(grokbot_news.take_next())
            again = asyncio.run(grokbot_news.take_next())
        assert nxt is not None
        self.assertEqual(nxt.id, NVIDIA)
        self.assertEqual(self.reads, [NVIDIA_FILE])
        self.assertIsNone(again)
        self.assertEqual(self.lists, 2)
        saved = json.loads((Path(self.tmp.name) / ".grokbot_queue.json").read_text())
        self.assertIn(SHIP, saved["ids"])
        self.assertIn(NVIDIA, saved["ids"])

    def test_a_bad_file_is_remembered_and_the_next_run_moves_on(self) -> None:
        self.files[SHIP_FILE] = "{"
        with (
            mock.patch.object(settings, "ART_STORAGE_PATH", self.tmp.name),
            mock.patch.object(grokbot_news, "list_queue_names", self._list),
            mock.patch.object(grokbot_news, "read_queue_file", self._read),
        ):
            skipped = asyncio.run(grokbot_news.take_next())
            nxt = asyncio.run(grokbot_news.take_next())
        self.assertIsNone(skipped)
        assert nxt is not None
        self.assertEqual(nxt.id, NVIDIA)
        self.assertEqual(self.reads, [SHIP_FILE, NVIDIA_FILE])

    def test_listing_uses_the_token_only_when_it_is_set(self) -> None:
        seen: list[str | None] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request.headers.get("authorization"))
            if request.url.path.endswith("/queue"):
                payload = [
                    {"name": SHIP_FILE, "type": "file"},
                    {"name": "notes.txt", "type": "file"},
                    {"name": "nested", "type": "dir"},
                ]
                return httpx.Response(200, json=payload)
            self.assertIn(SHIP_FILE, request.url.path)
            self.assertIn("ref=grokbot-news", str(request.url))
            self.assertEqual(request.headers.get("accept"), "application/vnd.github.raw")
            self.assertEqual(request.headers.get("cache-control"), "no-cache")
            return httpx.Response(200, text=_body(SHIP, SHIP_HEAD, "data-tunnel"))

        transport = httpx.MockTransport(handler)
        real = httpx.AsyncClient

        def factory(*args, **kwargs):
            kwargs["transport"] = transport
            return real(*args, **kwargs)

        with (
            mock.patch.object(settings, "ART_STORAGE_PATH", self.tmp.name),
            mock.patch.object(httpx, "AsyncClient", factory),
            mock.patch.object(settings, "GITHUB_TOKEN", ""),
        ):
            post = asyncio.run(grokbot_news.take_next())
        assert post is not None
        self.assertEqual(post.plate_type, "data-tunnel")
        self.assertEqual(seen, [None, None])
        self.assertEqual(BRANCH, "grokbot-news")
        self.assertIn("TunaStarlink/PlanetHack", REPO)

        seen.clear()
        with (
            mock.patch.object(settings, "ART_STORAGE_PATH", self.tmp.name),
            mock.patch.object(httpx, "AsyncClient", factory),
            mock.patch.object(settings, "GITHUB_TOKEN", "ghp_example"),
        ):
            # The first take already recorded SHIP, so this listing finds nothing new
            # unless the ledger path is a fresh directory. Use the same tmp, so claim
            # a second name by resetting the ledger file.
            ledger = Path(self.tmp.name) / ".grokbot_queue.json"
            if ledger.exists():
                ledger.unlink()
            post = asyncio.run(grokbot_news.take_next())
        assert post is not None
        self.assertEqual(seen, ["Bearer ghp_example", "Bearer ghp_example"])


class PlateChoice(unittest.TestCase):
    def test_a_known_plate_type_wins_and_a_blank_one_follows_the_headline(self) -> None:
        named = parse_queue_file(SHIP_FILE, _body(SHIP, SHIP_HEAD, "data-tunnel"))
        assert named is not None
        self.assertEqual(grokbot_news.style_for_post(named)["id"], "data-tunnel")
        blank = parse_queue_file(SHIP_FILE, _body(SHIP, SHIP_HEAD, ""))
        assert blank is not None
        self.assertEqual(grokbot_news.style_for_post(blank)["id"], "data-space")
        gpu = parse_queue_file(NVIDIA_FILE, _body(NVIDIA, NVIDIA_HEAD, "not-a-style"))
        assert gpu is not None
        self.assertEqual(grokbot_news.style_for_post(gpu)["id"], "rootkit-city")
        self.assertIsNone(parse_queue_file(SHIP_FILE, _body("other-id", SHIP_HEAD, "data-space")))
        self.assertEqual(pending_names([NVIDIA_FILE, SHIP_FILE], {SHIP}), [NVIDIA_FILE])


class GenerateFromQueue(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        pipeline._current = None
        pipeline._history.clear()
        self.addCleanup(lambda: setattr(pipeline, "_current", None))
        self.chats: list[tuple[str, str]] = []
        self.images: list[str] = []
        self.published: list[str] = []
        self.events_calls = 0
        for patcher in (
            mock.patch.object(settings, "ART_STORAGE_PATH", self.tmp.name),
            mock.patch.object(settings, "DRY_RUN", False),
            mock.patch.object(settings, "GROKBOT_NEWS_ENABLED", False),
            mock.patch.object(settings, "AUTO_PUBLISH", False),
            mock.patch.object(settings, "EDGE_TEXT", "xai"),
            mock.patch.object(events, "get_events", self._events),
            mock.patch.object(xai_chat, "_xai_chat", self._chat),
            mock.patch.object(xai_chat, "finish_robot_post", wraps=xai_chat.finish_robot_post),
            mock.patch("services.xai_imagine.generate_image", self._image),
            mock.patch("services.x_publish.publish_run", self._publish),
            mock.patch.object(grokbot_news, "list_queue_names", self._no_github),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    async def _events(self, run_id=None, **kwargs):
        self.events_calls += 1
        return ("- SpaceX Starship launched from Starbase before the window closed. " * 8, "news-stream", {"item_ids": ["s1"], "primary_title": "SpaceX Starship launched.", "headlines": []})

    async def _chat(self, system, user, max_tokens, temperature, model=None):
        self.chats.append((system, user))
        if "art director" in system:
            return ART_SHOT
        return "Plate inbound. Dish open. Data Space on the Starlink link. Not done."

    def _image(self, prompt, run_id, style_label):
        self.images.append(prompt)
        return b"\x89PNG", {"egress_bytes": 1, "model": "test", "source": "test"}

    def _publish(self, run_id, with_comments=False):
        self.published.append(run_id)
        return {"x_url": "https://x.com/i/status/1", "reply_count": 1}

    async def _no_github(self):
        raise AssertionError("GitHub was called")

    def _queue(self, plate: str, headline: str = SHIP_HEAD, queue_id: str = SHIP) -> QueuePost:
        return QueuePost(
            id=queue_id,
            headline=headline,
            caption=CAPTION,
            art_direction=ART_DIRECTION,
            plate_type=plate,
            sources=[{"title": headline, "url": "https://example.com/a", "source": "spacex"}],
            written_at="2026-12-16T12:00:00+00:00",
            filename=f"{queue_id}.json",
        )

    def test_flag_off_still_gathers_the_wire_and_can_auto_post(self) -> None:
        settings.AUTO_PUBLISH = True
        meta = asyncio.run(pipeline.run_generate(style_id="data-space", force=True))
        self.assertEqual(meta["status"], "complete")
        self.assertNotIn("grokbot_news", meta)
        self.assertEqual(self.events_calls, 1)
        self.assertLessEqual(len(meta["caption"]), POST_TARGET_MAX)
        self.assertGreaterEqual(xai_chat.finish_robot_post.call_count, 1)
        self.assertEqual(self.published, [meta["run_id"]])
        self.assertNotIn("CAPTION (shape the picture", self.chats[0][1])

    def test_a_queued_post_is_the_plate_and_is_not_auto_posted(self) -> None:
        settings.GROKBOT_NEWS_ENABLED = True
        settings.AUTO_PUBLISH = True
        queued = self._queue("data-tunnel")

        async def take():
            return queued

        with mock.patch.object(grokbot_news, "take_next", take):
            meta = asyncio.run(pipeline.run_generate(match_story=True, force=True))
        self.assertEqual(meta["status"], "complete")
        self.assertEqual(meta["grokbot_news"], "queue")
        self.assertEqual(meta["caption"], CAPTION)
        self.assertEqual(meta["art_direction"], ART_DIRECTION)
        self.assertEqual(meta["headline"], SHIP_HEAD)
        self.assertEqual(meta["events_tap"]["primary_title"], SHIP_HEAD)
        self.assertEqual(meta["style_id"], "data-tunnel")
        self.assertEqual(meta["queue_id"], SHIP)
        self.assertEqual(self.events_calls, 0)
        self.assertEqual(xai_chat.finish_robot_post.call_count, 0)
        self.assertEqual(self.published, [])
        self.assertEqual(len(self.images), 1)
        art = next(user for system, user in self.chats if "art director" in system)
        self.assertIn(CAPTION, art)
        self.assertIn(ART_DIRECTION, art)
        self.assertNotIn("shredded", meta["caption"])
        self.assertFalse(pipeline.pipeline_status()["auto_publish"])

    def test_a_missing_plate_type_follows_the_headline(self) -> None:
        settings.GROKBOT_NEWS_ENABLED = True

        async def take():
            return self._queue("", NVIDIA_HEAD, NVIDIA)

        with mock.patch.object(grokbot_news, "take_next", take):
            meta = asyncio.run(pipeline.run_generate(style_id="data-space", force=True))
        self.assertEqual(meta["style_id"], "rootkit-city")
        self.assertEqual(meta["headline"], NVIDIA_HEAD)
        self.assertEqual(self.events_calls, 0)

    def test_an_empty_queue_does_not_draw(self) -> None:
        settings.GROKBOT_NEWS_ENABLED = True

        async def take():
            return None

        with mock.patch.object(grokbot_news, "take_next", take):
            with self.assertRaises(grokbot_news.QueueEmpty) as caught:
                asyncio.run(pipeline.run_generate(match_story=True, force=True))
        self.assertIn("nothing queued", str(caught.exception))
        self.assertEqual(self.images, [])
        self.assertEqual(self.events_calls, 0)
        self.assertEqual(self.published, [])
        self.assertTrue(scheduler.wire_has_nothing(caught.exception))
        self.assertEqual(list(Path(self.tmp.name).glob("*/meta.json")), [])

    def test_dry_run_does_not_read_the_queue(self) -> None:
        settings.GROKBOT_NEWS_ENABLED = True
        settings.DRY_RUN = True
        meta = asyncio.run(pipeline.run_generate(style_id="data-space", force=True))
        self.assertEqual(meta["caption"], _DRY_TUNA_POST)
        self.assertEqual(meta["status"], "complete")
        self.assertNotIn("queue_id", meta)


class ManualGenerate(unittest.TestCase):
    def test_nothing_queued_is_reported_and_a_post_starts_one_plate(self) -> None:
        async def empty() -> bool:
            return False

        with (
            mock.patch.object(settings, "GROKBOT_NEWS_ENABLED", True),
            mock.patch.object(settings, "DRY_RUN", False),
            mock.patch.object(grokbot_news, "has_unprocessed", empty),
            mock.patch.object(pipeline, "run_generate", side_effect=AssertionError("drew")),
        ):
            result = asyncio.run(generate(GenerateRequest(all_styles=True, wait=True), BackgroundTasks()))
        self.assertFalse(result["started"])
        self.assertEqual(result["message"], "nothing queued")

        calls: list[dict] = []

        async def once(**kwargs):
            calls.append(kwargs)
            return {"run_id": "20261216_120000", "status": "complete"}

        async def ready() -> bool:
            return True

        with (
            mock.patch.object(settings, "GROKBOT_NEWS_ENABLED", True),
            mock.patch.object(settings, "DRY_RUN", False),
            mock.patch.object(grokbot_news, "has_unprocessed", ready),
            mock.patch.object(pipeline, "run_generate", once),
        ):
            started = asyncio.run(generate(GenerateRequest(all_styles=True, wait=True), BackgroundTasks()))
        self.assertTrue(started["started"])
        self.assertEqual(started["message"], "plate from the queue")
        self.assertEqual(len(calls), 1)


class SchedulerHold(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        scheduler._fired_hour = None
        scheduler._inflight = False
        self.published: list[str] = []
        self.addCleanup(lambda: setattr(scheduler, "_fired_hour", None))
        self.addCleanup(lambda: setattr(scheduler, "_inflight", False))

    def _publish(self, run_id, with_comments=False):
        self.published.append(run_id)
        return {"x_url": "https://x.com/i/status/9"}

    def test_a_finished_queue_plate_is_not_posted_and_an_empty_queue_is_a_wait(self) -> None:
        async def done(**kwargs):
            return {"run_id": "20261216_120000", "status": "complete", "dry_run": False}

        with (
            mock.patch.object(settings, "ART_STORAGE_PATH", self.tmp.name),
            mock.patch.object(settings, "DRY_RUN", False),
            mock.patch.object(settings, "GROKBOT_NEWS_ENABLED", True),
            mock.patch.object(pipeline, "run_generate", done),
            mock.patch("services.x_publish.publish_run", self._publish),
        ):
            asyncio.run(scheduler._job())
        self.assertEqual(self.published, [])

        scheduler._fired_hour = None
        scheduler._inflight = False

        async def empty(**kwargs):
            raise grokbot_news.QueueEmpty("nothing queued")

        with (
            mock.patch.object(settings, "ART_STORAGE_PATH", self.tmp.name),
            mock.patch.object(settings, "DRY_RUN", False),
            mock.patch.object(settings, "GROKBOT_NEWS_ENABLED", True),
            mock.patch.object(pipeline, "run_generate", empty),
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
            mock.patch.object(pipeline, "run_generate", done),
            mock.patch("services.x_publish.publish_run", self._publish),
        ):
            asyncio.run(scheduler._job())
        self.assertEqual(self.published, ["20261216_120000"])


class PostButton(unittest.TestCase):
    def test_manual_post_still_sends_the_studio_line(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        img = Path(tmp.name) / "art.png"
        img.write_bytes(b"\x89PNG fake")
        meta = {"run_id": "20261216_120000", "status": "complete", "caption": CAPTION}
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
        self.assertEqual(
            calls[2][1]["json"]["text"],
            "Check the plate on my space television: https://planethack.space/p/AbC1234",
        )
        self.assertNotIn("http", calls[1][1]["json"]["text"])
        self.assertGreater(len(calls[1][1]["json"]["text"]), POST_TARGET_MAX)


class GalleryStillListsSkipReason(unittest.TestCase):
    def test_reject_reason_is_on_the_gallery_list(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        from routers.gallery import list_gallery

        meta = {
            "run_id": "20261216_010101",
            "status": "skipped",
            "reject_reason": "not used anymore",
            "grokbot_news": "queue",
        }
        with mock.patch.object(settings, "ART_STORAGE_PATH", tmp.name):
            art_store.save_run(meta)
            row = asyncio.run(list_gallery())["runs"][0]
        self.assertEqual(row["reject_reason"], "not used anymore")


if __name__ == "__main__":
    unittest.main()
