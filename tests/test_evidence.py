"""Checkpoints, role assignments and partial measurements must survive corrections."""

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from test_sports import event, person

from tagging import MODEL, VERSION
from tagging.analyst import Tools
from tagging.queries import explain, replay, study, trace
from tagging.record import Game
from tagging.sport import select
from tagging.stats import table


class Evidence(unittest.TestCase):
    def test_wider_rewatch_keeps_unknown_clock_and_never_crosses_breaks(self):
        from tagging.timeline import clock_search

        g = self.game("soccer")
        self.assertIsNone(g.status()["clock_search"])
        g.save([], through=5)
        self.assertEqual([[0, 5]], Tools(g, 5, {}).read_record("status")["clock_search"])

        def clock(a, b, state="stopped", **fields):
            return g.parse_row(event("clock", "c", None, at=a, end=b, state=state, **fields), 60)

        rows = [
            clock(0, 7),
            clock(7, 10, None),
            clock(10, 18),
            clock(18, 20, "running"),
            clock(25, 32, tentative=True),
            clock(32, 41, confidence="low"),
            clock(41, 49),
        ]
        self.assertEqual(
            [[5, 12], [16, 20], [25, 43], [47, 60]], clock_search([[0, 20], [25, 60]], rows)
        )
        self.assertEqual([], clock_search([[0, 7]], rows))

    def test_corrected_and_withdrawn_evidence_is_findable_without_counting_it(self):
        g = self.game("soccer")
        g.save([person("marker"), event("shot", "s", outcome="saved")], through=5)
        g.write("begin", {"model": "example", "focus": "Which player stepped out?"})
        links = [{"relation": "challenged", "id": "s"}]
        r = event("read", "response", actor="marker", topic="close", links=links, step="yes")
        g.save([r])
        g.write("end", {"status": "saved"})
        g.save([person("marker", number="16"), event("shot", "s", outcome="goal")])
        tool = Tools(g, 5, {})
        self.assertEqual(["marker", "s"], g.updated_links(g.rows["response"]))
        for target in ("s", "marker"):
            self.assertEqual(1, tool.read_record("read", linked_to=target)["total"])
        self.assertEqual(links, replay(g, g.rows["response"])["links"])
        g.save([event("read", "response", topic="close", step=None)])
        g.save([], remove=["response"])
        with Game(g.folder) as reopened:
            tool = Tools(reopened, 5, {})
            log = tool.read_record("history", id="response")
            self.assertEqual([2, 4, 5], [v["source"]["revision"] for v in log["rows"]])
            self.assertEqual("Which player stepped out?", log["rows"][0]["source"]["question"])
            self.assertEqual(r, log["rows"][0]["row"])
            self.assertIsNone(log["rows"][1]["row"][6]["step"])
            self.assertIsNone(log["rows"][2]["row"])
            record = trace(reopened, "response")
            self.assertTrue(record["withdrawn"])
            self.assertEqual("yes", record["history"][0]["row"]["fields"]["step"])
            self.assertIsNone(record["history"][-1]["row"])
            self.assertEqual(0, tool.read_record("read", topic="close")["total"])
            self.assertNotIn("read.close", explain(reopened, "team.A", None)["metrics"])

    def test_followup_can_protect_all_preexisting_rows_across_saves(self):
        g = self.game()
        g.save([self.clock(), event("read", "prior", topic="approach")], through=5)
        tool = Tools(g, 5, {}, new_reads=True)
        original = dict(g.rows)
        new = event("read", "new", topic="answer", action="prior")

        def save(*rows, remove=None):
            payload = {"edits": json.dumps(rows), "remove": remove or []}
            return tool.respond("save_record", payload)["success"]

        self.assertFalse(save(new, event("read", "prior", topic="replacement")))
        self.assertFalse(save(new, remove=["prior"]))
        self.assertFalse(save(event("goal", "other", outcome="good")))
        self.assertEqual(1, g.revision)
        self.assertEqual(original, g.rows)
        self.assertTrue(save(new))
        self.assertTrue(save(event("read", "new", topic="answer", action="prior", reply="hold")))
        self.assertTrue(save(remove=["new"]))
        self.assertEqual(original, g.rows)

    def test_same_defender_question_keeps_unknowns_and_the_return_cue(self):
        game = self.game()
        game.config["run_id"] = "test"
        rule = Path(__file__).resolve().parents[1] / "examples" / "after-step.json"

        def exchange(key, joint, close, yielded, **extra):
            return event(
                "read",
                key,
                topic="contest_sequence",
                joint=joint,
                close_any=close,
                yields_after=yielded,
                **extra,
            )

        game.save(
            [
                self.clock(),
                person("first"),
                exchange("back", "yes", "yes", "yes", actor="first", close_at=1, yield_at=2),
                exchange("stays", "yes", "yes", "no"),
                exchange("lost", "yes", "yes", None),
                exchange("doubt", None, "yes", "yes"),
                exchange("held", "yes", "no", None),
                exchange("other", "no", "yes", "yes"),
            ],
            through=5,
        )
        stat = study(game, rule)["measurements"]["team.A"]["gaveGround"]
        self.assertEqual(["back"], stat["numerator"])
        self.assertEqual(["back", "stays"], stat["denominator"])
        self.assertCountEqual(["doubt", "lost"], stat["unknown"])
        self.assertEqual(["doubt"], stat["eligibilityUnknown"])
        self.assertFalse(stat["exhaustive"])
        result = explain(game, "team.A", "gaveGround", rule, replays=True)
        rows = {row["id"]: row for row in result["evidence"]}
        self.assertEqual({"back", "stays", "lost", "doubt"}, rows.keys())
        self.assertEqual("first", rows["back"]["actor"])
        self.assertEqual({"close_at": 1, "yield_at": 2}, rows["back"]["cues"])

    def test_later_question_can_find_and_recount_a_previous_read(self):
        g = self.game("soccer")
        g.config["run_id"] = "test"
        g.save([event("shot", "s", outcome="goal", route="corner"), self.track("shot")], through=5)
        g.write("begin", {"model": "example", "focus": "Who stepped out?"})
        g.save(
            [
                event("read", "r", "B", topic="guard", action="s", step="yes", close_at=0.9),
                event("read", "u", "B", topic="guard", step=None),
                event("read", "n", "B", topic="guard", step="no", at=4),
                event("read", "other", "B", topic="wing", step="yes", at=2),
                event("read", "gap", None, topic="gap", at=2),
            ]
        )
        g.write("end", {"status": "saved"})
        keys = explain(g, "team.B", None)["metrics"]
        self.assertIn("read.guard", keys)
        self.assertNotIn("read.guard", table(g)["team.B"])
        result = explain(g, "team.B", "read.guard")
        self.assertEqual(3, result["measurement"]["value"])
        self.assertEqual("Who stepped out?", result["sources"][1]["question"])
        self.assertEqual({"revision": 2, "attempt": 1}, result["evidence"][0]["saved"])
        self.assertEqual("s", result["evidence"][0]["fields"]["action"])
        replay_only = explain(g, "team.B", "read.guard", replays=True)
        self.assertEqual({"close_at": 0.9}, replay_only["evidence"][0]["cues"])
        self.assertNotIn("Who stepped out?", json.dumps(replay_only))
        file = g.folder / "counts.json"
        spec = {
            "close": {"label": "Closed", "event": "read.guard", "where": {"step": "yes"}},
            "cornerShot": {"label": "Corner", "event": "shot", "where": {"route": "corner"}},
        }
        file.write_text(json.dumps(spec))
        data = study(g, file)["measurements"]
        self.assertFalse(data["team.A"]["cornerShot"]["exhaustive"])  # gap still applies
        value = data["team.B"]["close"]
        self.assertFalse(value["exhaustive"])
        self.assertEqual(["r"], value["counted"])
        self.assertEqual(["u"], value["unknown"])
        self.assertEqual(
            ["r", "u"], [r["id"] for r in explain(g, "team.B", "close", file)["evidence"]]
        )
        spec["close"]["where"]["step"] = "typo"
        file.write_text(json.dumps(spec))
        with self.assertRaisesRegex(ValueError, "step"):
            study(g, file)
        with Game(g.folder) as reopened:
            host = Tools(reopened, 5, {})
            batch = host.read_record("read", topic="guard")
            self.assertEqual(["r", "u", "n"], [r.id for r in batch["rows"]])
            self.assertEqual(1, host.read_record("read", topic="guard", linked_to="s")["total"])
            with self.assertRaisesRegex(ValueError, "topic"):
                host.read_record("views", topic="guard")
            self.assertEqual(
                "Who stepped out?", host.read_record("read", id="r")["source"]["question"]
            )
            self.assertEqual(
                3, host.read_record("stats", subject="team.B", metric="read.guard")["total"]
            )
            reopened.save(
                [event("read", "r", "B", topic="guard", action="s", step="no")], remove=["u"]
            )
            self.assertEqual({"revision": 3, "attempt": 0}, reopened.origin("r"))
            self.assertNotIn("u", reopened.origins)

    def test_followup_fraction_keeps_denominator_and_both_kinds_of_doubt(self):
        g = self.game("soccer")
        g.config["run_id"] = "test"
        rows = [
            ("a", "yes", "yes"),
            ("b", "yes", "no"),
            ("c", "yes", None),
            ("d", None, "yes"),
            ("e", "no", "yes"),
        ]
        g.save(
            [event("shot", "s", outcome="goal")]
            + [
                event(
                    "read",
                    i,
                    "B",
                    action="s",
                    topic="guard",
                    joint=j,
                    close_any=c,
                    far_step=None,
                    threw="no",
                )
                for i, j, c in rows
            ],
            through=5,
        )
        path = g.folder / "counts.json"
        spec = {"label": "Step share", "event": "read.guard", "where": {"joint": "yes"}}

        def assess(share):
            path.write_text(json.dumps({"rate": {**spec, "share": share}}))
            return explain(g, "team.B", "rate", path, replays=True)

        result = assess({"close_any": "yes"})
        self.assertEqual(0.5, result["measurement"]["value"])
        self.assertFalse(result["measurement"]["exhaustive"])
        self.assertEqual(
            {
                "a": ["numerator", "denominator"],
                "b": ["denominator"],
                "c": ["unknown"],
                "d": ["eligibilityUnknown", "unknown"],
            },
            {r["id"]: r["roles"] for r in result["evidence"]},
        )
        self.assertEqual({"s"}, {r["action"] for r in result["evidence"]})
        self.assertEqual(0, assess({"threw": "yes"})["measurement"]["value"])
        self.assertIsNone(assess({"far_step": "yes"})["measurement"]["value"])
        for bad in ({}, None, {"cose_any": "yes"}, {"joint": "yes"}, {"close_any": "maybe"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                assess(bad)

    def test_repeated_followups_can_be_separated_and_changed_sources_flagged(self):
        g = self.game("soccer")
        g.config["run_id"] = "test"
        g.save([event("shot", "source", outcome="saved")], through=5)
        for number, choice in enumerate(["yes", "no"], 1):
            g.write("begin", {"model": "test", "focus": "How did the pair respond?"})
            g.save(
                [event("read", f"watch{number}", "B", action="source", topic="pair", step=choice)]
            )
            g.write("end", {"status": "saved"})
        path = g.folder / "study.json"

        def query(attempt):
            spec = {
                "label": "Steps",
                "event": "read.pair",
                "share": {"step": "yes"},
                "attempt": attempt,
            }
            path.write_text(json.dumps({"steps": spec}))
            return explain(g, "team.B", "steps", path)

        first = query(1)
        self.assertEqual(1, first["measurement"]["value"])
        self.assertEqual(["watch1"], first["measurement"]["denominator"])
        self.assertEqual(0, query(2)["measurement"]["value"])
        self.assertEqual(2, query(2)["definition"]["attempt"])
        self.assertNotIn("linkedRowsEditedLater", first["evidence"][0])
        for invalid in (0, 3, True, "watch1"):
            with self.subTest(attempt=invalid), self.assertRaises(ValueError):
                query(invalid)
        g.save([event("shot", "source", outcome="goal")])
        self.assertEqual(["source"], query(1)["evidence"][0]["linkedRowsEditedLater"])
        rec = Tools(g, 5, {}).read_record("read", id="watch2")
        self.assertEqual(["source"], rec["linkedRowsEditedLater"])
        self.assertEqual("no", rec["rows"][0].fields["step"])

    def test_replay_at_break_cannot_cross_unassigned_film(self):
        g = self.game("soccer")
        g.omitted = [[2, 3]]
        last = g.parse_row(event("period_end", "last", None, at=2), 5)
        first = g.parse_row(event("read", "first", topic="return", at=3, late_at=1.5), 5)
        self.assertEqual([0, 2], replay(g, last)["watch"])
        self.assertEqual([3, 5], replay(g, first)["watch"])
        self.assertNotIn("cues", replay(g, first))

    def test_replays_use_new_timed_fields_without_a_change_to_sport_code(self):
        g = self.game("soccer")
        row = event("shot", "s", at=3, outcome="goal", draw_at=1.7, invalid_at=9)
        result = replay(g, g.parse_row(row, 5))
        self.assertEqual({"draw_at": 1.7}, result["cues"])
        self.assertEqual(3, result["at"])

    def test_defending_beater_reply_follows_the_attack_in_replays(self):
        g = self.game()
        pressure = {"pressure_code": "11110-", "b_at": 1.5, "q_at": 3.5}

        def half(at):
            return event(
                "half",
                "h",
                at=1,
                end=4,
                **pressure,
                beater_reply="split",
                reply_at=at,
                phase_end="reset",
            )

        g.save([self.clock(), half(1.8)], through=5)
        play = explain(g, "team.A", "sharedPressure", replays=True)["evidence"][0]
        self.assertEqual(1.5, play["at"])
        self.assertEqual({"b_at": 1.5, "q_at": 3.5, "reply_at": 1.8}, play["cues"])
        self.assertNotIn("fields", play)
        self.assertNotIn("note", play)
        early = replay(g, g.parse_row(half(1.4), 5))
        self.assertEqual(1.4, early["at"])
        self.assertEqual(1.5, early["cues"]["b_at"])
        for t in (None, False, 0.9, 4.1):
            row = g.parse_row(half(t), 5)
            self.assertNotIn("reply_at", replay(g, row)["cues"])
        for t, cue in ((2.2, 2.2), (4, 1), (None, 1)):
            row = event("half", "only", at=1, end=4, pressure_code="1111??", reply_at=t)
            parsed = g.parse_row(row, 5)
            self.assertEqual(cue, replay(g, parsed)["at"])
            self.assertEqual(cue, g.sport.cue_time(parsed))

    def test_followup_keeps_positive_comparison_and_unresolved_windows_separate(self):
        g = self.game()
        g.save(
            [
                self.clock(),
                event("half", "yes", at=0, end=1, pressure_code="11110-", b_at=0.3, q_at=0.7),
                event("half", "no", at=1, end=2, pressure_code="11100-"),
                event("half", "maybe", at=2, end=4, pressure_code="11????"),
                event("read", "r1", "B", at=0.8, phase="yes", topic="pair"),
            ],
            through=5,
        )
        host = Tools(g, 5, {})
        self.assertIn("sharedPressure", host.read_record("stats", subject="team.A")["rows"])

        def query():
            return host.read_record("stats", subject="team.A", metric="sharedPressure")

        result = query()
        self.assertEqual(3, result["total"])
        yes, no, maybe = result["rows"]
        self.assertEqual(["numerator", "denominator"], yes["roles"])
        self.assertEqual(["denominator"], no["roles"])
        self.assertEqual(["unknown"], maybe["roles"])
        self.assertEqual([0, 5], yes["watch"])
        self.assertEqual((0, 0.3, 1), (yes["start"], yes["at"], yes["end"]))
        self.assertEqual({"b_at": 0.3, "q_at": 0.7}, yes["cues"])
        self.assertNotIn("note", yes)
        self.assertNotIn("fields", yes)
        linked = host.read_record("all", linked_to="yes")
        self.assertEqual(["r1"], [r.id for r in linked["rows"]])
        self.assertEqual("Private film notes.", linked["rows"][0].note)
        self.assertEqual(1, g.revision)
        g.save([event("half", "yes", at=0, end=1, pressure_code="11000-")])
        self.assertEqual(["denominator"], query()["rows"][0]["roles"])
        self.assertEqual(2, query()["revision"])

    def test_replay_index_pages_and_tracks_both_sides_of_a_player_link(self):
        g = self.game("ultimate")
        g.save(
            [person("a"), person("b")]
            + [
                event(
                    "throw", f"t{i:02}", actor="a", at=1 + i / 20, receiver="b", outcome="complete"
                )
                for i in range(63)
            ]
        )
        host = Tools(g, 5, {})
        for player in ("a", "b"):
            self.assertEqual(63, host.read_record("throw", linked_to=player)["total"])
        page = host.read_record("stats", subject="team.A", metric="throw")
        self.assertEqual(60, page["next"])
        tail = host.read_record("stats", subject="team.A", metric="throw", offset=page["next"])
        self.assertEqual(["t60", "t61", "t62"], [r["id"] for r in tail["rows"]])
        self.assertIsNone(tail["next"])
        self.assertTrue(all(r["provisional"] for r in page["rows"]))
        self.assertIn("views", explain(g, "team.A", "throw")["evidence"][0])
        with self.assertRaises(ValueError):
            host.read_record("stats", subject="player.nope")
        with self.assertRaises(ValueError):
            host.read_record("stats", subject="team.A", metric="throw", start=2)
        with self.assertRaises(ValueError):
            host.read_record("read", linked_to="none")

    def game(self, sport="quadball", gap=False):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        g = Game(
            Path(work.name),
            {
                **select(sport),
                "chapter": 5,
                "range": [0, 5],
                "version": VERSION,
                "model": MODEL,
                "rules": "unspecified",
                "media": {"width": 80, "height": 60, "sound": False},
            },
        )
        self.addCleanup(g.db.close)
        g.view(
            {
                "start": 0,
                "end": 5,
                "frame_times": [0, 1, 3, 4],
                "audio_seconds": 0,
                "picture_spans": [[0, 2], [3, 5]] if gap else [[0, 5]],
                "crop": [0, 0, 80, 60],
            }
        )
        return g

    def clock(self):
        return event("clock", "clock", None, at=0, end=5, state="running")

    def track(self, topic):
        return event("coverage", "scope", None, at=0, end=5, topic=topic, extent="tracked")

    def test_unreadable_picture_does_not_support_an_exhaustive_zero(self):
        for sport, topic in (("quadball", "goals"), ("soccer", "shot")):
            with self.subTest(sport=sport):
                g = self.game(sport, gap=True)
                gap = event(
                    "coverage", "cut", None, at=2, end=3, topic="picture", extent="unreadable"
                )
                g.save([gap, self.track(topic), self.clock()], through=5)
                self.assertTrue(g.done)
                self.assertNotIn(topic, table(g)["team.A"])
                self.assertEqual(["cut"], g.checks()["picture_unavailable"])

    def test_removing_the_only_explanation_for_a_hole_requires_real_pictures(self):
        g = self.game(gap=True)
        gap = event("coverage", "cut", None, at=2, end=3, topic="picture", extent="unreadable")
        g.save([gap, self.clock()], through=5)
        with Game(g.folder) as other:
            with self.assertRaisesRegex(ValueError, "wide views"):
                other.save([], remove=["cut"])
            self.assertEqual(1, other.revision)
            other.view(
                {
                    "start": 2,
                    "end": 3,
                    "frame_times": [2],
                    "crop": [0, 0, 80, 60],
                    "audio_seconds": 0,
                }
            )
            other.save([], remove=["cut"])
            self.assertEqual({}, {k: v for k, v in other.gaps(5).items() if v})

    def test_uncertain_attribution_reaches_both_count_and_rate(self):
        g = self.game()
        g.save(
            [
                self.clock(),
                self.track("actions"),
                person("a"),
                event("pass", "yes", actor="a", outcome="complete", ball="quaffle"),
                event("pass", "uncertain", None, outcome="incomplete", ball="quaffle"),
                event("pass", "other", None, outcome="complete", ball="bludger"),
            ],
            through=5,
        )
        data = table(g)
        for who in ("team.A", "player.a"):
            for key in ("passes", "passCompletion", "quafflePassCompletion"):
                detail = data[who][key]
                self.assertFalse(detail["exhaustive"], key)
                self.assertIn("uncertain", detail["unknown"])
            rate = data[who]["quafflePassCompletion"]
            self.assertEqual(["uncertain"], rate["unknown"])
            self.assertEqual(["yes"], rate["denominator"])
        self.assertIsNone(data["team.B"]["passCompletion"]["value"])

    def test_related_edits_are_independent_of_batch_order(self):
        action = event("pass", "pass", None, "b", outcome="complete")
        decision = event("decision", "choice", "A", action="pass", chance="high", risk="medium")
        for pair in ([decision, action], [action, decision]):
            with self.subTest(first=pair[0][0]):
                g = self.game()
                with self.assertRaisesRegex(ValueError, "team|side"):
                    g.save([person("b", "B"), *pair])
                self.assertEqual(0, g.revision)
                self.assertFalse(g.rows)

    def test_check_unedited_dependents_when_a_play_changes_side(self):
        g = self.game()
        g.save(
            [
                event("pass", "pass", outcome="complete"),
                event("decision", "choice", action="pass", chance="high", risk="medium"),
            ]
        )
        with self.assertRaisesRegex(ValueError, "team|side"):
            g.save([event("pass", "pass", "B", outcome="complete")])
        self.assertEqual("A", g.rows["pass"].side)

    def test_do_not_open_an_experimental_journal_as_an_empty_completed_quadball_game(self):
        g = self.game()
        with closing(sqlite3.connect(g.folder / "game.sqlite3")) as db, db:
            data = {
                "through": 5,
                "summary": "done",
                "edits": [],
                "remove": [],
                "facts": [["throw"]],
                "retire": [],
            }
            db.execute("INSERT INTO journal VALUES ('now','save',?)", (json.dumps(data),))
        with self.assertRaisesRegex(ValueError, "journal|format"), Game(g.folder):
            pass

    def test_score_from_both_sides_is_one_incident_in_either_order(self):
        for reverse in (True, False):
            g = self.game("ultimate")
            plays = [
                event("throw", "t", actor="a", outcome="callahan"),
                event("block", "b", "B", "d", outcome="callahan", action="t"),
            ]
            g.save(
                [person("a"), person("d", "B"), *(reversed(plays) if reverse else plays)], through=5
            )
            stats = table(g)
            for subject, key in (
                ("team.A", "turnovers"),
                ("team.B", "goals"),
                ("team.B", "blocks"),
                ("player.d", "goals"),
                ("player.d", "blocks"),
            ):
                cell = stats[subject][key]
                self.assertEqual(["t"], cell["counted"])
                self.assertEqual(["b"], cell["context"])
                self.assertEqual(1, cell["value"])
            self.assertEqual(0, stats["team.A"]["assists"]["value"])
            g.save(
                [
                    person("e", "B", "04"),
                    event("throw", "t", actor="a", outcome="callahan", interceptor="e"),
                ]
            )
            self.assertEqual(["t"], g.checks()["conflicting_interceptor"])
            self.assertEqual(1, table(g)["team.B"]["goals"]["value"])
            for subject in ("player.d", "player.e"):
                self.assertNotIn("goals", table(g)[subject])

    def test_no_preassist_across_two_stalls_and_no_scoreless_point_across_gap(self):
        game = self.game("ultimate")
        game.save(
            [
                person("a"),
                person("b", "A", "5"),
                event("point_start", "p", at=0, outcome=None),
                event(
                    "throw",
                    "first",
                    actor="a",
                    outcome="complete",
                    receiver="b",
                    dy=-5,
                    resolution_yd=5,
                ),
                event("loss", "l1", at=1.2, outcome="stall"),
                event("loss", "l2", "B", at=1.5, outcome="stall"),
                event(
                    "throw",
                    "final",
                    actor="b",
                    at=2,
                    outcome="goal",
                    receiver="a",
                    dy=15,
                    resolution_yd=5,
                ),
                event("point_start", "late", "B", at=3, outcome="person"),
                event("read", "gap", None, at=4, topic="gap"),
                event("period_end", "horn", None, at=5),
            ],
            through=5,
        )
        stats = table(game)
        self.assertNotIn("preAssists", stats["team.A"])
        self.assertEqual(10, stats["team.A"]["estimatedCompletedYards"]["value"])
        self.assertEqual(["late"], stats["team.B"]["unresolvedPoints"]["counted"])
        self.assertEqual([], stats["team.B"]["expiredPoints"]["counted"])
        self.assertEqual(["gap", "horn"], stats["team.B"]["unresolvedPoints"]["context"])
        game.save([], remove=["l1", "l2", "gap"])
        stats = table(game)
        self.assertEqual(["first"], stats["player.a"]["preAssists"]["context"])
        self.assertEqual(["late"], stats["team.B"]["expiredPoints"]["counted"])
        game.save([], remove=["late"])
        game.save([event("throw", "dup", at=4, outcome="goal")])
        self.assertEqual(["p"], game.checks()["multiple_scores_in_point"])
        self.assertIsNone(table(game)["team.A"]["holdRate"]["value"])
        self.assertEqual(2, table(game)["team.A"]["goals"]["value"])

    def test_unresolved_yards_are_not_zero_and_impossible_clock_is_not_converted(self):
        game = self.game("ultimate")
        game.config["rules"] = "ufa"
        game.save(
            [
                event(
                    "throw",
                    "unread",
                    outcome="complete",
                    period="OT",
                    clock_sec=360,
                    clock_direction="down",
                )
            ],
            through=5,
        )
        self.assertEqual(["unread"], game.checks()["clock_outside_period"])
        self.assertEqual(360, game.rows["unread"].fields["clock_sec"])
        yards = table(game)["team.A"]["estimatedCompletedYards"]
        self.assertIsNone(yards["value"])
        self.assertEqual(["unread"], yards["unknown"])

    def test_pressure_reversal_survives_and_is_marked_disputed(self):
        game = self.game()
        game.save(
            [
                self.clock(),
                event("half", "phase", at=0, end=5, pressure_code="111111", use_at=3.1, cover_at=3),
            ],
            through=5,
        )
        self.assertEqual("111111", game.rows["phase"].fields["pressure_code"])
        self.assertEqual(["phase"], game.checks()["opening_timing_conflict"])
        self.assertEqual(["phase"], table(game)["team.A"]["usedWhenOpen"]["unknown"])
