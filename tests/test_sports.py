"""New games use the same journal, editing tools, clips and delivery as the original sport."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_round_trip import exercise, make_film, prepare, read

from tagging import analyst, experience, export, tagged
from tagging.record import Game
from tagging.stats import table


def event(kind, key, side="A", actor=None, *, at=1, end=None, **fields):
    return [kind, key, at, end, side, actor, fields, ["v1"], "Private film notes."]


def person(key, side="A", number="06"):
    return event("person", key, side, number=number)


def coverage(kind, side=None, extent="tracked", **kw):
    return event(
        "coverage",
        "scope_" + kind + (side or ""),
        side,
        topic=kind,
        extent=extent,
        at=kw.get("at", 0.5),
        end=kw.get("end", 4.5),
    )


class Sports(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = tempfile.TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        cls.root = Path(work.name)
        cls.film = make_film(cls.root)

    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name)

    def game(self, sport, *extra, name="game", wide=True):
        folder = self.home / name
        prepare(folder, self.film, "--chapter", 4, "--sport", sport, *extra)
        g = Game(folder)
        self.addCleanup(g.db.close)
        if wide:
            g.view(
                {
                    "start": 0.5,
                    "end": 4.5,
                    "crop": [0, 0, 192, 108],
                    "frame_times": [0.5, 1, 2, 3, 4],
                    "audio_seconds": 4,
                }
            )
        return g

    def test_one_file_extends_prepare_watch_save_edit_reopen_and_export(self):
        guide = self.home / "my-game.json"
        guide.write_text(
            json.dumps(
                {
                    "id": "table-tennis",
                    "version": 1,
                    "score_unit": "games",
                    "brief": "Observe both players. Keep rally length and the finishing stroke.",
                    "events": {
                        "rally": {
                            "label": "Rallies won",
                            "span": True,
                            "actor": "winner",
                            "outcomes": ["winner", "forced", "unforced"],
                        },
                    },
                }
            )
        )
        game = self.game(guide, wide=False)
        prompt = analyst.prompt(game, game.chapter(), {"frames": 25}, None)
        self.assertIn("finishing stroke", prompt)
        self.assertIn("unforced", prompt)
        self.assertNotIn("quaffle", prompt.lower())
        self.assertFalse(analyst.prior_lessons(game))
        tools = analyst.Tools(game, game.end, {"frames": 12, "views": 1})
        result = tools.respond(
            "watch_film", {"start": 0.5, "end": 4.5, "fps": 2, "audio": True, "width": 128}
        )
        self.assertTrue(result["success"])
        first = event("rally", "r1", actor="p", end=2, outcome="winner", strokes=7)
        second = event("rally", "r2", at=2, end=3, outcome=None)
        rows = [person("p"), first, second, coverage("rally")]
        result = tools.respond("save_record", {"edits": json.dumps(rows), "through": 4.5})
        self.assertTrue(result["success"], result["contentItems"][0])
        self.assertEqual(2, tools.read_record("rally")["total"])
        self.assertTrue(game.done)
        old_id = game.config["game_id"]
        guide.write_text("not the original definition")
        with Game(game.folder) as same:
            self.assertEqual(old_id, same.config["game_id"])
            self.assertIn("finishing stroke", analyst.prompt(same, 4.5, {}, "Check finish."))
            with self.assertRaisesRegex(ValueError, "outcome"):
                same.save([event("rally", "r1", end=2, outcome="goal")])
            self.assertEqual(1, same.revision)
            same.save([event("rally", "r2", "B", at=2, end=3, outcome="forced")])
        guide.unlink()
        exercise("export", game.folder)
        stats = read(game.folder, "stats.json")
        self.assertIsNone(stats["historical_reference"])
        self.assertEqual(1, stats["measurements"]["team.B"]["rally"]["value"])
        self.assertEqual(["r1"], stats["measurements"]["player.p"]["rally"]["counted"])
        doc = read(game.folder, "tagged-run.json")
        self.assertIsNone(doc["game"]["rules"])
        self.assertNotIn("Private film notes", json.dumps(doc))
        self.assertFalse(any(m["comparison"] for m in doc["metrics"]))
        self.assertIn("Rallies won", (game.folder / "results/coaching.md").read_text())
        self.assertNotIn("quaffle", json.dumps(doc))
        exercise("clip", game.folder, "r1")
        self.assertTrue((game.folder / "r1.mp4").is_file())

    def test_lessons_and_setup_cannot_cross_sports(self):
        soccer = self.game("soccer")
        experience.learn(soccer, "restart", "Check a corner for a delayed card")
        exercise("export", soccer.folder)
        for sport in ("ultimate", "quadball", "soccer"):
            other = self.game(sport, "--use-local-history", name=sport)
            self.assertEqual(soccer.config["game_id"] == other.config["game_id"], sport == "soccer")
            lessons = json.dumps(analyst.prior_lessons(other))
            self.assertEqual("delayed card" in lessons, sport == "soccer")
        with self.assertRaisesRegex(ValueError, "different setup"):
            prepare(soccer.folder, self.film, "--sport", "ultimate", "--chapter", 4)

    def test_unsupported_sport_fails_before_touching_the_film(self):
        with self.assertRaisesRegex(ValueError, "sport"):
            prepare(self.home / "bad", self.home / "missing.mp4", "--sport", "scooer")
        self.assertFalse((self.home / "bad/game.sqlite3").exists())

    def test_soccer_separate_shootout_and_opposing_save_revise_without_looking_again(self):
        g = self.game("soccer")
        g.save(
            [
                person("a"),
                person("p"),
                person("k", "B", "01"),
                person("d", "B"),
                event(
                    "shot",
                    "one",
                    actor="a",
                    outcome="saved",
                    keeper="k",
                    saver="d",
                    period="H2",
                    clock_sec=28,
                    clock_direction="down",
                    confidence="medium",
                ),
                event("shot", "two", actor="a", outcome="goal", assist="p", keeper="k"),
                event("shot", "maybe", "B", outcome=None),
                event("shootout", "kick", "B", actor="k", outcome="goal", period="SO"),
                event("scoreboard", "reg", None, at=3, unit="goals", score=[1, 0], final=True),
                event("scoreboard", "so", None, at=4, unit="shootout", score=[3, 4], final=True),
                coverage("shot"),
            ],
            through=g.end,
        )
        data = table(g)
        self.assertEqual(["one"], data["player.d"]["saves"]["counted"])
        self.assertNotIn("saves", data["player.k"])
        self.assertEqual(["two"], data["player.p"]["assists"]["counted"])
        self.assertEqual(1, data["team.A"]["goals"]["value"])
        self.assertIsNone(data["team.B"]["goals"]["value"])
        self.assertEqual(["maybe"], data["team.B"]["goals"]["unknown"])
        self.assertEqual(1, data["team.B"]["shootoutGoals"]["value"])
        exported = tagged.build(g, data)
        self.assertEqual({"a": 1, "b": 0}, exported["game"]["recordedScore"])
        self.assertEqual(["reg"], exported["game"]["recordedScoreFactIds"])
        self.assertFalse(any(m["comparison"] for m in exported["metrics"]))
        facts = {r["id"]: r for r in exported["facts"]}
        self.assertEqual(1, facts["one"]["time"]["filmSec"])
        self.assertIsNone(facts["one"]["gameTimeSec"])
        self.assertIn({"key": "clock_sec", "value": 28}, facts["one"]["attributes"])
        self.assertIn({"role": "saver", "personId": "d"}, facts["one"]["people"])
        self.assertIsNone(facts["so"]["scoreAfter"])
        self.assertIn(["a", "p"], g.checks()["same_jersey"])
        self.assertNotIn("actor_outside_shift", g.checks())
        with self.assertRaisesRegex(ValueError, "wrong side"):
            g.save([event("shot", "two", actor="a", outcome="goal", assist="d")])
        self.assertEqual(1, g.revision)
        g.save([event("shot", "one", actor="a", outcome="blocked")], remove=["two"])
        with Game(g.folder) as edited:
            revised = table(edited)
            self.assertEqual(0, revised["team.A"]["goals"]["value"])
            self.assertNotIn("saves", revised["player.d"])
            self.assertNotIn("assists", revised["player.p"])
            self.assertEqual(0, revised["team.B"]["saves"]["value"])
            self.assertEqual(1, len(edited.views))

    def test_opening_pull_can_share_a_frame_with_the_period_start(self):
        g = self.game("ultimate")
        g.save(
            [
                event("point_start", "a", outcome="person", period="Q1", at=1),
                event("period_start", "z", None, period="Q1", at=1),
                event("throw", "hold", at=1.4, outcome="goal"),
                event("point_start", "next", "B", outcome="zone", period="Q1", at=1.7),
                event("throw", "last", "B", at=1.91, outcome="away"),
                event("period_end", "horn", None, period="Q1", at=2),
                event("block", "caught", at=2.14, outcome="interception", action="last"),
                event("period_start", "p", None, period="Q2", at=3),
                event("point_start", "q", "B", outcome="zone", period="Q2", at=3),
                event("throw", "break", at=4, outcome="goal"),
            ],
            through=g.end,
        )
        data = table(g)
        a, b = data["team.A"], data["team.B"]
        self.assertEqual(["a"], a["holdRate"]["numerator"])
        self.assertIn("hold", a["holdRate"]["context"])
        self.assertEqual(["q"], a["breakRate"]["numerator"])
        self.assertEqual(["q"], b["holdRate"]["denominator"])
        self.assertEqual([], b["holdRate"]["numerator"])
        self.assertEqual(["next"], b["expiredPoints"]["counted"])
        self.assertEqual(["caught"], a["blocks"]["counted"])
        self.assertIn("last", a["blocks"]["context"])
        self.assertEqual(["last"], b["turnovers"]["counted"])

    def test_ultimate_one_throw_many_credits_and_no_double_turnover(self):
        g = self.game("ultimate")
        g.save(
            [
                person("a"),
                person("r", number=None),
                person("d", "B"),
                event("throw", "goal", actor="a", outcome="goal", receiver="r", dy=40),
                event("throw", "away", actor="a", outcome="away", dy=-5),
                event("block", "b", "B", "d", outcome="interception", action="away"),
                event("throw", "drop", actor="a", target="r", outcome="drop", dy=12),
                event("throw", "defensive", actor="a", interceptor="d", outcome="callahan"),
                event("throw", "unclear", actor="a", outcome=None, dy=None),
                event("loss", "loss", "B", actor="d", outcome="dropped_pull"),
                event("throw", "short", "B", outcome="complete", dy=0),
            ],
            through=g.end,
        )
        data = table(g)
        self.assertEqual(1, data["team.A"]["goals"]["value"])
        self.assertEqual(["defensive"], data["team.B"]["goals"]["counted"])
        self.assertEqual(["defensive"], data["player.d"]["goals"]["counted"])
        self.assertEqual(["goal"], data["player.a"]["assists"]["counted"])
        self.assertEqual(["goal"], data["player.r"]["goals"]["counted"])
        self.assertEqual(["drop"], data["player.r"]["turnovers"]["counted"])
        self.assertCountEqual(["defensive", "away"], data["player.a"]["turnovers"]["counted"])
        self.assertEqual(3, data["team.A"]["turnovers"]["value"])
        self.assertEqual(1, data["team.B"]["turnovers"]["value"])
        self.assertEqual(0.25, data["team.A"]["completionRate"]["value"])
        self.assertEqual(["unclear"], data["team.A"]["completionRate"]["unknown"])
        self.assertEqual(1, data["team.A"]["huckCompletion"]["value"])
        self.assertCountEqual(["defensive", "unclear"], data["team.A"]["huckCompletion"]["unknown"])
        self.assertEqual(1, data["team.B"]["completions"]["value"])
        self.assertEqual(1, data["team.B"]["receptions"]["value"])
        self.assertNotIn("receptions", data["player.d"])
        with self.assertRaisesRegex(ValueError, "invalid action"):
            g.save([], remove=["away"])
        with self.assertRaisesRegex(ValueError, "opposing loss"):
            g.save([event("throw", "away", actor="a", outcome="complete", receiver="r")])
        self.assertEqual(1, g.revision)
        g.save([event("throw", "away", actor="a", outcome="complete", receiver="r")], remove=["b"])
        self.assertEqual(2, table(g)["team.A"]["turnovers"]["value"])

    def test_partial_coverage_known_zero_unclear_and_unassigned_are_distinct(self):
        g = self.game("volleyball")
        g.save(
            [
                event("serve", "s", outcome=None),
                coverage("serve"),
                event("attack", "u", None, outcome="kill"),
                coverage("attack"),
                coverage("rally", "A", "partial"),
                event("decoy", "d", outcome=None, confidence="low"),
            ],
            through=g.end,
        )
        data = table(g)
        self.assertNotIn("rally", data["team.A"])
        wrong = data["team.B"]["serve"]
        self.assertEqual(0, wrong["value"])
        self.assertEqual(["scope_serve"], wrong["coverage"])
        self.assertTrue(wrong["exhaustive"])
        for who in ("team.A", "team.B"):
            self.assertIsNone(data[who]["attack"]["value"])
            self.assertFalse(data[who]["attack"]["exhaustive"])
            self.assertEqual(["u"], data[who]["attack"]["unknown"])
        for name in ("serve.ace", "decoy.held"):
            unknown = data["team.A"][name]
            self.assertEqual([], unknown["denominator"])
            self.assertIsNone(unknown["value"])
            self.assertFalse(unknown["exhaustive"])
        doc = tagged.build(g, data)
        facts = {r["id"]: r for r in doc["facts"]}
        self.assertEqual("judgment", facts["d"]["family"])
        self.assertEqual("event", facts["s"]["family"])
        self.assertEqual("low", facts["d"]["quality"][-1]["value"])
        self.assertEqual(1, len(facts["s"]["quality"]))
        self.assertTrue(all(c["contributions"] for c in doc["cells"]))
        self.assertNotIn("clock", g.gaps(g.end))
        self.assertFalse(any("goal" in k for k in g.checks()))

    def test_rally_owns_cross_team_actions_and_rejects_broken_edits(self):
        g = self.game("volleyball")
        g.save(
            [
                event("rally", "r", "B", end=3),
                person("a"),
                person("b", "B"),
                event("serve", "s", actor="a", phase="r", outcome="in"),
                event("attack", "win", "B", "b", phase="r", outcome="kill", at=2),
                event("story", "why", "A", action="win", counter="s", topic="block"),
            ],
            through=g.end,
        )
        for edit in (
            event("rally", "r", "B", end=1.8),
            event("attack", "win", "B", "b", phase="r", setter="a", outcome="kill"),
        ):
            with self.assertRaises(ValueError):
                g.save([edit])
        with self.assertRaises(ValueError):
            g.save([], remove=["r"])
        self.assertEqual(1, g.revision)
        doc = tagged.build(g, table(g))
        fact = next(r for r in doc["facts"] if r["id"] == "win")
        self.assertEqual([{"relation": "phase", "factId": "r"}], fact["links"])

    def test_excluded_intermission_is_neither_watchable_nor_claimed_as_coverage(self):
        game = self.game("ultimate", "--omit", 2, 3, wide=False)
        self.assertEqual([[0.5, 2], [3, 4.5]], game.assigned)
        self.assertEqual(2, game.chapter())
        v = {"crop": [0, 0, 192, 108], "frame_times": [1], "audio_seconds": 0}
        game.view(dict(v, start=0.5, end=2))
        game.save(
            [event("period_end", "horn", None, at=2, period="Q1"), coverage("pull", end=2)],
            through=2,
        )
        with Game(game.folder) as other:
            self.assertEqual(2, other.through)
            self.assertEqual(3, other.resume_at)
            self.assertIn("Continue at 3", analyst.prompt(other, 4.5, {}, None))
            self.assertEqual(4.5, other.chapter())
            self.assertEqual([[3, 4.5]], other.gaps(other.end)["wide"])
            with self.assertRaisesRegex(ValueError, "assigned"):
                other.save([event("pull", "forbidden", at=2.4, outcome="in")])
            with self.assertRaisesRegex(ValueError, "omitted"):
                other.save(
                    [event("coverage", "across", None, end=4, topic="pull", extent="tracked")]
                )
            with self.assertRaisesRegex(ValueError, "checkpoint"):
                other.save([], through=2.5)
            host = analyst.Tools(other, other.end, {"frames": 10, "views": 1})
            result = host.respond(
                "watch_film", {"start": 1.5, "end": 3.5, "fps": 1, "audio": True, "width": 128}
            )
            self.assertFalse(result["success"])
            self.assertEqual(1, len(other.views))
            other.view(dict(v, start=3, end=4.5, frame_times=[3]))
            pull = event("pull", "p", at=3.2, outcome="out")
            pull[7] = ["v2"]
            scope = coverage("pull", "A", at=3)
            scope[7] = ["v2"]
            other.save([pull, scope], through=4.5)
            self.assertTrue(other.done)
            data = table(other)
            self.assertTrue(data["team.A"]["pull"]["exhaustive"])
            self.assertNotIn("pull", data["team.B"])
            self.assertEqual(
                [{"startSec": 0.5, "endSec": 2}, {"startSec": 3, "endSec": 4.5}],
                tagged.build(other, data)["game"]["filmSpans"],
            )
            self.assertEqual((3, 4.5), export.clip_window(other, other.rows["p"])[:2])
            self.assertEqual((0.5, 2), export.clip_window(other, other.rows["horn"])[:2])
            public = self.root / "split.json"
            public.write_text(json.dumps(tagged.build(other, data)))
            replay = json.loads(exercise("explain", public, "team.A", "pull", "--replays"))
            self.assertEqual("astra.teams.sport.ultimate.pull", replay["metric"])
            (actual,) = replay["evidence"]
            self.assertEqual(("p", [3, 4.5]), (actual["id"], actual["watch"]))
            missed = json.loads(exercise("explain", public, "team.A", "pull.in", "--replays"))
            self.assertEqual(0, missed["measurement"]["value"])
            self.assertEqual(["denominator"], missed["evidence"][0]["roles"])
            # When no pulls were observed, coverage supports the zero count.
            other.save([], remove=["p"])
            public.write_text(json.dumps(tagged.build(other, table(other))))
            empty = json.loads(exercise("explain", public, "team.A", "pull", "--replays"))
            self.assertEqual(0, empty["measurement"]["value"])
            windows = {r["id"]: r["watch"] for r in empty["evidence"] if "coverage" in r["roles"]}
            self.assertEqual([0.5, 2], windows["scope_pull"])
            self.assertEqual([3, 4.5], windows["scope_pullA"])
        with self.assertRaisesRegex(ValueError, "different setup"):
            prepare(game.folder, self.film, "--chapter", 4, "--sport", "ultimate")

    def test_an_interim_scoreboard_is_not_a_final_score(self):
        g = self.game("soccer", "--initial", 0, 0)
        g.save(
            [
                event("scoreboard", "mid", None, score=[2, 0], unit="goals"),
                event("scoreboard", "uncertain", None, at=2, score=[3, 0], unit=None, final=True),
            ]
        )
        doc = tagged.build(g, table(g))
        self.assertIsNone(doc["game"]["recordedScore"])
        self.assertFalse(any(r["scoreAfter"] for r in doc["facts"]))
        self.assertIn({"key": "score_a", "value": 2}, doc["facts"][0]["attributes"])
        self.assertIn("final_points_unknown", [i["code"] for i in doc["issues"]])

    def test_a_double_block_counts_once_for_the_team(self):
        g = self.game("volleyball")
        a = event("attack", "block", actor="a", outcome="blocked", blocker=["b", "c"])
        g.save([person("a"), person("b", "B"), person("c", "B", "00"), a], through=g.end)
        data = table(g)
        for key in ("team.B", "player.b", "player.c"):
            self.assertEqual(1, data[key]["blocks"]["value"])
            self.assertEqual(["block"], data[key]["blocks"]["counted"])
        doc = tagged.build(g, data)
        hit = next(r for r in doc["facts"] if r["id"] == "block")
        self.assertEqual(
            ["b", "c"], [p["personId"] for p in hit["people"] if p["role"] == "blocker"]
        )
        self.assertEqual(1, data["team.A"]["attack"]["value"])
        with self.assertRaisesRegex(ValueError, "blocker"):
            g.save([event("attack", "block", actor="a", outcome="blocked", blocker=["b", "b"])])
        with self.assertRaisesRegex(ValueError, "missing person"):
            g.save([], remove=["c"])
        g.save([event("attack", "block", actor="a", outcome="blocked", blocker=["b", None])])
        self.assertEqual(1, table(g)["team.B"]["blocks"]["value"])
        self.assertNotIn("blocks", table(g)["player.c"])

    def test_new_question_without_the_model_media_or_edits(self):
        g = self.game("soccer")
        g.save(
            [
                person("p"),
                event("shot", "s", actor="p", outcome="saved", route="corner"),
                event("shot", "u", outcome="off", route=None),
                event("shot", "t", outcome="off", route="transition"),
                coverage("shot"),
            ],
            through=g.end,
        )
        counts = self.home / "later.json"
        counts.write_text(
            json.dumps(
                {
                    "fromCorners": {
                        "event": "shot",
                        "where": {"route": "corner"},
                        "label": "Shots after corners",
                    },
                    "stoppedCorners": {
                        "event": "shot",
                        "where": {"route": "corner", "outcome": "saved"},
                        "label": "Stops on corner shots",
                        "credit": "saver",
                    },
                }
            )
        )
        before = (g.folder / "game.sqlite3").read_bytes()
        with (
            patch("tagging.analyst.check_source", side_effect=AssertionError),
            patch("tagging.codex.connection", side_effect=AssertionError),
        ):
            study = json.loads(exercise("study", g.folder, counts))
            why = json.loads(
                exercise("explain", g.folder, "team.A", "fromCorners", "--counts", counts)
            )
            replays = json.loads(
                exercise(
                    "explain", g.folder, "team.A", "fromCorners", "--counts", counts, "--replays"
                )
            )
        self.assertEqual([["counted"], ["unknown"]], [r["roles"] for r in replays["evidence"]])
        self.assertTrue(all(r["watch"] == [0.5, 4.5] for r in replays["evidence"]))
        self.assertNotIn("Private film notes.", json.dumps(replays))
        a = study["measurements"]["team.A"]["fromCorners"]
        self.assertEqual(["s"], a["counted"])
        self.assertEqual(["u"], a["unknown"])
        self.assertFalse(a["exhaustive"])
        self.assertEqual(1, study["measurements"]["team.B"]["stoppedCorners"]["value"])
        self.assertEqual(["t", "u"], study["measurements"]["team.B"]["stoppedCorners"]["context"])
        self.assertEqual(a, why["measurement"])
        self.assertEqual(["s", "u"], [r["id"] for r in why["evidence"]])
        self.assertEqual(before, (g.folder / "game.sqlite3").read_bytes())
        self.assertFalse((g.folder / "results").exists())
        counts.write_text('{"bad":{"event":"shot","where":{"route":"moon"},"label":"Shots"}}')
        with self.assertRaisesRegex(ValueError, "route"):
            exercise("study", g.folder, counts)

    def test_conflict_and_estimate_are_not_a_direct_final_score(self):
        g = self.game("soccer")
        g.save(
            [
                event(
                    "scoreboard",
                    "guess",
                    None,
                    score=[2, 0],
                    unit="goals",
                    basis="reconstructed",
                    final=True,
                ),
                event(
                    "scoreboard",
                    "maybe",
                    None,
                    score=[1, 0],
                    unit="goals",
                    tentative=True,
                    final=True,
                ),
                event("shot", "s", outcome="goal", private_scout="PRIVATE", absolute_score=True),
            ],
            through=g.end,
        )
        doc = tagged.build(g, table(g))
        self.assertIsNone(doc["game"]["recordedScore"])
        self.assertNotIn("PRIVATE", json.dumps(doc))
        self.assertNotIn("absolute_score", json.dumps(doc))
        self.assertEqual("PRIVATE", g.rows["s"].fields["private_scout"])
        g.save(
            [
                event("scoreboard", "one", None, at=3, score=[2, 1], unit="goals", final=True),
                event("scoreboard", "two", None, at=4, score=[1, 1], unit="goals", final=True),
            ]
        )
        self.assertEqual(["one", "two"], g.checks()["conflicting_final_scores"])
        doc = tagged.build(g, table(g))
        self.assertIsNone(doc["game"]["recordedScore"])
        self.assertTrue(all(r["scoreAfter"] is None for r in doc["facts"]))
        g.save([], remove=["two"])
        self.assertEqual({"a": 2, "b": 1}, tagged.build(g, table(g))["game"]["recordedScore"])

    def test_same_player_cells_after_inserting_an_earlier_shirt(self):
        g = self.game("soccer")
        g.save([person("z"), event("shot", "s", actor="z", outcome="off")], through=g.end)

        def ids():
            return {
                c["metricId"]: c["id"]
                for c in tagged.build(g, table(g))["cells"]
                if c["rowId"] == "player.z"
            }

        before = ids()
        self.assertTrue(before)
        g.save([event("person", "a", at=0.6, number="10")])
        self.assertEqual(before, ids())

    def test_mapped_export_refreshed_without_a_new_revision_and_local_record_survives_failure(self):
        g = self.game("soccer")
        g.save([event("shot", "s", outcome="off")], through=g.end)
        target = export.export_for_target(g, "game1", "run1", ["one", "two"])
        target.write_text('{"stale":true}')
        export.deliver(g)
        self.assertEqual("run1", json.loads(target.read_text())["run"]["id"])
        self.assertEqual(1, g.revision)
        g.save([event("shot", "s", outcome="goal")])
        with (
            patch("tagging.tagged.build", side_effect=ValueError("unsupported format")),
            self.assertRaisesRegex(ValueError, "unsupported"),
        ):
            export.deliver(g)
        self.assertFalse(target.exists())
        self.assertFalse((g.folder / "results/tagged-run.json").exists())
        self.assertEqual(
            1, read(g.folder, "stats.json")["measurements"]["team.A"]["goals"]["value"]
        )
        self.assertEqual("goal", read(g.folder, "record.json")["rows"][0]["fields"]["outcome"])
        self.assertIn("No current import file", (g.folder / "results/coaching.md").read_text())
        export.deliver(g)
        self.assertEqual("goal", json.loads(target.read_text())["facts"][0]["value"])

    def test_checkpoint_is_distinct_from_provisional_plays(self):
        g = self.game("soccer")
        g.save([event("shot", "future", at=3, outcome="goal")], through=2)
        export.deliver(g)
        self.assertEqual(["future"], read(g.folder, "stats.json")["provisional"])
        self.assertEqual([[0.5, 2]], g.status()["surveyed"])
        self.assertTrue(
            json.loads(exercise("explain", g.folder, "team.A", "goals"))["evidence"][0][
                "provisional"
            ]
        )
        self.assertIn("beyond the saved checkpoint", (g.folder / "results/coaching.md").read_text())
        g.save([], through=g.end)
        self.assertFalse(g.status()["provisional"])
        self.assertEqual([[0.5, 4.5]], g.status()["surveyed"])

    def test_provisional_scoreboard_only_settles_after_checkpoint(self):
        game = self.game("volleyball")
        game.save(
            [
                event(
                    "scoreboard",
                    "board",
                    None,
                    at=3,
                    unit="sets",
                    score=[3, 1],
                    basis="announced",
                    final=True,
                )
            ],
            through=2,
        )
        before = tagged.build(game, table(game))
        self.assertIsNone(before["game"]["recordedScore"])
        self.assertIsNone(before["facts"][0]["scoreAfter"])
        game.save([], through=4)
        after = tagged.build(game, table(game))
        self.assertEqual({"a": 3, "b": 1}, after["game"]["recordedScore"])

    def test_no_measurement_without_evidence(self):
        g = self.game("soccer")
        g.save([event("shot", "s", outcome="off")], through=g.end)
        data = table(g)
        data["team.A"]["shot"]["counted"] = []
        with self.assertRaisesRegex(ValueError, "measurement evidence"):
            tagged.build(g, data)
