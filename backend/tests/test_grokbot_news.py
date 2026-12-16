"""The Grok queue is the only news. A file is used after the image, and the skin prompt stays the picture."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import grokbot_news, styles  # noqa: E402


def _file(name: str, **overrides) -> str:
    data = {
        "id": name[:-5],
        "headline": "The FAA licensed Starship Flight 16 for Sunday.",
        "caption": (
            "The FAA licensed Starship Flight 16 for as soon as Sunday, Dec 20.\n\n"
            "Plate inbound. Dish open. Data Space on the Starlink link. Not done.\n\n"
            "Delivered. Plate on the glass."
        ),
        "art_direction": "Neon Tron shredded cyan flood marker zzqq.",
        "plate_type": "data-space",
        "sources": [
            {
                "title": "FAA license",
                "url": "https://example.com/faa",
                "source": "FAA",
            }
        ],
        "written_at": "2026-12-16T15:00:00Z",
    }
    data.update(overrides)
    return json.dumps(data)


class QueueFile(unittest.TestCase):
    def test_the_poem_is_stripped_and_the_plate_type_is_required(self) -> None:
        name = "20261216-1500-flight-16.json"
        post = grokbot_news.parse_queue_file(name, _file(name))
        assert post is not None
        self.assertEqual(post.plate_type, "data-space")
        self.assertIn("Sunday, Dec 20", post.caption)
        self.assertNotIn("Plate inbound", post.caption)
        self.assertNotIn("Delivered", post.caption)
        self.assertIsNone(grokbot_news.parse_queue_file(name, _file(name, plate_type="")))
        self.assertIsNone(grokbot_news.parse_queue_file(name, _file(name, sources=[])))
        self.assertIsNone(grokbot_news.parse_queue_file(name, _file(name, id="other-id")))

    def test_art_direction_does_not_enter_the_imagine_prompt(self) -> None:
        style = styles.get_style("data-space")
        headline = "The FAA licensed Starship Flight 16 for Sunday."
        prompt = styles.build_imagine_prompt(
            "Neon Tron shredded cyan flood marker zzqq.",
            style,
            headline,
        )
        seed = str(style.get("prompt_seed") or "")
        self.assertTrue(prompt.startswith(seed))
        self.assertIn("Starship is in this picture.", prompt)
        self.assertNotIn("zzqq", prompt)
        self.assertNotIn("shredded", prompt.lower())

    def test_a_file_is_not_used_until_mark_done_and_a_read_error_is_not_invalid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "queue"
            folder.mkdir()
            name = "20261216-1500-flight-16.json"
            (folder / name).write_text(_file(name), encoding="utf-8")
            ledger = Path(tmp) / "ledger.json"
            env = {
                "GROKBOT_QUEUE_DIR": str(folder),
                "GROKBOT_LEDGER_PATH": str(ledger),
            }
            with mock.patch.dict(os.environ, env, clear=False):
                post = asyncio.run(grokbot_news.next_post("data-space"))
                assert post is not None
                self.assertEqual(grokbot_news.processed_ids(), set())
                self.assertIsNone(asyncio.run(grokbot_news.next_post("rootkit-city")))
                grokbot_news.mark_done(post.id, "run-1")
                self.assertIsNone(asyncio.run(grokbot_news.next_post("data-space")))
                again = grokbot_news.load_ledger()["ids"][post.id]
                self.assertEqual(again["status"], "complete")
                self.assertEqual(again["run_id"], "run-1")

                with mock.patch.object(
                    grokbot_news, "read_queue_file", side_effect=OSError("down")
                ):
                    # The file is already complete, so it is not read.
                    self.assertIsNone(asyncio.run(grokbot_news.next_post("data-space")))

                (folder / "20261216-1600-syria.json").write_text(
                    _file(
                        "20261216-1600-syria.json",
                        headline="Syria licensed Starlink for four years.",
                        caption="Syria licensed Starlink for four years, businesses first.",
                        plate_type="planet-core",
                    ),
                    encoding="utf-8",
                )
                with mock.patch.object(
                    grokbot_news, "read_queue_file", side_effect=OSError("down")
                ):
                    with self.assertRaises(OSError):
                        asyncio.run(grokbot_news.next_post("planet-core"))
                self.assertNotIn("20261216-1600-syria", grokbot_news.processed_ids())


if __name__ == "__main__":
    unittest.main()
