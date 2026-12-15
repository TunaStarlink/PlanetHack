"""BrainShare #750: post, then one link reply; one attempt; never a second post or reply."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config  # noqa: E402
from services import x_publish  # noqa: E402


class Resp:
    def __init__(self, status: int, data: dict | None = None, text: str = "") -> None:
        self.status_code = status
        self._data = data or {}
        self.text = text

    def json(self) -> dict:
        return self._data


class PostThenReply(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.img = Path(self.tmp.name) / "art.png"
        self.img.write_bytes(b"\x89PNG fake")
        self.meta = {"run_id": "20261215_120000", "status": "complete", "caption": "Dish caught the burn."}
        self.saved: list[dict] = []
        self.calls: list[tuple[str, dict]] = []
        patches = [
            mock.patch.object(x_publish.art_store, "load_run", side_effect=lambda rid: self.meta),
            mock.patch.object(x_publish.art_store, "image_path", return_value=self.img),
            mock.patch.object(x_publish.art_store, "save_run", side_effect=lambda m: self.saved.append(dict(m))),
            mock.patch.object(x_publish, "_push_plate_before_tweet"),
            mock.patch.object(x_publish, "_refresh_feed_after_tweet", return_value=None),
            mock.patch.object(x_publish, "plate_url_for", return_value="https://planethack.space/p/AbC1234"),
            mock.patch("services.x_auth.auth_header", return_value={"Authorization": "Bearer t"}),
            mock.patch("services.events.mark_run_stories_used", create=True),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def _requests(self, replies: list[Resp]):
        it = iter(replies)

        def post(url, **kw):
            self.calls.append((url, kw))
            return next(it)

        return mock.patch.object(x_publish.requests, "post", side_effect=post)

    def test_post_has_image_no_link_then_one_reply_with_the_link(self) -> None:
        with self._requests([Resp(200, {"data": {"id": "77"}}), Resp(201, {"data": {"id": "100"}}), Resp(201, {"data": {"id": "101"}})]):
            out = x_publish.publish_run("20261215_120000")
        self.assertEqual(len(self.calls), 3)
        upload, post, reply = self.calls
        self.assertTrue(upload[0].endswith("/2/media/upload"))
        self.assertEqual(upload[1]["data"], {"media_category": "tweet_image"})
        self.assertEqual(post[1]["json"], {"text": "Dish caught the burn.", "media": {"media_ids": ["77"]}})
        self.assertEqual(reply[1]["json"], {"text": "https://planethack.space/p/AbC1234", "reply": {"in_reply_to_tweet_id": "100"}})
        self.assertEqual(out["x_post_id"], "100")
        self.assertEqual(out["x_reply_id"], "101")
        self.assertFalse(out["reply_failed"])

    def test_a_refused_post_is_raised_once_and_never_retried(self) -> None:
        with self._requests([Resp(200, {"data": {"id": "77"}}), Resp(403, text="duplicate content")]):
            with self.assertRaises(RuntimeError) as cm:
                x_publish.publish_run("20261215_120000")
        self.assertIn("403", str(cm.exception))
        self.assertEqual(len(self.calls), 2)
        self.assertNotIn("x_post_id", self.meta)

    def test_a_posted_run_is_never_posted_again(self) -> None:
        self.meta.update(x_post_id="100", x_reply_id="101", x_force_repost=True)
        with self._requests([]):
            out = x_publish.publish_run("20261215_120000")
        self.assertTrue(out["already_posted"])
        self.assertEqual(self.calls, [])

    def test_a_failed_reply_is_kept_and_repaired_once(self) -> None:
        with self._requests([Resp(200, {"data": {"id": "77"}}), Resp(201, {"data": {"id": "100"}}), Resp(429, text="slow down")]):
            out = x_publish.publish_run("20261215_120000")
        self.assertTrue(out["reply_failed"])
        self.assertEqual(len(self.calls), 3)
        with self._requests([Resp(201, {"data": {"id": "101"}})]):
            fixed = x_publish.reply_to_existing("20261215_120000")
        self.assertEqual(fixed["x_reply_id"], "101")
        with self._requests([]):
            again = x_publish.reply_to_existing("20261215_120000")
        self.assertEqual(again["x_reply_id"], "101")
        self.assertEqual(len(self.calls), 4)


class SealedKeys(unittest.TestCase):
    def test_credentials_directory_wins_and_missing_is_empty(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            Path(d, "X_API_KEY").write_text("from-unit\n")
            with mock.patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": d}), \
                 mock.patch.object(config, "CREDSTORE", Path(d) / "none"):
                self.assertEqual(config.read_sealed("X_API_KEY"), "from-unit")
                self.assertEqual(config.read_sealed("X_CLIENT_ID"), "")


if __name__ == "__main__":
    unittest.main()
