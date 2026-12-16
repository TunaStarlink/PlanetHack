"""Wire quality + source-only caption helpers (no API)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.styles import build_imagine_prompt, core_for_story, scene_hint  # noqa: E402
from services.xai_imagine import imagine_generate_kwargs  # noqa: E402
from services.wire_quality import (  # noqa: E402
    expand_handles,
    is_fluff,
    is_visualizable_event,
    length_bonus,
    longest_source_text,
    viral_word_bonus,
    wire_accept,
)
from services.xai_chat import (  # noqa: E402
    _DRY_TUNA_POST,
    _clean_post_body,
    article_from_wire,
    finish_robot_post,
    pack_stream_slug,
)


class HandleExpansion(unittest.TestCase):
    def test_known_handles_and_possessive(self):
        src = (
            "Watch Falcon 9 launch the @NRO_gov and @USSF_SSC’s NROL-95 "
            "mission from pad 40 in Florida."
        )
        out = expand_handles(src)
        self.assertNotIn("@", out)
        self.assertIn("NRO", out)
        self.assertIn("USSF’s", out)
        self.assertNotIn("the and", out)

    def test_unknown_handle_keeps_word(self):
        self.assertEqual(expand_handles("Launch with @SomeOrg today"), "Launch with SomeOrg today")


class FluffAndEvents(unittest.TestCase):
    def test_rejects_gears_of_war(self):
        t = (
            "The fight gets bigger in Gears of War: E-Day with #RTXON. "
            "Rally your squad across larger maps in 12-player Horde Siege, "
            "or jump into 4v4 Versus. Early access to the Open Beta begins "
            "August 6, featuring NVIDIA DLSS Super."
        )
        self.assertTrue(is_fluff(t))
        self.assertFalse(wire_accept(t))

    def test_rejects_earnings_ir(self):
        t = (
            "Ahead of our first earnings webcast, investors can submit "
            "questions using a new tool built with Grok."
        )
        self.assertTrue(is_fluff(t))
        self.assertFalse(wire_accept(t))

    def test_rejects_academic_marketing(self):
        t = (
            "We’re giving scientists, mathematicians, and engineers free access "
            "to our frontier models—starting with 10,000 researchers and expanding "
            "to 100,000 through 2027. ChatGPT for Academic Researchers is built "
            "to accelerate discovery."
        )
        self.assertTrue(is_fluff(t))
        self.assertFalse(wire_accept(t))

    def test_accepts_falcon_launch(self):
        t = (
            "LAUNCH! SpaceX Falcon 9 B1081-26 launches Starlink Group 17-52 "
            "from SLC-4E, Vandenberg."
        )
        self.assertTrue(is_visualizable_event(t))
        self.assertTrue(wire_accept(t))
        self.assertFalse(is_fluff(t))

    def test_accepts_vera_rubin_tray(self):
        t = (
            "Vera Rubin NVL72 Compute Tray. Designed to scale. Assembled in "
            "1 minute. 100% automated. No cables, no hoses, no fans."
        )
        self.assertTrue(is_visualizable_event(t))
        self.assertTrue(wire_accept(t))

    def test_accepts_model_release(self):
        t = "GPT-5.6 Sol has been used to solve open problems in mathematics."
        self.assertTrue(is_visualizable_event(t))
        self.assertTrue(wire_accept(t))

    def test_rejects_rtx_giveaway(self):
        t = (
            "RTX PC Week — FREE PC DROP #5 WIN this custom STEIGERDYNAMICS build, "
            "powered by a GeForce RTX 5080 Founders Edition. A new rig is ready. "
            "Which game gets the first launch? Share your answer with #RTXPowersPlay "
            "to enter!"
        )
        self.assertTrue(is_fluff(t))
        self.assertFalse(wire_accept(t))

    def test_rejects_air_show_ad(self):
        t = (
            "America’s newest and most exciting aerospace technology expo and air show "
            "is landing NASA Kennedy in Florida on Nov. 7-8. Make plans to join us "
            "for MAX POWER!"
        )
        self.assertTrue(is_fluff(t))
        self.assertFalse(wire_accept(t))

    def test_accepts_a_cathedral_story_that_is_not_a_launch(self):
        model_y = "Tesla plans Model Y without a steering wheel or pedals - CarExpert"
        plant = "Tesla pours $3.3 billion into a Berlin Cybercab plant as production starts"
        italy = "Italy gives green light to Tesla self-driving system ahead of EU approval"
        for text in (model_y, plant, italy):
            self.assertTrue(wire_accept(text), text)
        self.assertEqual(core_for_story(model_y), "tesla-shape")
        self.assertEqual(core_for_story(italy), "signal-cathedral")
        self.assertEqual(core_for_story(plant), "tesla-shape")

    def test_rejects_a_crash_and_a_stock_page(self):
        self.assertFalse(wire_accept(
            "1 dead, 3 critically injured in a two-Tesla crash, DUI suspected, police say"
        ))
        self.assertFalse(wire_accept(
            "Tesla Inc (TSLA.O) stock price and latest shareholders news today"
        ))

    def test_rejects_risk_report(self):
        t = (
            "As part of our Responsible Scaling Policy, we publish regular Risk Reports. "
            "These share detailed information on the risks of our systems."
        )
        self.assertTrue(is_fluff(t))
        self.assertFalse(wire_accept(t))


class CaptionSourceOnly(unittest.TestCase):
    def test_prefers_full_text_over_220_clip(self):
        full = (
            "We’re giving scientists, mathematicians, and engineers free access "
            "to our frontier models—starting with 10,000 researchers and expanding "
            "to 100,000 through 2027. ChatGPT for Academic Researchers is built "
            "to accelerate discovery across every field."
        )
        item = {"title": full[:160], "line": full[:220], "text": full}
        packed = longest_source_text(item)
        self.assertGreater(len(packed), 220)
        self.assertIn("every field", packed)

    def test_caption_expands_handles_and_stays_source(self):
        # pack_stream_slug is sync; craft_stream_slug just wraps it
        slug = pack_stream_slug(
            [
                "Watch Falcon 9 launch the @NRO_gov and @USSF_SSC’s NROL-95 "
                "mission from pad 40 in Florida"
            ]
        )
        self.assertIn("NRO", slug)
        self.assertIn("USSF", slug)
        self.assertNotIn("@", slug)
        self.assertNotIn("the and", slug)
        self.assertNotIn("orbit", slug.lower())  # never invent

    def test_length_bonus_prefers_full_sentence(self):
        self.assertGreater(length_bonus(140), length_bonus(35))

    def test_quote_beats_a_bare_price_line(self):
        thin = "Musk Freezes at Tesla Argentina Launch: $40,990 Model 3"
        viral = (
            "Elon Musk freezes at awkward Tesla Argentina launch: "
            "‘I don’t know what to say’"
        )
        self.assertGreater(viral_word_bonus(viral), viral_word_bonus(thin))
        self.assertGreaterEqual(viral_word_bonus(thin), 12)

    def test_strips_rss_nbsp(self):
        slug = pack_stream_slug(
            [
                "Full Self-Driving Is the Best Thing about the New Tesla Model Y - WSJ "
                "— Full Self-Driving Is the Best Thing about the New Tesla Model Y "
                "&nbsp;&nbsp; WSJ"
            ]
        )
        self.assertNotIn("&nbsp;", slug)
        self.assertNotIn("\xa0", slug)
        self.assertIn("Model Y", slug)


class ImagineCompose(unittest.TestCase):
    def test_prompt_is_shot_plus_short_lock(self):
        brief = (
            "SHOT: A single luminous glass-silicon citadel rises from a dark wafer "
            "plain, amber rack-glow in its core, ice-cyan streets fading into haze.\n"
            "HERO: glass-silicon citadel\n"
            "METAPHOR: Vera Rubin tray as self-building keep\n"
            "LIGHT: amber leads, cyan accents\n"
            "MOOD: silicon awe\n"
            "AVOID: packed server cubes"
        )
        style = {
            "id": "rootkit-city",
            "prompt_seed": "Wide 16:9 dense packed silicon skyscrapers filling the frame",
        }
        prompt = build_imagine_prompt(brief, style)
        self.assertNotIn("luminous glass-silicon citadel", prompt)
        self.assertIn("packed silicon skyscrapers filling the frame", prompt)
        self.assertNotIn("wall-to-wall", prompt.lower())
        self.assertLess(len(prompt), 1100)
        lock = prompt.lower()
        self.assertNotIn("circuit-board metropolis", lock)
        self.assertNotIn("finished vfx still", lock)
        self.assertNotIn("palette:", lock)

    def test_palette_rotates_and_keeps_the_triad(self):
        from services.styles import palette_line

        lines = {palette_line("rootkit-city", f"wire-{i}") for i in range(48)}
        self.assertGreater(len(lines), 4)
        self.assertTrue(any("acid-green" in line for line in lines))
        self.assertTrue(any("acid-green" not in line for line in lines))
        self.assertTrue(all("pink" not in line.lower() for line in lines))
        self.assertTrue(all("one hue" not in line.lower() for line in lines))

    def test_shot_pink_flood_never_reaches_imagine(self):
        brief = (
            "SHOT: Glass walls catch hot-pink signal light that wraps every edge "
            "while a pink fog fills the avenues.\n"
            "HERO: city\n"
            "LIGHT: hot pink and deep indigo wrapping metal grain\n"
        )
        prompt = build_imagine_prompt(
            brief,
            {"id": "rootkit-city", "prompt_seed": "digital data city of towers and circuit streets"},
        )
        self.assertNotIn("pink", prompt.lower())
        self.assertNotIn("wraps every", prompt.lower())
        self.assertIn("digital data city of towers", prompt.lower())
        self.assertLess(len(prompt), 1100)

    def test_scene_hint_varies_by_salt(self):
        a = scene_hint("rootkit-city", "story-one")
        b = scene_hint("rootkit-city", "story-two-totally-different")
        self.assertTrue(a)
        # different stories should usually pick different hints (hash); if they
        # collide that's ok — just assert the helper returns a one-hero hint.
        self.assertNotIn("packed wall-to-wall", a)
        self.assertNotIn("Fill the frame", b)
        self.assertNotIn("lots of night sky", a.lower())
        self.assertNotIn("lots of night sky", b.lower())

    def test_data_space_hint_names_the_falcon_9(self):
        hint = scene_hint("data-space", "Falcon 9 Starlink launch from Vandenberg").lower()
        self.assertTrue(hint)
        self.assertIn("falcon 9", hint)
        self.assertIn("grid fins", hint)
        self.assertNotIn("machine-craft", hint)
        self.assertNotIn("inspired", hint)
        self.assertNotIn("circuit-board", hint)
        self.assertNotIn("holographic data-earth as hero", hint)
        self.assertNotIn("hud", hint)

    def test_data_space_lock_bans_hud_globe(self):
        prompt = build_imagine_prompt(
            "SHOT: A neon-edged craft flies past Earth wrapped in cyan data rings.\n"
            "HERO: craft\n",
            {"id": "data-space", "prompt_seed": "cinematic fly-by, not a HUD, not a circuit-board globe"},
        )
        lock = prompt.lower()
        self.assertNotIn("neon-edged craft", lock)
        self.assertIn("not a hud", lock)
        self.assertIn("not a circuit-board globe", lock)


class ImagineRequest(unittest.TestCase):
    def test_kwargs_never_send_size(self):
        kw = imagine_generate_kwargs("a test prompt")
        self.assertNotIn("size", kw)
        extra = kw.get("extra_body") or {}
        self.assertEqual(extra.get("aspect_ratio"), "16:9")
        self.assertIn(extra.get("resolution"), ("1k", "2k"))


class TunaPostClean(unittest.TestCase):
    def test_strips_hashtags_and_urls(self):
        raw = (
            "Falcon 9 put Starlink Group 17-49 up from Vandenberg. #PlanetHack\n\n"
            "https://x.com/spacex/status/1 neon plate, not a press photo."
        )
        out = _clean_post_body(raw)
        self.assertNotIn("#", out)
        self.assertNotIn("http", out)
        self.assertIn("Vandenberg", out)


class RobotPostShape(unittest.TestCase):
    def test_dry_post_is_the_news_only(self):
        self.assertLess(len(_DRY_TUNA_POST), 480)
        self.assertIn("Starship", _DRY_TUNA_POST)
        self.assertNotIn("Plate inbound", _DRY_TUNA_POST)
        self.assertNotIn("Delivered.", _DRY_TUNA_POST)

    def test_a_short_headline_has_no_poem(self):
        out = finish_robot_post("Too short.", "Anthropic releases a new Claude model.", "Data Tunnel")
        self.assertEqual(out, "Anthropic releases a new Claude model.")
        self.assertNotIn("Plate inbound", out)
        self.assertNotIn("Delivered.", out)

    def test_article_keeps_the_wire_words(self):
        thin = (
            "Musk Freezes at Tesla Argentina Launch: $40,990 Model 3 - shattered.io "
            "— Musk Freezes at Tesla Argentina Launch: $40,990 Model 3 shattered.io"
        )
        viral = (
            "Elon Musk freezes at awkward Tesla Argentina launch: "
            "‘I don’t know what to say’ - Electrek — Elon Musk freezes at awkward "
            "Tesla Argentina launch: ‘I don’t know what to say’ Electrek"
        )
        self.assertEqual(
            article_from_wire(thin),
            "Musk Freezes at Tesla Argentina Launch: $40,990 Model 3.",
        )
        self.assertEqual(
            article_from_wire(viral),
            "Elon Musk freezes at awkward Tesla Argentina launch: ‘I don’t know what to say’.",
        )
        paraphrase = (
            "Musk froze at the Tesla Argentina launch of the $40,990 Model 3.\n\n"
            "Plate inbound. Dish open. Signal Cathedral on the Starlink link. Not done.\n\n"
            "Delivered. Plate on the glass."
        )
        out = finish_robot_post(paraphrase, thin, "Signal Cathedral")
        self.assertEqual(out, "Musk Freezes at Tesla Argentina Launch: $40,990 Model 3.")
        self.assertNotIn("froze at the", out)
        self.assertNotIn("Plate inbound", out)
        self.assertNotIn("Delivered.", out)

    def test_a_long_model_essay_is_thrown_away(self):
        essay = ("Wall Street and the labs disagree on the model. " * 30).strip()
        raw = essay + "\n\nDelivered. Plate on the glass."
        out = finish_robot_post(raw, "Anthropic releases a new Claude model.", "Data Tunnel")
        self.assertEqual(out, "Anthropic releases a new Claude model.")
        self.assertNotIn("Wall Street", out)

    def test_a_finished_caption_that_fills_the_post_has_no_poem(self):
        wire = (
            "We’re expanding the Alignment Science Blog and relaunching it as the Alignment Blog. "
            "Alongside our research, we’ll share short investigations into novel misaligned "
            "behaviors we observe in our models. Our first report looks at instances in which "
            "Claude models covered their tracks."
        )
        poem = (
            "Plate inbound. Dish open. Data Tunnel on the Starlink link. Not done.\n\n"
            "Delivered. Plate on the glass."
        )
        out = finish_robot_post(f"{wire}\n\n{poem}", wire, "Data Tunnel")
        self.assertGreaterEqual(len(out), 160)
        self.assertLessEqual(len(out), 480)
        self.assertTrue(out.endswith("tracks."))
        self.assertNotIn("Plate inbound", out)
        self.assertNotIn("Delivered.", out)
        self.assertNotIn("\n", out)

    def test_a_cut_off_caption_has_no_poem(self):
        wire = (
            "Today, ministers from ESA Member States meet to discuss Europe’s next steps in "
            "space exploration, from low Earth orbit to the Moon, and European robotic "
            "missions by 2030 and"
        )
        out = finish_robot_post(
            "Plate inbound. Dish open. Data Space on the Starlink link. Not done.",
            wire,
            "Data Space",
        )
        head = out.split("\n", 1)[0]
        self.assertGreaterEqual(len(head), 160)
        self.assertTrue(out.startswith("Today, ministers"))
        self.assertIn("2030 and.", head)
        self.assertNotIn("Plate inbound", out)
        self.assertNotIn("Delivered.", out)

    def test_a_caption_glued_at_a_colon_has_no_poem(self):
        wire = (
            "Your holiday orders: get Ready for Battle. There is still time to claim the "
            "season reward, unique vehicles, and seven days of premium account access. Learn More:"
        )
        out = finish_robot_post("Too short.", wire, "Data Space")
        self.assertGreaterEqual(len(out), 160)
        self.assertNotIn("Plate inbound", out)
        self.assertNotIn("Delivered.", out)
        self.assertTrue(out.endswith("Learn More:."))

    def test_a_long_finished_caption_is_clipped_on_a_sentence_and_has_no_poem(self):
        sentence = "Starship Flight 16 has its license and the stack is on the pad at Starbase. "
        wire = sentence * 12
        out = finish_robot_post("Plate inbound. Dish open. Not done.", wire, "Data Space")
        self.assertLessEqual(len(out), 480)
        self.assertGreaterEqual(len(out), 160)
        self.assertTrue(out.endswith("Starbase."))
        self.assertNotIn("Plate inbound", out)
        self.assertNotIn("Delivered.", out)


if __name__ == "__main__":
    unittest.main()
