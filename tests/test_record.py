import copy
import tempfile
import unittest
from pathlib import Path

from tagging import MODEL, VERSION, tagged
from tagging.record import Game
from tagging.sport import select
from tagging.stats import table
from tagging.tournament import people, shortlist


class Records(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.game = Game(
            self.folder,
            {
                "model": MODEL,
                "version": VERSION,
                "range": [10, 50],
                "chapter": 60,
                "rules": "unspecified",
                "teams": [{"id": "red", "name": "Red"}, {"id": "blue", "name": "Blue"}],
                "run_id": "run",
                "game_id": "game",
                "youtube": None,
                "offset": 0,
                "title": "Fictional",
                "date": None,
                "initial": None,
                "media": {"width": 80, "height": 40, "sound": False},
            },
        )
        self.addCleanup(self.game.db.close)
        self.game.view(
            {
                "start": 10,
                "end": 16,
                "crop": [0, 0, 80, 40],
                "frame_times": [10, 12, 14],
                "audio_seconds": 0,
            }
        )
        self.person = ["person", "p", 10, None, "A", None, {"number": "08"}, ["v1"], "Clear digits"]
        self.shift = [
            "shift",
            "s",
            10,
            45,
            "A",
            "p",
            {"position": "beater"},
            ["v1"],
            "At the start",
        ]
        self.clock = ["clock", "c", 10, 45, None, None, {"state": "running"}, ["v1"], "Visible"]
        self.game.save([self.person, self.shift, self.clock])

    def second_game(self, **overrides):
        folder = self.folder / "return"
        folder.mkdir()
        config = dict(self.game.config, game_id="return", run_id="second")
        game = Game(folder, {**config, **overrides})
        self.addCleanup(game.db.close)
        return game

    def test_tournament_groups_exact_shirts_across_sides_and_roles(self):
        other = self.second_game(teams=self.game.config["teams"][::-1])
        other.view(self.game.views["v1"].copy())
        other.save(
            [
                ["person", "q", 10, None, "B", None, {"number": "08"}, ["v1"], "New role"],
                ["person", "k", 10, None, "B", None, {"number": "8"}, ["v1"], "Different digits"],
                ["person", "p", 10, None, "A", None, {"number": "08"}, ["v1"], "Opposite team"],
                ["shift", "pos", 10, 18, "B", "q", {"position": "seeker"}, ["v1"], "Flag entry"],
            ]
        )
        folders = [self.folder, other.folder]
        first = people(folders)
        self.assertEqual(first, people(folders[::-1]))
        groups = {(g["team"], g["number"]): g["players"] for g in first["groups"]}
        self.assertEqual(
            groups,
            {
                ("red", "08"): [("game", "p"), ("return", "q")],
                ("blue", "08"): [("return", "p")],
                ("red", "8"): [("return", "k")],
            },
        )
        self.assertEqual(first["games"]["return"]["players"]["q"]["roles"], ["seeker"])
        self.assertEqual(first["games"]["game"]["players"]["p"]["roles"], ["beater"])

    def test_tournament_conflict_bounds_replay_and_survives_a_correction(self):
        second = self.second_game(youtube="abcdefghijk", offset=90, omit=[[18, 31]])
        second.view(self.game.views["v1"].copy())
        second.save(
            [
                self.person,
                ["person", "q", 11, None, "A", None, {"number": "08"}, ["v1"], "Call only"],
                [
                    "person",
                    "r",
                    14,
                    None,
                    "A",
                    None,
                    {"number": None},
                    ["v1"],
                    "No readable number",
                ],
                ["turnover", "one", 14, None, "A", "p", {}, ["v1"], "One action"],
                ["turnover", "two", 15, None, "A", "q", {}, ["v1"], "A second action"],
            ]
        )
        paths = [self.folder, second.folder]
        before = second.revision
        index = people(paths, 1)
        (case,) = index["review"]
        self.assertEqual(case["reason"], "conflict")
        self.assertEqual(case["nearby"], ((14, "p", "one"), (15, "q", "two")))
        self.assertEqual(case["compare"], [("game", "p")])
        self.assertEqual(index["groups"][0]["players"], [("game", "p")])
        self.assertEqual(len(index["separate"]), 3)
        self.assertGreater(index["remaining"], 0)
        profile = index["games"]["return"]["players"]["q"]
        self.assertEqual(
            profile["clips"], [{"id": "q", "watch": [10, 18], "youtubeWatch": [100, 108]}]
        )
        self.assertEqual(shortlist(index)["unfinished"], ["game", "return"])
        with Game(second.folder) as again:
            self.assertEqual(again.revision, before)
            again.save(
                [["person", "q", 11, None, "A", None, {"number": None}, ["v1"], "Not visible"]]
            )
        updated = people(paths)
        self.assertEqual(updated["groups"][0]["players"], [("game", "p"), ("return", "p")])
        self.assertEqual(updated["separate"], [("return", "q"), ("return", "r")])
        self.assertFalse(any(c["reason"] == "conflict" for c in updated["review"]))
        self.assertTrue(all(not c["compare"] for c in updated["review"]))

    def test_tournament_orders_unknowns_and_never_merges_lookalikes(self):
        other = self.second_game()
        other.view(self.game.views["v1"].copy())
        other.save(
            [
                ["person", "x", 10, None, "A", None, {"number": None}, ["v1"], "White sleeves"],
                ["person", "y", 10, None, "A", None, {"number": None}, ["v1"], "White sleeves"],
                ["turnover", "a1", 12, None, "A", "y", {}, ["v1"], "First"],
                ["turnover", "a2", 36, None, "A", "y", {}, ["v1"], "Last"],
            ]
        )
        first = people([self.folder, other.folder], 1)
        self.assertEqual(first["separate"], [("return", "x"), ("return", "y")])
        self.assertEqual(first["review"][0]["players"], [("return", "y")])
        self.assertEqual(first["review"][0]["compare"], [("game", "p")])
        self.assertEqual(
            first["games"]["return"]["players"]["y"]["clips"][-1], {"id": "a2", "watch": [28, 46]}
        )
        self.assertEqual(first["remaining"], 2)
        other.save([["person", "y", 12, None, "A", None, {"number": "08"}, ["v1"], "Clear turn"]])
        after = people([self.folder, other.folder])
        self.assertEqual(after["groups"][0]["players"], [("game", "p"), ("return", "y")])
        self.assertEqual(after["separate"], [("return", "x")])

    def test_tournament_rejects_duplicate_or_inconsistent_inputs(self):
        with self.assertRaisesRegex(ValueError, "Duplicate game"):
            people([self.folder, self.folder])

        def check(**kwargs):
            with tempfile.TemporaryDirectory() as folder:
                config = {**self.game.config, "run_id": "distinct", "game_id": "new", **kwargs}
                with Game(Path(folder), config):
                    people([self.folder, Path(folder)])

        with self.assertRaisesRegex(ValueError, "Duplicate game"):
            check(run_id="run")
        with self.assertRaisesRegex(ValueError, "stable tournament"):
            check(teams=[{"id": "team-a", "name": "Red"}, {"id": "blue", "name": "Blue"}])
        with self.assertRaisesRegex(ValueError, "changed names"):
            check(teams=[{"id": "red", "name": "Scarlet"}, {"id": "blue", "name": "Blue"}])
        with self.assertRaisesRegex(ValueError, "one sport"):
            check(**select("soccer"))
        other = self.second_game(youtube="abcdefghijk", offset=30)
        with tempfile.TemporaryDirectory() as folder:
            config = {
                **other.config,
                "run_id": "third",
                "game_id": "other",
                "range": [40, 80],
                "offset": 0,
            }
            with (
                Game(Path(folder), config),
                self.assertRaisesRegex(ValueError, "recording section"),
            ):
                people([other.folder, Path(folder)])

    def document(self):
        return tagged.build(self.game, table(self.game))

    def test_rejected_edit_is_atomic_and_rows_are_retractable(self):
        correction = copy.deepcopy(self.person)
        correction[6]["number"] = "09"
        broken = copy.deepcopy(self.shift)
        broken[5] = "no_such_player"
        with self.assertRaisesRegex(ValueError, "missing person"):
            self.game.save([correction, broken])
        with self.assertRaisesRegex(ValueError, "missing person"):
            self.game.save([], remove=["p"])
        with self.assertRaisesRegex(ValueError, "overlaps"):
            self.game.save([["box", "b", 20, 22, "A", "p", {}, ["v1"], "Check the box"]])
        with Game(self.folder) as reopened:
            self.assertEqual(1, reopened.revision)
            self.assertEqual("08", reopened.rows["p"].fields["number"])
            reopened.save([correction], summary="Better digits on return")
            self.assertEqual("09", reopened.rows["p"].fields["number"])
            reopened.save([], remove=["s", "p"])
            self.assertEqual({"c"}, set(reopened.rows))
        with Game(self.folder) as again:
            self.assertEqual(3, again.revision)
            self.assertEqual({"c"}, set(again.rows))
            self.assertEqual("Better digits on return", again.summary)

    def test_crop_and_audio_do_not_close_wide_coverage_gap(self):
        self.game.view(
            {
                "start": 16,
                "end": 50,
                "crop": [0, 0, 40, 40],
                "frame_times": [16, 17],
                "audio_seconds": 2,
            }
        )
        self.game.view(
            {"start": 16, "end": 50, "crop": [0, 0, 80, 40], "frame_times": [], "audio_seconds": 34}
        )
        self.assertEqual([[16, 50]], self.game.gaps(50)["wide"])
        with self.assertRaisesRegex(ValueError, "Gaps"):
            self.game.save([], through=40)
        self.game.view(
            {
                "start": 16,
                "end": 50,
                "crop": [0, 0, 80, 40],
                "frame_times": [16, 18],
                "audio_seconds": 0,
            }
        )
        with self.assertRaisesRegex(ValueError, "clock"):
            self.game.save([], through=50)
        self.game.save(
            [["clock", "c2", 45, 50, None, None, {"state": None}, ["v4"], "Unclear"]], through=50
        )
        self.assertTrue(self.game.done)
        self.assertEqual("partial", self.document()["run"]["completeness"])

    def test_real_view_outside_claim_remains_disclosed(self):
        later = ["turnover", "late", 33, None, "A", "p", {}, ["v1"], "Inference from earlier angle"]
        self.game.save([later])
        item = next(f for f in self.document()["facts"] if f["id"] == "late")
        self.assertEqual(33, item["time"]["filmSec"])
        self.assertEqual([{"startSec": 10, "endSec": 16}], item["evidence"][0]["spans"])
        self.assertIn("late", self.game.checks()["time_outside_view"])
        later[7] = ["v999"]
        with self.assertRaisesRegex(ValueError, "view IDs"):
            self.game.save([later])

    def test_stoppages_and_unsupported_assist_do_not_count(self):
        self.game.save(
            [
                ["clock", "c", 10, 15, None, None, {"state": "stopped"}, ["v1"], "Whistle"],
                ["clock", "d", 15, 45, None, None, {"state": "running"}, ["v1"], "Restart"],
                ["goal", "g", 15, None, "A", "p", {"assist": None}, ["v1"], "No pass seen"],
                ["scoreboard", "sb", 15.9, None, None, None, {"score": [10, 0]}, ["v1"], "Graphic"],
            ]
        )
        doc = self.document()
        self.assertIsNone(doc["game"]["recordedScore"])
        goal = next(f for f in doc["facts"] if f["id"] == "g")
        self.assertEqual(["scorer"], [p["role"] for p in goal["people"]])
        running = next(f for f in doc["facts"] if f["id"] == "d")
        self.assertEqual("live", running["value"])
        self.assertNotIn("state", [a["key"] for a in running["attributes"]])
        self.assertEqual(0.5, table(self.game)["player.p"]["minutesPlayed"]["value"])
        self.assertEqual(1, table(self.game)["player.p"]["plus"]["value"])
        self.assertNotIn("assists", table(self.game)["team.A"])

    def test_unknown_denominator_and_no_claimed_frequency(self):
        self.game.save(
            [
                [
                    "half",
                    "h",
                    10,
                    16,
                    "A",
                    None,
                    {"b_pressure": "yes", "c_pressure": "yes"},
                    ["v1"],
                    "Both acted",
                ],
                [
                    "shape",
                    "sf",
                    11,
                    None,
                    "A",
                    None,
                    {"stage": "setup", "phase": "h", "near": None},
                    ["v1"],
                    "Off camera",
                ],
                ["cut", "cut1", 13, None, "A", "p", {"phase": "h"}, ["v1"], "Crosses left"],
            ]
        )
        stats = table(self.game)
        self.assertIsNone(stats["team.A"]["linkedWhenBoth"]["value"])
        self.assertIsNone(stats["team.B"]["setup.near.0"]["value"])
        self.assertNotIn("cutsPerHalfCourtMinute", stats["team.A"])
        self.assertFalse(stats["team.A"]["cuts"]["exhaustive"])
        self.assertEqual([], tagged.comparison("linkedWhenBoth"))

    def test_reject_bad_values_before_export(self):
        for row in [
            ["pass", "bad", 12, None, "A", "p", {"outcome": "complete", "distance": [4, 3, 7]}],
            ["person", "bad", 12, None, "A", None, {"number": 3}],
            ["clock", "bad", 49, 51, None, None, {"state": "stopped"}],
            ["holder", "bad", 10, 12, "A", "p", {"ball": "a white ball"}],
            ["reception", "bad", 12, None, "B", "p", {"close": "yes"}],
            ["scoreboard", "bad", 11, None, None, {"score": ["0", "10"]}],
            ["goal", "bad", float("nan"), None, "A", None, {}],
            [
                "break",
                "bad",
                10,
                None,
                "A",
                None,
                {"back": 1, "on_back": 2, "opportunity": "none", "choice": None},
            ],
            [
                "break",
                "bad",
                10,
                None,
                "A",
                None,
                {"loaded_back": 2, "other_threats": 1, "opportunity": None, "choice": None},
            ],
        ]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.game.save([[*row, ["v1"], "Observed"]])
        self.assertEqual(1, self.game.revision)

    def test_detect_broken_contributions(self):
        doc = self.document()
        doc["cells"][0]["contributions"][0]["evidence"]["factIds"].append("missing")
        with self.assertRaisesRegex(ValueError, "contributor"):
            tagged.check(doc)
