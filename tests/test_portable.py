"""A downloaded game must work in a fresh folder without its owner's machine or login."""

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_round_trip import exercise, make_film, prepare, read, walkthrough

from tagging import LEGACY_VERSION, film, portable
from tagging.record import Game
from tagging.rows import encode


class PrivateGame(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name)
        self.new = self.base / "another device"
        self.file = self.base / "download.solstice"

    def test_offline_then_new_question(self):
        original = walkthrough(self.base)
        before = read(original, "tagged-run.json")
        source = self.base / "PRIVATE-FILE-PATH.mkv"
        with Game(original) as saved:
            attributions = saved.changes("h")
            self.assertTrue(attributions)
            self.assertTrue(saved.usage()["tokens_reported"])
        replay = ("team.A", "sharedPressure", "--replays")
        watch = json.loads(exercise("explain", original, *replay))
        shutil.copyfile(original / "results" / portable.FILENAME, self.file)
        packet = self.file.read_bytes()
        watch["recordVersion"] = hashlib.sha256(packet.split(b"\n", 1)[1]).hexdigest()
        for key in (
            b"PRIVATE-FILE-PATH",
            b'"path":',
            b'"tokens":',
            b'"limits":',
            b'"totalTokens":',
            b'"source_key":',
            b'"share_lessons":',
            b'"preflight":',
        ):
            self.assertNotIn(key, packet)
        shutil.rmtree(original)
        with (
            patch("tagging.film.probe", side_effect=AssertionError("read film")),
            patch("tagging.codex.connection", side_effect=AssertionError("opened Codex")),
        ):
            self.assertEqual(watch, json.loads(exercise("explain", self.file, *replay)))
            self.assertTrue(json.loads(exercise("status", self.file))["done"])
            exercise("restore", self.file, self.new)
            with Game(self.new) as restored:
                self.assertEqual(attributions, restored.changes("h"))
                self.assertNotIn("path", restored.config)
            exercise(
                "export",
                self.new,
                "--game-id",
                "other",
                "--run-id",
                "target",
                "--team-ids",
                "red",
                "gold",
            )
            self.assertEqual(packet, (self.new / "results" / portable.FILENAME).read_bytes())
            exercise("export", self.new)
            self.assertEqual(before, read(self.new, "tagged-run.json"))
            self.assertEqual(packet, (self.new / "results" / portable.FILENAME).read_bytes())
            with self.assertRaisesRegex(ValueError, "Attach the original"):
                exercise("revisit", self.new, "How did they react?")
            wrong = self.base / "wrong.mkv"
            wrong.write_bytes(b"similar name, other match")
            with self.assertRaisesRegex(ValueError, "does not match"):
                exercise("attach", self.new, wrong)
        moved = source.rename(self.base / "a different name.mkv")
        exercise("attach", self.new, moved)
        exercise("export", self.new)
        self.assertEqual(packet, (self.new / "results" / portable.FILENAME).read_bytes())
        question = "PRIVATE — réaction des deux défenseurs?"
        exercise("revisit", self.new, question, "--new-reads")
        later = self.new / "results" / portable.FILENAME
        self.assertIn(question, later.read_text())
        self.assertNotIn(moved.name, later.read_text())
        self.assertNotIn(
            question, json.dumps(read(self.new, "tagged-run.json"), ensure_ascii=False)
        )
        answer = json.loads(exercise("explain", later, "team.B", "read.guard_response"))
        self.assertEqual(question, answer["sources"]["4"]["question"])
        self.assertEqual("h", answer["evidence"][0]["fields"]["phase"])
        attack = json.loads(exercise("trace", later, "h"))
        self.assertNotEqual(attack["recordVersion"], watch["recordVersion"])
        self.assertEqual(attack["recordVersion"], answer["recordVersion"])
        self.assertEqual(attack["film"]["sha256"], hashlib.sha256(moved.read_bytes()).hexdigest())
        self.assertEqual(attack["film"]["youtubeId"], before["film"]["youtubeId"])
        self.assertEqual(attack["film"]["youtubeOffsetSec"], before["film"]["youtubeOffsetSec"])
        guard = next(link for link in attack["links"] if link["id"] == "guard1")
        self.assertEqual(
            ("from", "phase", "guard_response"),
            (guard["direction"], guard["relation"], guard["topic"]),
        )
        detail = json.loads(exercise("trace", later, "guard1"))
        self.assertEqual("h", detail["links"][0]["id"])
        self.assertEqual(guard["replay"], detail["history"][0]["replay"])
        self.assertEqual(question, detail["history"][0]["source"]["question"])
        self.assertEqual("Check both defenders", detail["views"]["v4"]["reason"])
        self.assertEqual([15.5, 19.5], detail["links"][0]["replay"]["youtubeWatch"])
        self.assertEqual(packet, self.file.read_bytes())
        self.assertEqual(watch, json.loads(exercise("explain", self.file, *replay)))

    def test_legacy_quadball_audio_only_and_omitted_intermission(self):
        original = self.base / "first"
        source = make_film(self.base)
        prepare(original, source, "--omit", 2, 3)
        with Game(original) as saved:
            cfg = dict(saved.config, version=LEGACY_VERSION)
        for key in ("sport", "sport_hash", "sport_adapter", "journal_version"):
            del cfg[key]
        with Game(self.base, cfg) as game:
            game.write("frame_limit", 40)
            _, view = film.read(source, cfg["media"], start=1, end=2, fps=0, width=128, audio=True)
            game.view(view)
            self.file.write_text(portable.contents(game))
        exercise("restore", self.file, self.new)
        with Game(self.new) as copy:
            self.assertEqual(copy.sport.id, "quadball")
            self.assertEqual(copy.assigned, [[0.5, 2], [3, 4.5]])
            self.assertEqual(copy.frame_limit, 40)
            self.assertEqual(copy.views["v1"]["frame_times"], [])
            self.assertGreater(copy.views["v1"]["audio_seconds"], 0)
            self.assertEqual(copy.surveyed, [])
            self.assertEqual(portable.contents(copy), self.file.read_text())

    def test_earlier_journal_missing_kit_and_render_settings(self):
        original = self.base / "first"
        source = make_film(self.base)
        prepare(original, source)
        with Game(original) as saved:
            cfg = dict(saved.config, version=LEGACY_VERSION)
        for key in ("sport", "sport_hash", "sport_adapter", "journal_version"):
            del cfg[key]
        del cfg["teams"][0]["kit"]
        with Game(self.base, cfg) as game:
            _, view = film.read(source, cfg["media"], start=1, end=2, fps=1, width=128, audio=True)
            del view["fps"], view["size"]
            game.view(view)
            self.file.write_text(portable.contents(game))
        with portable.open_record(self.file) as (game, _):
            self.assertIsNone(game.config["teams"][0]["kit"])
            self.assertEqual(game.views["v1"]["frame_times"], view["frame_times"])
            self.assertNotIn("fps", game.views["v1"])
            self.assertNotIn("size", game.views["v1"])
            self.assertEqual(portable.contents(game), self.file.read_text())

    def test_export_fails_before_replacing_a_good_copy_and_missing_paths_are_explicit(self):
        original = self.base / "first"
        prepare(original, make_film(self.base))
        exercise("export", original)
        good = original / "results" / portable.FILENAME
        before = good.read_bytes()
        with Game(original) as game:
            config = dict(game.config)
            del config["questions"]
            with game.db:
                game.db.execute(
                    "UPDATE journal SET data=? WHERE event='prepare'", (encode(config),)
                )
        with self.assertRaisesRegex(ValueError, "Incomplete private record"):
            exercise("export", original)
        self.assertEqual(before, good.read_bytes())
        with self.assertRaisesRegex(ValueError, "existing game folder"):
            exercise("status", self.base / "missing")
        self.assertFalse((self.base / "missing").exists())

    def test_interrupted_run_continues_on_another_device(self):
        source = make_film(self.base)
        original = self.base / "first"
        prepare(original, source)
        with self.assertRaisesRegex(RuntimeError, "Codex stopped"):
            exercise("run", original)
        record = original / "results" / portable.FILENAME
        self.assertEqual(1.5, json.loads(exercise("status", record))["through"])
        with self.assertRaisesRegex(ValueError, "does not match"):
            exercise("restore", record, self.new, "--film", record)
        self.assertFalse((self.new / "game.sqlite3").exists())
        exercise("restore", record, self.new, "--film", source)
        with self.assertRaisesRegex(ValueError, "new or empty"):
            exercise("restore", record, self.new)
        exercise("resume", self.new)
        self.assertTrue(json.loads(exercise("status", self.new))["done"])
        self.assertEqual(1.5, json.loads(exercise("status", record))["through"])

    def test_corruption_and_forged_local_inputs_leave_no_journal(self):
        original = self.base / "first"
        prepare(original, make_film(self.base))
        with Game(original) as game:
            header, raw = portable.contents(game).split("\n", 1)
        self.file.write_text(header + "\n" + raw.replace("Maple", "Changed"))
        with self.assertRaisesRegex(ValueError, "intact"):
            exercise("restore", self.file, self.new)
        for event, patch_data in (
            ("prepare", {"path": "/some/local/movie"}),
            ("prepare", {"share_lessons": True}),
            ("prepare", {"sport_hash": "0" * 64}),
            ("prepare", {"chapter": False}),
            ("prepare", {"frames": -1}),
            ("recording", "/some/local/movie"),
            ("usage", {"tokens": 123}),
            ("begin", {"limits": "account details"}),
            ("save", {"through": 1, "remove": [], "edits": [], "summary": "", "attempt": 9}),
            ("end", {"status": "ok"}),
        ):
            with self.subTest(event=event, data=patch_data):
                stamp, _, setup = json.loads(raw)
                if event == "prepare":
                    body = encode([stamp, event, {**setup, **patch_data}]) + "\n"
                else:
                    body = raw + encode([stamp, event, patch_data]) + "\n"
                meta = dict(json.loads(header), sha256=hashlib.sha256(body.encode()).hexdigest())
                self.file.write_text(encode(meta) + "\n" + body)
                with self.assertRaises(ValueError):
                    exercise("restore", self.file, self.new)
                self.assertFalse((self.new / "game.sqlite3").exists())
        self.file.write_bytes(b"SQLite format 3\0")
        with self.assertRaises(ValueError):
            exercise("restore", self.file, self.new)

    def test_external_profile_and_local_lesson_survive_without_the_definition_folder(self):
        original = self.base / "first"
        definition = Path(__file__).resolve().parents[1] / "examples" / "table-tennis"
        profile = self.base / "custom"
        shutil.copytree(definition, profile)
        prepare(original, make_film(self.base), "--sport", profile)
        exercise("learn", original, "serve", "PRIVATE contact cue")
        record = original / "results" / portable.FILENAME
        shutil.rmtree(profile)
        exercise("restore", record, self.new)
        exercise("export", self.new)
        self.assertEqual(read(original, "stats.json"), read(self.new, "stats.json"))
        self.assertEqual(read(original, "experience.json"), read(self.new, "experience.json"))
        self.assertIn("PRIVATE contact cue", (self.new / "results" / portable.FILENAME).read_text())
