import json
import tempfile
import unittest
from pathlib import Path

from test_round_trip import exercise, make_film, prepare, read

from tagging import analyst, experience, film
from tagging.record import Game
from tagging.stats import table


class Lessons(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.source = make_film(self.folder)
        self.first = self.folder / "opening"
        prepare(self.first, self.source)

    def test_dated_lessons_are_local_and_do_not_change_the_import_file(self):
        exercise("export", self.first)
        checked = read(self.first, "tagged-run.json")
        exercise(
            "learn", self.first, "timing", "Compare faces across the cut", "--date", "2026-11-03"
        )
        self.assertEqual(checked, read(self.first, "tagged-run.json"))
        notebook = json.loads(exercise("history", self.folder))
        self.assertEqual("2026-11-03", notebook["games"][0]["operator"][0]["date"])
        self.assertNotIn("Compare faces", json.dumps(checked))
        for name, extra in [("private", []), ("shared", ["--use-local-history"])]:
            game = self.folder / name
            prepare(game, self.source, *extra)
            with Game(game) as opened:
                lessons = analyst.prior_lessons(opened)
                self.assertEqual(bool(extra), any("Compare faces" in v["lesson"] for v in lessons))
                prompt = analyst.prompt(opened, opened.chapter(), {"frames": 120}, None)
                self.assertIn("Never print the encoded string", prompt)
                self.assertNotIn("89/91", prompt)
                self.assertNotIn("PRIVATE-FILE-PATH", prompt)
                self.assertNotIn("Compare faces", str(experience.snapshot(opened)))

    def test_frames_use_decoded_presentation_times(self):
        items, view = film.read(
            self.source,
            film.probe(self.source),
            start=0.805,
            end=1.465,
            fps=5,
            width=64,
            audio=True,
            crop=[10, 8, 80, 40],
        )
        self.assertEqual(5, len(items))
        self.assertEqual([64, 32], view["size"])
        self.assertAlmostEqual(0.833, view["frame_times"][0], delta=0.001)
        self.assertAlmostEqual(0.66, view["audio_seconds"], delta=0.002)
        self.assertEqual("inputAudio", items[-1]["type"])

    def test_field_crop_explicit_and_automatic_replay_notes_are_hypotheses(self):
        with Game(self.first) as game:
            host = analyst.Tools(game, 2.5, {"views": 2, "frames": 10})
            args = {
                "start": 0.5,
                "end": 2.5,
                "fps": 1,
                "audio": False,
                "width": 80,
                "crop": [0, 20, 192, 70],
            }
            self.assertTrue(host.respond("watch_film", args)["success"])
            self.assertEqual([[0.5, 2.5]], game.gaps(2.5)["wide"])
            self.assertTrue(
                host.respond("watch_film", dict(args, field_view=True, reason="Field crop"))[
                    "success"
                ]
            )
            self.assertEqual([], game.gaps(2.5)["wide"])
            game.save(
                [
                    ["clock", "c", 0.5, 2.5, None, None, {"state": "running"}, ["v2"], "clock cue"],
                    [
                        "read",
                        "l",
                        1,
                        None,
                        None,
                        None,
                        {"topic": "lesson", "trigger": "clock", "outcome": "held", "action": "c"},
                        ["v2"],
                        "Use adjacent live lineups.",
                    ],
                ],
                through=2.5,
            )
            experience_data = experience.snapshot(game)
            self.assertEqual(1, experience_data["replays"])
            self.assertEqual("model_hypothesis", experience_data["lessons"][0]["status"])
            self.assertNotIn("clock cue", json.dumps(experience_data))

    def test_conditional_and_unconditional_pressure_rates(self):
        with Game(self.first) as game:
            game.view(
                {
                    "start": 0.5,
                    "end": 2.5,
                    "crop": [0, 0, 192, 108],
                    "frame_times": [0.5, 1, 1.5, 2],
                    "audio_seconds": 2,
                }
            )

            def half(k, a, pressure, risk):
                return [
                    "half",
                    k,
                    a,
                    a + 0.4,
                    "A",
                    None,
                    {"b_pressure": pressure, "b_risk": risk},
                    ["v1"],
                    "Settled",
                ]

            game.save(
                [
                    half("h1", 0.5, "yes", "yes"),
                    half("h2", 1, "yes", "no"),
                    half("h3", 1.5, "no", None),
                    half("h4", 2, None, None),
                ]
            )
            team = table(game)["team.A"]
            self.assertEqual(["h1", "h2"], team["bPressure.risk"]["denominator"])
            self.assertEqual(["h1", "h2", "h3"], team["bPressure.without_risk"]["denominator"])
            self.assertEqual(["h2"], team["bPressure.without_risk"]["numerator"])
            self.assertEqual(["h4"], team["bPressure.without_risk"]["unknown"])
            self.assertIsNone(team["linkedPressure"]["value"])

    def test_public_comparison_always_preserves_supplementary_claims(self):
        results = experience.HISTORY["results"]
        self.assertEqual(
            (13, 13, 16), tuple(results["assists"][k] for k in ("matched", "total", "extra"))
        )
        self.assertEqual(
            (167, 169, 2), tuple(results["shifts"][k] for k in ("matched", "total", "extra"))
        )
        self.assertNotIn("coord", results)
