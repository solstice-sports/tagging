"""Exercise the real host, media and CLI. The app-server peer is entirely scripted."""

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tagging import analyst, codex, film
from tagging.__main__ import main, parse_args
from tagging.record import Game, exclusive

SCRIPTED = Path(__file__).resolve().with_name("scripted_host.py")


def exercise(*args, mode="fixture"):
    with (
        patch.object(sys, "argv", ["tagging", *map(str, args)]),
        patch.object(
            codex, "command", return_value=[sys.executable, "-I", "-B", str(SCRIPTED), mode]
        ),
        contextlib.redirect_stdout(io.StringIO()) as log,
    ):
        mask = os.umask(0o077)
        try:
            main()
        finally:
            os.umask(mask)
        return log.getvalue()


def make_film(folder, sound=True, *, seconds=5):
    source = folder / ("PRIVATE-FILE-PATH.mkv" if sound else "silent.mkv")
    audio = ["-f", "lavfi", "-i", "sine=frequency=440", "-c:a", "pcm_s16le"] if sound else []
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=192x108:rate=12",
            *audio,
            "-t",
            str(seconds),
            "-c:v",
            "ffv1",
            "-flags:v",
            "+bitexact",
            "-fflags",
            "+bitexact",
            str(source),
        ],
        check=True,
    )
    return source


def prepare(folder, source, *extra):
    return exercise(
        "prepare",
        folder,
        source,
        "--a",
        "Maple",
        "--b",
        "Birch",
        "--chapter",
        2,
        "--start",
        "0:00.5",
        "--end",
        "4.5",
        *extra,
    )


def read(folder, name):
    return json.loads((folder / "results" / name).read_text(encoding="utf-8"))


def walkthrough(folder):
    source = make_film(folder)
    game = folder / "game"
    prepare(game, source, "--youtube-id", "fictional01", "--offset", "15", "--rules", "mlq")
    try:
        exercise("run", game)
    except RuntimeError as exc:
        if "Codex stopped" not in str(exc):
            raise
    else:
        raise AssertionError("The scripted interruption did not occur.")
    saved = read(game, "record.json")
    assert saved["progress"]["through"] == 1.5
    assert read(game, "tagged-run.json")["run"]["completeness"] == "partial"
    exercise("resume", game, "--one-chapter")
    assert read(game, "record.json")["progress"]["through"] == 2.5
    exercise("resume", game)
    assert read(game, "record.json")["progress"]["through"] == 4.5
    return game


class Walk(unittest.TestCase):
    def test_followup_flags_can_come_before_or_after_the_question(self):
        question = "Where did both defenders move?"
        options = ["--new-reads", "--frames", "500"]
        for args in (
            [*options, "game", question],
            ["game", *options, question],
            ["game", question, *options],
        ):
            request = parse_args(["revisit", *args])
            self.assertEqual("revisit", request.action)
            self.assertTrue(request.new_reads)
            self.assertEqual(500, request.frames)
            self.assertEqual(question, request.focus)
        info = parse_args(["explain", "game", "team.B", "--replays", "sharedPressure"])
        self.assertEqual("sharedPressure", info.metric)
        self.assertTrue(info.replays)
        self.assertIsNone(parse_args(["explain", "game", "team.B", "--replays"]).metric)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.job = self.folder / "game"

    def test_new_read_from_a_saved_stat_and_replay_the_new_question(self):
        job = walkthrough(self.folder)
        before = read(job, "record.json")
        query = "PRIVATE question about defenders."
        exercise("revisit", job, "--new-reads", query)
        after = read(job, "record.json")
        self.assertEqual(before["rows"], after["rows"][:-1])
        self.assertEqual("guard1", after["rows"][-1]["id"])
        self.assertEqual(4, after["origins"]["guard1"]["attempt"])
        upload = read(job, "tagged-run.json")
        self.assertNotIn("PRIVATE", json.dumps(upload))
        facts = {r["id"]: r for r in upload["facts"]}
        cell = next(
            c
            for c in upload["cells"]
            if c["metricId"] == "astra.teams.sharedPressure" and c["rowId"] == "team.A"
        )
        hit = next(c for c in cell["contributions"] if c["role"] == "numerator")
        (phase,) = hit["evidence"]["factIds"]
        cues = {v["key"]: v["value"] for v in facts[phase]["attributes"]}
        self.assertEqual(("step", "goal"), (cues["beater_reply"], cues["phase_end"]))
        guard = facts["guard1"]
        self.assertEqual([{"relation": "phase", "factId": phase}], guard["links"])
        self.assertEqual(max(cues["b_at"], cues["q_at"]), guard["time"]["filmSec"])
        self.assertNotEqual(facts[phase]["teamId"], guard["teamId"])
        detail = json.loads(exercise("explain", job, "team.B", "read.guard_response"))
        self.assertEqual(query, detail["sources"]["4"]["question"])
        self.assertEqual(["v4"], detail["evidence"][0]["views"])
        short = json.loads(exercise("explain", job, "team.B", "read.guard_response", "--replays"))
        self.assertEqual("h", short["evidence"][0]["phase"])
        self.assertNotIn("PRIVATE", json.dumps(short))

        path = self.folder / "shared only.json"
        path.write_text(json.dumps(upload))
        with patch("tagging.__main__.Game", side_effect=AssertionError("opened game")):
            shared = json.loads(exercise("explain", path, "team.A", "sharedPressure", "--replays"))
            (play,) = [r for r in shared["evidence"] if "numerator" in r["roles"]]
            self.assertEqual(phase, play["id"])
            self.assertEqual({"b_at": 2.8, "reply_at": 2.9, "q_at": 3.2}, play["cues"])
            self.assertEqual([0.5, 4.5], play["watch"])
            self.assertEqual([15.5, 19.5], play["youtubeWatch"])
            self.assertNotIn("fields", play)
            (linked,) = [r for r in play["links"] if r["topic"] == "guard_response"]
            self.assertEqual(
                ("guard1", "from", "B"), (linked["id"], linked["direction"], linked["side"])
            )
            self.assertIn(
                "read.guard_response", json.loads(exercise("explain", path, "team.B"))["metrics"]
            )
            new = json.loads(exercise("explain", path, "team.B", "read.guard_response"))
            (response,) = new["evidence"]
            self.assertEqual("no", response["fields"]["close_any"])
            self.assertEqual(18.2, response["youtubeSec"])
            self.assertEqual(phase, response["links"][0]["id"])
            self.assertEqual("to", response["links"][0]["direction"])
            self.assertNotIn("PRIVATE", json.dumps(new))
            self.assertEqual(upload, json.loads(path.read_text()))

            # A source may include an earlier timestamp from another attack.
            facts[phase]["attributes"].append({"key": "cover_at", "value": 1.8})
            path.write_text(json.dumps(upload))
            detail = json.loads(exercise("explain", path, "team.A", "sharedPressure"))
            (row,) = [r for r in detail["evidence"] if r["id"] == phase]
            self.assertEqual(1.8, row["fields"]["cover_at"])
            self.assertEqual(play["cues"], row["cues"])
            self.assertEqual(play["watch"], row["watch"])

    def test_shared_file_distinguishes_unknowns_and_tracked_zeros(self):
        job = walkthrough(self.folder)
        doc = read(job, "tagged-run.json")
        doc["film"] = None
        path = self.folder / "local.json"
        path.write_text(json.dumps(doc))
        known = json.loads(exercise("explain", path, "team.B", "site.box.teams.goals"))
        self.assertEqual(0, known["measurement"]["value"])
        self.assertEqual(["coverage"], known["evidence"][0]["roles"])
        self.assertNotIn("youtubeSec", known["evidence"][0])
        breaks = json.loads(exercise("explain", path, "team.A", "clearBreakTaken"))
        rows = {r["id"]: r["roles"] for r in breaks["evidence"]}
        self.assertEqual(["unknown"], rows["b3"])
        with self.assertRaisesRegex(ValueError, "original game folder"):
            exercise("explain", path, "team.A", "--counts", "extra.json")
        with self.assertRaisesRegex(ValueError, "exact keys"):
            exercise("explain", path, "team.A", "absent")
        doc["facts"][0]["links"] = [{"factId": "missing", "relation": "parent"}]
        path.write_text(json.dumps(doc))
        with self.assertRaisesRegex(ValueError, "Missing linked"):
            exercise("explain", path, "team.A", "clearBreakTaken")
        with self.assertRaisesRegex(ValueError, "folder or a shared"):
            exercise("explain", job / "game.sqlite3", "team.B")
        path.write_text("{}")
        with self.assertRaisesRegex(ValueError, "malformed"):
            exercise("explain", path, "team.A")

    def test_break_resume_and_replay(self):
        job = walkthrough(self.folder)
        record = read(job, "record.json")
        stats = read(job, "stats.json")["measurements"]
        a, b = stats["team.A"], stats["team.B"]
        self.assertEqual((1, 0), (a["goals"]["value"], b["goals"]["value"]))
        self.assertEqual(["scope_goals"], b["goals"]["coverage"])
        self.assertNotIn("turnovers", b)
        self.assertEqual(0.5, a["clearBreakTaken"]["value"])
        self.assertEqual(["b3"], a["clearBreakTaken"]["unknown"])
        self.assertEqual(1, a["clearBreakTaken.1.2.1.1"]["value"])
        self.assertEqual(["b1"], a["break.throw.0"]["numerator"])
        self.assertEqual(1, b["setup.near.2"]["value"])
        self.assertNotIn("setup.near.2", a)
        self.assertEqual(1, a["setup.offense.kite"]["value"])
        self.assertEqual(["h"], a["linkedWhenBoth"]["numerator"])
        self.assertEqual(0, a["bPressure.loss"]["value"])
        self.assertIsNone(a["cPressure.loss"]["value"])
        self.assertEqual(0, a["advanceInSpace"]["value"])
        self.assertEqual(["unc"], a["openAtCatch"]["unknown"])
        self.assertEqual(30, a["cutsPerHalfCourtMinute"]["value"])
        self.assertEqual(60, stats["player.p"]["cutsPerOffBallMinute"]["value"])
        self.assertEqual(4, stats["player.p"]["minutesPlayed"]["seconds"])
        self.assertEqual([3, 5, 7], a["passMetres"]["bounds"])
        self.assertEqual(["dec"], stats["player.p"]["choice.medium.low"]["counted"])
        self.assertEqual(1, stats["player.q"]["assists"]["value"])
        self.assertEqual(0, record["progress"]["usage"]["attempts_without_tokens"])
        self.assertEqual([1.5, 2.5, 4.5], [r["end"] for r in record["views"].values()])
        receipt = read(job, "receipt.json")
        self.assertEqual(126, receipt["totals"]["tokens_reported"])
        self.assertEqual(
            ["interrupted", "saved", "saved"], [r["status"] for r in receipt["attempts"]]
        )
        doc = read(job, "tagged-run.json")
        self.assertEqual(39, len(doc["facts"]))
        self.assertEqual(15, doc["film"]["youtubeOffsetSec"])
        self.assertEqual({"a": 10, "b": 0}, doc["game"]["recordedScore"])
        self.assertEqual(["board"], doc["game"]["recordedScoreFactIds"])
        self.assertEqual(["sp"], next(p for p in doc["people"] if p["id"] == "p")["shiftFactIds"])
        self.assertNotIn("PRIVATE", json.dumps(doc))
        self.assertNotIn(str(self.folder), json.dumps(doc))
        self.assertTrue(all(c["contributions"] for c in doc["cells"]))
        self.assertTrue(all(f["evidence"][0]["spans"] for f in doc["facts"]))
        self.assertTrue(
            all(
                re.fullmatch("[A-Za-z][A-Za-z0-9_.:-]*", s)
                for m in doc["metrics"]
                for s in m["sourcePath"]
            )
        )
        goal = next(f for f in doc["facts"] if f["kind"] == "goal")
        self.assertEqual(3.7, goal["time"]["bracket"]["earliestSec"])
        self.assertEqual(["status", "source_confidence"], [s["kind"] for s in goal["quality"]])
        self.assertEqual("03", next(p for p in doc["people"] if p["id"] == "p")["number"])
        self.assertIn("youtu.be/fictional01?t=13", (job / "results/coaching.md").read_text())
        exercise("export", job)
        exercise("resume", job, mode="api")
        self.assertEqual(doc, read(job, "tagged-run.json"))
        self.assertEqual(receipt, read(job, "receipt.json"))
        exercise("revisit", job, "Did the receiver get there?")
        self.assertIn("Updated after", (job / "results/coaching.md").read_text())
        after = read(job, "record.json")
        self.assertEqual(4, after["progress"]["revision"])
        self.assertEqual("Check receiver", after["views"]["v4"]["reason"])
        exercise("clip", job, "score", "--pad", 1)
        self.assertAlmostEqual(1.7, film.probe(job / "score.mp4")["duration"], delta=0.1)
        with self.assertRaises(ValueError):
            exercise("clip", job, "score", "--pad", 1)

    def test_stop_before_exports_only_a_neutral_silent_clip(self):
        job = walkthrough(self.folder)
        before = read(job, "receipt.json")
        printed = exercise("clip", job, "score", "--pad", 2, "--stop-before", 0.55)
        dest = Path(printed.splitlines()[-1])
        self.assertRegex(dest.name, r"^play-[a-f0-9]+\.mp4$")
        self.assertNotIn("score", printed)
        self.assertFalse(film.probe(dest)["sound"])
        self.assertIn("3.167", printed)
        self.assertEqual(before, read(job, "receipt.json"))
        self.assertFalse((job / "score.mp4").exists())
        with self.assertRaisesRegex(ValueError, "already exists"):
            exercise("clip", job, "score", "--pad", 2, "--stop-before", 0.55)
        with self.assertRaisesRegex(ValueError, "stop-before"):
            exercise("clip", job, "score", "--pad", 1, "--stop-before", 1.5)
        with self.assertRaisesRegex(ValueError, "stop-before"):
            exercise("clip", job, "score", "--stop-before", 0)

    def test_fixture_produces_repeatable_film_identity(self):
        other = self.folder / "second"
        other.mkdir()
        self.assertEqual(
            film.fingerprint(make_film(self.folder)), film.fingerprint(make_film(other))
        )

    def test_direct_coaching_clips_are_linked_and_reused(self):
        game = walkthrough(self.folder)
        exercise("clips", game)
        files = list((game / "results" / "clips").glob("*.mp4"))
        self.assertEqual(3, len(files))
        report = (game / "results/coaching.md").read_text()
        stamps = []
        for path in files:
            self.assertIn("clips/" + path.name, report)
            self.assertAlmostEqual(4, film.probe(path)["duration"], delta=0.1)
            stamps.append(path.stat().st_mtime_ns)
        exercise("clips", game)
        self.assertEqual(stamps, [p.stat().st_mtime_ns for p in files])

    def test_existing_target_ids_keep_the_original_clock_and_facts(self):
        job = walkthrough(self.folder)
        raw = read(job, "tagged-run.json")
        self.source = self.folder / "PRIVATE-FILE-PATH.mkv"
        self.source.unlink()
        with self.assertRaisesRegex(ValueError, "ordered team IDs"):
            exercise("export", job, "--run-id", "selection42")
        exercise(
            "export",
            job,
            "--game-id",
            "source4",
            "--run-id",
            "selection42",
            "--team-ids",
            "first",
            "second",
            mode="api",
        )
        edition = read(job, "for-import/tagged-run.json")
        self.assertEqual(raw, read(job, "tagged-run.json"))
        self.assertEqual(raw["film"], edition["film"])
        self.assertEqual(raw["game"], edition["game"])
        self.assertEqual(raw["cells"], edition["cells"])
        self.assertEqual("source4", edition["run"]["sourceGameId"])
        self.assertEqual("selection42", edition["run"]["id"])
        self.assertEqual(["first", "second"], [r["id"] for r in edition["teams"]])
        self.assertEqual(
            ["team-b", "second"], read(job, "for-import/mapping-private.json")["teams"][1]
        )
        self.assertEqual([r["time"] for r in raw["facts"]], [r["time"] for r in edition["facts"]])
        self.assertTrue(all(r["teamId"] in ["first", "second", None] for r in edition["facts"]))

    def test_account_provider_and_quota_stop_before_analysis(self):
        prepare(self.job, make_film(self.folder))
        for mode, reason in [
            ("api", "ChatGPT"),
            ("fallback", "fallback"),
            ("tier", "standard"),
            ("limit", "limit reached"),
        ]:
            with (
                self.subTest(mode=mode),
                self.assertRaisesRegex((RuntimeError, ValueError), reason),
            ):
                exercise("run", self.job, mode=mode)
        self.assertEqual(0, read(self.job, "receipt.json")["totals"]["attempts"])

    def test_no_duplicate_setup_or_changed_source(self):
        path = make_film(self.folder)
        prepare(self.job, path)
        self.assertIn("Matching", prepare(self.job, path))
        with self.assertRaises(ValueError):
            prepare(self.job, path, "--rules", "other")
        with exclusive(self.job), self.assertRaisesRegex(ValueError, "writer"):
            exercise("resume", self.job)
        path.write_bytes(b"other film")
        with self.assertRaisesRegex(ValueError, "changed"):
            exercise("resume", self.job)
        self.assertIsNone(read(self.job, "tagged-run.json")["film"])

    def test_no_account_needed_to_prepare_or_export(self):
        silent = make_film(self.folder, sound=False)
        self.assertIn("Silent recording", prepare(self.job, silent))
        with Game(self.job) as game:
            media = game.config["media"]
            with self.assertRaisesRegex(ValueError, "audio"):
                film.read(silent, media, start=1, end=2, fps=2, width=64, audio=True)
            tools = analyst.Tools(game, 2.5, {"views": 1, "frames": 2})
            args = {"start": 0.5, "end": 2.5, "fps": 1, "width": 64, "audio": False}
            for bad in ({"fps": 7}, {"crop": [100, 0, 190, 100]}, {"end": 3}, {"start": 0}):
                self.assertFalse(tools.respond("watch_film", {**args, **bad})["success"])
            self.assertTrue(tools.respond("watch_film", args)["success"])
            self.assertFalse(tools.respond("watch_film", args)["success"])
            self.assertEqual(1, len(game.views))
            self.assertFalse(tools.respond("shell", {})["success"])
        self.assertIn("Partial", exercise("export", self.job, mode="api"))

    def test_link_setup_keeps_private_url_out_of_export(self):
        source = make_film(self.folder)
        actual_run = film.run
        downloads = []

        def simulate(args, *rest, **kw):
            if args[0] != "yt-dlp":
                return actual_run(args, *rest, **kw)
            self.assertIn("--ignore-config", args)
            self.assertIn("--no-playlist", args)
            self.assertEqual("--", args[-2])
            downloads.append(args[-1])
            dest = self.job / "source.mkv"
            dest.write_bytes(source.read_bytes())
            return (str(dest.resolve()) + "\n").encode()

        with patch.object(film, "run", side_effect=simulate):
            url = "https://youtu.be/fictional01?unlisted=do_not_export"
            prepare(self.job, url)
            prepare(self.job, url)
        self.assertEqual([url], downloads)
        exercise("export", self.job)
        doc = read(self.job, "tagged-run.json")
        self.assertEqual("fictional01", doc["film"]["youtubeId"])
        for p in (self.job / "results").iterdir():
            self.assertNotIn("do_not_export", p.read_text())

    def test_youtube_binding_and_local_offset(self):
        self.assertEqual("fictional01", film.youtube("https://youtu.be/fictional01?t=1380"))
        self.assertEqual("fictional01", film.youtube("https://www.youtube.com/live/fictional01"))
        self.assertIsNone(film.youtube("https://example.com/?v=fictional01"))
        with self.assertRaisesRegex(ValueError, "offset"):
            prepare(self.job, "https://youtu.be/fictional01", "--offset", "1")
        with self.assertRaisesRegex(ValueError, "disagrees"):
            prepare(self.job, "https://youtu.be/fictional01", "--youtube-id", "fictional02")
