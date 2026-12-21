"""Offline failure cases for decisions a coach might make from this record."""

import contextlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_round_trip import make_film, prepare, read

from tagging import analyst, codex, experience, export, film, queries, tagged
from tagging.record import Game
from tagging.stats import table


def row(kind, key, at, end=None, side="A", actor=None, **fields):
    return [kind, key, at, end, side, actor, fields, ["v1"], "Fictional example"]


def track(topic, side="A"):
    return row("coverage", "scope_" + topic, 0, 5, side, topic=topic, extent="tracked")


class FieldCases(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.folder = self.root / "game"
        prepare(
            self.folder,
            make_film(self.root),
            "--start",
            0,
            "--end",
            5,
            "--chapter",
            600,
            "--rules",
            "mlq",
            "--initial",
            30,
            40,
        )
        self.g = Game(self.folder)
        self.addCleanup(self.g.db.close)

    def wide(self):
        self.g.view(
            {
                "start": 0,
                "end": 5,
                "crop": [0, 0, 192, 108],
                "frame_times": [0, 1, 2, 3, 4],
                "audio_seconds": 0,
            }
        )

    def finish(self, *entries):
        self.wide()
        self.g.save([row("clock", "c", 0, 5, None, state="running"), *entries], through=5)
        data = table(self.g)
        tagged.build(self.g, data)
        return data

    def test_late_fractional_chapters_keep_advancing(self):
        g = self.g
        g.start, g.end = 424.1, 4200
        for checkpoint in (424.1, 1024.1, 1624.1, 2224.1, 2824.1):
            g.through = checkpoint
            self.assertEqual(round(checkpoint + 600, 1), g.chapter())

    def test_interrupted_attempt_costs_frames_but_does_not_establish_coverage(self):
        contexts = []

        class Host:
            def limits(self):
                return {}

            def start(self, specs):
                pass

            def turn(self, prompt, tools, deadline):
                contexts.append(json.loads(prompt.rsplit("\n\n", 1)[1]))
                if len(contexts) == 1:
                    result = tools.respond(
                        "watch_film", {"start": 0, "end": 2, "fps": 5, "width": 128, "audio": True}
                    )
                    if not result["success"]:
                        raise AssertionError(result)
                raise InterruptedError

        with patch.object(codex, "connection", side_effect=lambda: contextlib.nullcontext(Host())):
            with self.assertRaises(InterruptedError):
                analyst.run(self.g, frames=20)
            with Game(self.folder) as reopened:
                self.assertEqual([[0, 2]], reopened.gaps(2)["wide"])
                with self.assertRaises(InterruptedError):
                    analyst.run(reopened)
        self.assertEqual([20, 10], [x["budget"]["frames"] for x in contexts])
        self.assertEqual([30, 40], contexts[1]["initial"])

    def test_fractional_seek_preserves_source_ticks_and_half_open_cutoff(self):
        path = self.root / "ticks.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=160x90:rate=30:duration=12",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-video_track_timescale",
                "15360",
                str(path),
            ],
            check=True,
        )
        meta = film.probe(path)

        def read(start, end):
            _, view = film.read(path, meta, start=start, end=end, fps=30, width=160, audio=False)
            return view["frame_times"]

        # All three seeks were made by viewers of shortened, silent clips.
        for start, stop, first, last in (
            (11.59, 11.866016, 348, 355),
            (11.82, 11.9, 355, 356),
            (11.32, 11.866016, 340, 355),
        ):
            stamps = read(start, stop)
            self.assertEqual(last - first + 1, len(stamps))
            for no, stamp in enumerate(stamps, first):
                self.assertAlmostEqual(no / 30, stamp, places=6)
        self.assertEqual([11.9], read(11.89999, 11.90001))
        self.assertEqual([7.4], read(7.4, 7.41))
        # A frame at 356/30 precedes the rounded decimal start below.
        with self.assertRaisesRegex(ValueError, "No frames"):
            read(11.866667, 11.9)
        with self.assertRaisesRegex(ValueError, "No frames"):
            read(11.89999, 11.9)
        with self.assertRaisesRegex(ValueError, "No frames"):
            read(11.90001, 11.91)

    def test_nonzero_stream_start_keeps_elapsed_film_time(self):
        path = self.root / "offset.mkv"
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=160x90:rate=10:duration=3",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-output_ts_offset",
                "8.5",
                str(path),
            ],
            check=True,
        )
        meta = film.probe(path)
        _, v = film.read(path, meta, start=1.0343, end=1.31, fps=10, width=160, audio=False)
        self.assertEqual([1.1, 1.2, 1.3], v["frame_times"])
        last = film.lead_in(path, meta, 1.0343, 1.3, self.root / "silent-start.mp4")
        self.assertEqual(1.2, last)

    def test_silent_lead_in_removes_the_cutoff_picture_and_source_metadata(self):
        src, dest = self.root / "answer.mp4", self.root / "question.mp4"
        film.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=black:size=128x72:rate=30:duration=4",
                "-vf",
                "drawbox=color=white:t=fill:enable='gte(t,2)'",
                "-metadata",
                "title=Fictional result",
                "-metadata:s:v",
                "handler_name=Fictional scorer",
                "-c:v",
                "libx264",
                str(src),
            ]
        )
        last = film.lead_in(src, film.probe(src), 1.57, 2, dest)
        self.assertEqual(59 / 30, last)
        description = film.run(
            ["ffprobe", "-v", "error", "-show_format", "-show_streams", str(dest)]
        )
        self.assertNotIn(b"Fictional", description)
        pixels = film.run(
            ["ffmpeg", "-v", "error", "-i", str(dest), "-pix_fmt", "gray", "-f", "rawvideo", "-"]
        )
        self.assertEqual(12 * 128 * 72, len(pixels))
        self.assertLess(max(pixels), 10)

    def test_picture_holes_and_unreadable_time(self):
        path = self.root / "hold.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=160x90:rate=30:duration=5",
                "-vf",
                "select='eq(n,0)+gte(t,3)'",
                "-fps_mode",
                "vfr",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                str(path),
            ],
            check=True,
        )
        meta = film.probe(path)
        with self.assertRaisesRegex(ValueError, "No frames"):
            film.read(path, meta, start=1, end=2, fps=2, width=160, audio=False)
        dest = self.root / "no-picture.mp4"
        with self.assertRaisesRegex(ValueError, "No frames"):
            film.lead_in(path, meta, 1, 2, dest)
        self.assertFalse(dest.exists())
        _, v = film.read(path, meta, start=0, end=5, fps=2, width=160, audio=False)
        self.assertEqual([[0, 0.5], [3, 5]], v["picture_spans"])
        self.assertEqual(5, len(v["frame_times"]))
        _, close = film.read(path, meta, start=3, end=4, fps=15, width=160, audio=False)
        self.assertEqual(15, len(close["frame_times"]))
        self.g.view(dict(v, field_view=True))
        self.assertEqual([[0.5, 3]], self.g.gaps(5)["wide"])
        self.g.save(
            [
                row("clock", "c", 0, 5, None, state=None),
                row("coverage", "gap", 0.5, 3, None, topic="picture", extent="unreadable"),
            ],
            through=5,
        )
        self.assertTrue(self.g.done)
        self.assertEqual("unreadable", tagged.build(self.g, table(self.g))["coverage"][0]["status"])

    def test_goals_people_unknown_outcomes_and_report(self):
        stats = self.finish(
            track("shots"),
            track("goals"),
            track("participation"),
            row("person", "p", 0, number="01"),
            row("person", "a", 0, number="07"),
            row("shift", "s", 0, 5, actor="p", position="keeper"),
            row(
                "shot",
                "make",
                1,
                side=None,
                actor="p",
                assist="a",
                position="keeper",
                outcome="goal",
                distance=[2, 4, 6],
            ),
            row("goal", "other", 2),
            *[
                row("shot", f"t{i}", 3 + i / 10, actor="p", outcome=outcome)
                for i, outcome in enumerate(("miss", "save", "block", None))
            ],
            row("scoreboard", "final", 4.7, side=None, score=[40, 40], final=True),
        )
        t, p = stats["team.A"], stats["player.p"]
        self.assertEqual(2, t["goals"]["value"])
        self.assertEqual(["make"], p["goals"]["counted"])
        self.assertFalse(p["goals"]["exhaustive"])
        self.assertFalse(p.get("minus", {}).get("exhaustive", False))
        self.assertEqual(2, p["plus"]["value"])
        self.assertEqual(1, stats["player.a"]["assists"]["value"])
        self.assertEqual(3, t["nonScoringAttempts"]["value"])
        self.assertEqual(["t3"], t["nonScoringAttempts"]["unknown"])
        self.assertFalse(t["nonScoringAttempts"]["exhaustive"])
        self.assertEqual("shots", t["shotMetres"]["topic"])
        self.assertEqual(
            "goal",
            next(f["value"] for f in tagged.build(self.g, stats)["facts"] if f["id"] == "make"),
        )
        for key in ("possible_duplicate_goal", "actor_outside_shift", "recorded_score_mismatch"):
            self.assertIn(key, self.g.checks())
        with self.assertRaisesRegex(ValueError, "team"):
            self.g.save([row("story", "bad", 1, side=None, topic="attack", action="make")])
        with self.assertRaisesRegex(ValueError, "outcome"):
            self.g.save([row("shot", "bad", 1, outcome="maybe")])

    def test_one_awarded_pull_among_resets_drives_the_score_and_credits(self):
        stats = self.finish(
            row("person", "p", 0, number="07"),
            row("shift", "ps", 0, 5, actor="p", position="seeker"),
            row("flag_catch", "reset", 1, actor="p", awarded=False, outcome="disallowed"),
            row("flag_catch", "other", 2, side="B", awarded=False),
            row("flag_catch", "award", 3, actor="p", awarded=True, outcome="good"),
            row("scoreboard", "final", 4, side=None, score=[65, 40], final=True),
        )
        for key in ("team.A", "player.p"):
            self.assertEqual(["award"], stats[key]["catches"]["counted"])
            self.assertEqual(["reset"], stats[key]["disallowedPulls"]["counted"])
        self.assertEqual(0, stats["team.B"]["catches"]["value"])
        self.assertFalse(stats["team.B"]["catches"]["exhaustive"])
        self.assertEqual(["other"], stats["team.B"]["catches"]["context"])
        self.assertNotIn("recorded_score_mismatch", self.g.checks())
        data = tagged.build(self.g, stats)
        self.assertEqual({"a": 65, "b": 40}, data["game"]["recordedScore"])
        self.assertEqual(["award"], [f["id"] for f in data["facts"] if f["kind"] == "flag_catch"])
        reset = next(f for f in data["facts"] if f["id"] == "reset")
        self.assertEqual("flag_pull", reset["kind"])
        self.assertEqual("disallowed", reset["value"])
        self.assertEqual("p", reset["people"][0]["personId"])
        zero = next(
            c
            for c in data["cells"]
            if c["rowId"] == "team.B" and c["metricId"].endswith(".observed.catches")
        )
        self.assertEqual(["other"], zero["contributions"][0]["evidence"]["factIds"])

    def test_unknown_flag_and_hoop_tally_stay_visible_without_becoming_points(self):
        stats = self.finish(
            track("flag"),
            row("flag_catch", "maybe", 0.6, awarded=None),
            row("flag_catch", "uncalled", 0.9, side="B"),
            row("scoreboard", "unknown", 1, side=None, score=[2, 1]),
            row("scoreboard", "points", 2, side=None, score=[20, 10], unit="points"),
            row("scoreboard", "hoops", 4, side=None, score=[3, 1], unit="goals", final=True),
        )
        self.assertIsNone(stats["team.A"]["catches"]["value"])
        self.assertEqual(["maybe"], stats["team.A"]["catches"]["unknown"])
        self.assertEqual(["maybe", "uncalled"], self.g.checks()["flag_award_unknown"])
        self.assertNotIn("recorded_score_mismatch", self.g.checks())
        doc = tagged.build(self.g, stats)
        self.assertIsNone(doc["game"]["recordedScore"])
        self.assertEqual([], doc["game"]["recordedScoreFactIds"])
        facts = {f["id"]: f for f in doc["facts"]}
        self.assertEqual(
            ["points"], [f["id"] for f in facts.values() if f["kind"] == "score_anchor"]
        )
        self.assertFalse(any(f["kind"] == "flag_catch" for f in facts.values()))
        self.assertIsNone(facts["hoops"]["scoreAfter"])
        attrs = {a["key"]: a["value"] for a in facts["hoops"]["attributes"]}
        self.assertEqual((3, 1, "goals"), (attrs["score_a"], attrs["score_b"], attrs["unit"]))
        for val in ("yes", 1):
            with self.assertRaisesRegex(ValueError, "awarded"):
                self.g.save([row("flag_catch", "bad", 2, awarded=val)])
        with self.assertRaisesRegex(ValueError, "disagree"):
            self.g.save([row("flag_catch", "bad", 2, awarded=True, outcome="disallowed")])

    def test_unmarked_score_in_an_unspecified_competition_needs_a_unit(self):
        self.g.config["rules"] = "unspecified"
        stats = self.finish(
            row("flag_catch", "old", 1, outcome="good"),
            row("flag_catch", "reset", 2, outcome="no_good"),
            row("scoreboard", "board", 4, side=None, score=[1, 2], final=True),
        )
        self.assertEqual(["old"], stats["team.A"]["catches"]["counted"])
        portable = tagged.build(self.g, stats)
        self.assertIsNone(portable["game"]["recordedScore"])
        self.assertEqual(1, sum(f["kind"] == "flag_catch" for f in portable["facts"]))
        self.g.save(
            [row("scoreboard", "board", 4, side=None, score=[35, 20], unit="points", final=True)]
        )
        self.assertEqual(
            {"a": 35, "b": 20}, tagged.build(self.g, table(self.g))["game"]["recordedScore"]
        )

    def test_missing_the_flag_and_losing_a_bludger_are_separate_from_quaffle_play(self):
        stats = self.finish(
            row("person", "p", 0, number="08"),
            row("attempt", "reach", 1, actor="p", ball="flag", outcome="missed"),
            row("attempt", "denied", 2, actor="p", outcome="denied"),
            row("attempt", "reach2", 2.1, side=None, ball="flag", outcome="missed"),
            row("turnover", "lost", 3, actor="p", ball="bludger", cause="strip"),
            row("turnover", "loose", 3.1, side=None, ball="bludger"),
            row("turnover", "badpass", 4, actor="p", ball="quaffle"),
        )
        for key in ("team.A", "player.p"):
            for name, expected in (
                ("nonScoringAttempts", "denied"),
                ("denied", "denied"),
                ("turnovers", "badpass"),
                ("flagReaches", "reach"),
                ("bludgerTurnovers", "lost"),
            ):
                self.assertEqual([expected], stats[key][name]["counted"])
            self.assertNotIn("unknown", stats[key]["nonScoringAttempts"])
            self.assertNotIn("unknown", stats[key]["turnovers"])
            self.assertEqual(["reach2"], stats[key]["flagReaches"]["unknown"])
            self.assertEqual(["loose"], stats[key]["bludgerTurnovers"]["unknown"])
        facts = {f["id"]: f for f in tagged.build(self.g, stats)["facts"]}
        self.assertEqual("flag_attempt", facts["reach"]["kind"])
        self.assertEqual("flag", facts["reach"]["family"])
        self.assertEqual("bludger_turnover", facts["lost"]["kind"])
        self.assertEqual("control", facts["lost"]["family"])
        self.assertEqual("turnover", facts["badpass"]["kind"])
        self.assertEqual("attempt", facts["denied"]["kind"])
        self.assertEqual("attempt", self.g.rows["reach"].kind)
        self.assertEqual("turnover", self.g.rows["lost"].kind)

    def test_unknown_ball_does_not_assign_the_loss_or_attempt(self):
        stats = self.finish(
            row("attempt", "unclear", 1, ball=None, outcome=None),
            row("turnover", "loose", 2, ball=None),
        )
        for name in (
            "denied",
            "nonScoringAttempts",
            "flagReaches",
            "turnovers",
            "bludgerTurnovers",
        ):
            measure = stats["team.A"][name]
            self.assertIsNone(measure["value"])
            self.assertEqual(
                ["loose" if "turnover" in name.lower() else "unclear"], measure["unknown"]
            )
            self.assertNotIn(name, stats["team.B"])
        for kind, ball in (("attempt", "bludger"), ("turnover", "flag"), ("shot", "bludger")):
            with self.assertRaisesRegex(ValueError, "quaffle"):
                self.g.save([row(kind, "invalid", 3, ball=ball, outcome="missed")])

    def test_one_known_live_second_is_a_range(self):
        self.wide()
        self.g.save(
            [
                row("person", "p", 0, number=None),
                row("shift", "s", 0, 5, actor="p", position="beater"),
                row("clock", "c", 0, 1, None, state="running"),
                row("clock", "u", 1, 5, None, state=None),
                track("participation"),
            ],
            through=5,
        )
        export.deliver(self.g)
        value = table(self.g)["player.p"]["minutesPlayed"]
        self.assertIsNone(value["value"])
        self.assertEqual([0.016667, None, 0.083333], value["bounds"])
        self.assertFalse(value["exhaustive"])
        self.assertIn("–", export.show(value))
        cell = next(
            c
            for c in read(self.folder, "tagged-run.json")["cells"]
            if c["metricId"].endswith(".minutesPlayed")
        )
        self.assertIsNone(cell["value"])
        self.assertEqual("astra.players.observed.minutesPlayed", cell["metricId"])
        self.assertEqual(
            "minutes", next(q["unit"] for q in cell["quality"] if q["kind"] == "value_bounds")
        )

    def test_goals_in_a_shift_keep_their_credit_when_live_time_is_unconfirmed(self):
        self.wide()
        self.g.save(
            [
                row("person", "p", 0, number="02"),
                row("shift", "s", 0, 4, actor="p", position="chaser"),
                row("clock", "start", 0, 1, None, state="running"),
                row("clock", "gap", 1, 1.1, None, state=None),
                row("clock", "live", 1.1, 3, None, state="running"),
                row("clock", "end", 3, 5, None, state="stopped"),
                row("goal", "early", 0.5),
                row("goal", "cut", 1),
                row("goal", "back", 1.1, side="B"),
                row("goal", "late", 3.1),
                row("goal", "after", 4, side="B"),
            ],
            through=5,
        )
        stats = table(self.g)
        cells = {
            c["metricId"]: c
            for c in tagged.build(self.g, stats)["cells"]
            if c["rowId"] == "player.p"
        }
        # A shift can include goals that an exact live-time formula cannot reproduce.
        plus = cells["astra.players.observed.plus"]
        self.assertEqual(3, plus["value"])
        proof = {c["role"]: c["evidence"]["factIds"] for c in plus["contributions"]}
        self.assertEqual(["early", "cut", "late"], proof["counted"])
        self.assertEqual(["s", "gap", "end"], proof["context"])
        self.assertEqual(["cut", "late"], stats["player.p"]["plus"]["outsideLiveClock"])
        replays = queries.explain(self.g, "player.p", "plus", replays=True)
        roles = {r["id"]: r["roles"] for r in replays["evidence"]}
        self.assertEqual(["counted"], roles["early"])
        self.assertEqual(["counted", "outsideLiveClock"], roles["cut"])
        self.assertEqual(["context"], roles["gap"])
        self.assertEqual(1, cells["site.box.players.minus"]["value"])
        self.assertEqual(["back"], stats["player.p"]["minus"]["counted"])

    def test_opposing_goal_in_unknown_time_stays_linked_to_the_shift(self):
        self.wide()
        self.g.save(
            [
                row("person", "p", 0, number="02"),
                row("shift", "s", 1, 4, actor="p", position="beater"),
                row("clock", "u", 0, 5, None, state=None),
                row("goal", "opponent", 1, side="B"),
            ],
            through=5,
        )
        stats = table(self.g)
        cell = next(
            c
            for c in tagged.build(self.g, stats)["cells"]
            if c["metricId"] == "astra.players.observed.minus"
        )
        self.assertEqual(1, cell["value"])
        self.assertEqual(["opponent"], stats["player.p"]["minus"]["counted"])
        self.assertEqual(["s", "u"], stats["player.p"]["minus"]["context"])

    def test_control_across_a_clock_gap_keeps_its_bounds_and_clock_evidence(self):
        self.wide()
        self.g.save(
            [
                row("clock", "live", 0, 2, None, state="running"),
                row("clock", "gap", 2, 5, None, state=None),
                row("control", "early", 0, 1, "B", state="held"),
                row("control", "late", 1, 5, "A", state="held"),
                track("control"),
            ],
            through=5,
        )
        data = tagged.build(self.g, table(self.g))
        cells = {c["rowId"]: c for c in data["cells"] if c["metricId"].endswith(".controlMinutes")}
        exact, bounded = cells["team.B"], cells["team.A"]
        self.assertEqual("astra.teams.controlMinutes", exact["metricId"])
        self.assertEqual(0, exact["value"])
        self.assertIsNone(bounded["value"])
        self.assertIn(
            {"kind": "value_bounds", "low": 0.016667, "high": 0.066667, "unit": "minutes"},
            bounded["quality"],
        )
        metric = next(m for m in data["metrics"] if m["id"] == bounded["metricId"])
        self.assertEqual(["teams", "observed.controlMinutes"], metric["sourcePath"])
        self.assertEqual(
            {"late", "live", "gap"},
            {k for c in bounded["contributions"] for k in c["evidence"]["factIds"]},
        )

    def test_an_unassigned_penalty_cannot_turn_into_a_measured_zero(self):
        stats = self.finish(
            row("person", "p", 0, number="03"),
            row("card", "yellow", 2, actor="p", color="yellow"),
            row("foul", "known", 2, actor="p"),
            row("card", "red", 3, side=None, color="red"),
            row("foul", "unclear", 3, side=None),
        )
        data = tagged.build(self.g, stats)
        for name, first, other in [("cards", "yellow", "red"), ("fouls", "known", "unclear")]:
            for key in ("team.A", "team.B", "player.p"):
                with self.subTest(name=name, key=key):
                    cell = next(
                        x
                        for x in data["cells"]
                        if x["rowId"] == key and x["metricId"].endswith("." + name)
                    )
                    self.assertEqual(None if key == "team.B" else 1, cell["value"])
                    self.assertTrue(cell["metricId"].endswith(".observed." + name))
                    proof = {v["role"]: v["evidence"]["factIds"] for v in cell["contributions"]}
                    self.assertEqual([other], proof["coverage"])
                    self.assertEqual([] if key == "team.B" else [first], proof.get("counted", []))

    def test_ball_direction_loss_and_uncertain_eligibility(self):
        data = self.finish(
            track("actions"),
            track("reception"),
            track("break"),
            row("pass", "in1", 1, ball="quaffle", direction="in", outcome="completed", lost="no"),
            row(
                "pass", "out1", 2, ball="quaffle", direction="out", outcome="incomplete", lost="no"
            ),
            row("pass", "in2", 3, ball="bludger", direction="in", outcome="complete"),
            row("pass", "unclear", 3.5, ball="quaffle", behind=None, outcome="complete"),
            row(
                "reception",
                "standing",
                2,
                close="no",
                loaded_threat="no",
                usable="no",
                took_space="no",
            ),
            row(
                "reception",
                "moving",
                1,
                close="no",
                loaded_threat="no",
                usable="yes",
                took_space="yes",
            ),
            row(
                "reception",
                "maybe",
                1.5,
                close=None,
                loaded_threat="no",
                usable="yes",
                took_space="yes",
            ),
            row("break", "push", 1, opportunity="clear", choice="pass", runners=2),
            row("break", "routine", 2, opportunity="none", choice="pass", runners=0),
            row("break", "unsure", 3, opportunity=None, choice="delay", runners=0),
        )["team.A"]
        self.assertEqual(0.5, data["behindHoopsCompletion"]["value"])
        self.assertEqual(["unclear"], data["behindHoopsCompletion"]["eligibilityUnknown"])
        self.assertEqual(["in1"], data["behind.in.completion"]["numerator"])
        self.assertEqual(0, data["behind.out.loss"]["value"])
        self.assertEqual(0.5, data["advanceInSpace"]["value"])
        self.assertEqual(1, data["advanceUsableSpace"]["value"])
        for metric in ("advanceInSpace", "clearBreakTaken", "behindHoopsCompletion"):
            self.assertFalse(data[metric]["exhaustive"])
        self.assertEqual(["push"], data["break.runners.2"]["denominator"])

    def test_quaffle_catches_follow_the_link_and_preserve_bludger_evidence(self):
        def catch(key, at, **fields):
            return row(
                "reception",
                key,
                at,
                actor="p",
                close="no",
                loaded_threat="no",
                usable="yes",
                took_space="yes",
                response="advancing",
                **fields,
            )

        data = self.finish(
            track("reception"),
            row("person", "p", 0, number="09"),
            row("pass", "b", 0.4, ball="bludger", outcome="complete"),
            row("pass", "q", 0.4, ball="quaffle", outcome="complete"),
            row("handoff", "hb", 0.6, ball="bludger", outcome="complete"),
            catch("linked", 0.8, action="b"),
            catch("fromQ", 0.8, action="q"),
            catch("handoffB", 0.9, action="hb"),
            catch("explicit", 1, ball="bludger"),
            catch("conflict", 1.1, action="b", ball="quaffle"),
            catch("unseen", 1.2, ball=None),
            catch("legacy", 1.3),
            row("reception", "unassigned", 2, side=None, ball="bludger"),
        )
        for scope in ("team.A", "player.p"):
            for key in (
                "openAtCatch",
                "advanceInSpace",
                "advanceUsableSpace",
                "openResponse.advancing",
                "openResponse.standing",
            ):
                detail = data[scope][key]
                self.assertEqual(["fromQ", "legacy"], detail["denominator"])
                self.assertEqual(["conflict", "unseen"], detail["eligibilityUnknown"])
                self.assertEqual(detail["eligibilityUnknown"], detail["unknown"])
                self.assertEqual(
                    [] if key.endswith("standing") else ["fromQ", "legacy"], detail["numerator"]
                )
        facts = {f["id"]: f for f in tagged.build(self.g, data)["facts"]}
        self.assertEqual("scouted_reception", facts["linked"]["kind"])
        self.assertIn({"relation": "action", "factId": "b"}, facts["linked"]["links"])
        self.assertEqual(1, data["team.A"]["bludgerPassCompletion"]["value"])

    def test_reception_words_do_not_split_the_same_response_or_impute_space(self):
        def catch(key, at, response, close="no", took=None):
            return row(
                "reception",
                key,
                at,
                response=response,
                close=close,
                loaded_threat="no",
                took_space=took,
            )

        data = self.finish(
            track("reception"),
            catch("a", 0.1, "advance", took="yes"),
            catch("b", 0.2, "advancing"),
            catch("c1", 0.3, "stand", took="no"),
            catch("d", 0.4, "releasing"),
            catch("e", 0.5, "release"),
            catch("f", 0.6, "moving"),
            catch("g", 0.7, "bobble"),
            catch("h", 0.8, None),
            catch("i", 0.9, "advancing", close=None),
            catch("j", 1.0, "retreating", close="yes"),
        )["team.A"]
        for response, matches in {
            "advancing": ["a", "b"],
            "moving": ["f"],
            "standing": ["c1"],
            "release": ["d", "e"],
            "retreating": [],
        }.items():
            stat = data["openResponse." + response]
            self.assertEqual(matches, stat["numerator"])
            self.assertEqual(["a", "b", "c1", "d", "e", "f"], stat["denominator"])
            self.assertEqual(["g", "h", "i"], stat["unknown"])
            self.assertEqual(["i"], stat["eligibilityUnknown"])
            self.assertFalse(stat["exhaustive"])
        self.assertEqual(["a", "c1"], data["advanceInSpace"]["denominator"])
        self.assertEqual("advance", self.g.rows["a"].fields["response"])
        self.assertEqual("bobble", self.g.rows["g"].fields["response"])

    def test_break_choices_separate_resets_loaded_defenders_and_unseen_support(self):
        def gain(key, t, choice, loaded, level="marginal", **more):
            return row(
                "break", key, t, opportunity=level, choice=choice, loaded_back=loaded, **more
            )

        data = self.finish(
            track("break"),
            gain("ran", 0.1, "carry", 1, runners=2, beaters=2, bring=1, throw=2),
            gain("waited", 0.2, "delay", 2),
            gain("forced", 0.3, "forced_reset", 1),
            gain("passed", 0.4, "pass", 0, other_threats=1, runners=0, beaters=0, bring=0, throw=0),
            gain("declined", 0.5, "decline", 0),
            gain("threat", 0.6, "carry", None, runners=1, beaters=None, bring=None, throw=None),
            gain("blind", 0.7, None, 0),
            gain("unclear", 0.8, "delay", 0, level=None),
            gain("open", 0.9, "pass", 2, level="clear", runners=0, beaters=1, bring=0, throw=1),
            gain("reset", 1.0, "forced_reset", 0, level="clear"),
            gain("routine", 1.1, "carry", 0, level="none", runners=2),
        )
        d = data["team.A"]
        loaded = d["break.marginal.withLoaded"]
        self.assertEqual(["ran", "waited"], loaded["denominator"])
        self.assertEqual(["ran"], loaded["numerator"])
        self.assertEqual(["threat"], loaded["eligibilityUnknown"])
        self.assertFalse(loaded["exhaustive"])
        free = d["break.marginal.withoutLoaded"]
        self.assertEqual(["passed", "declined"], free["denominator"])
        self.assertEqual(["passed"], free["numerator"])
        self.assertCountEqual(["threat", "blind", "unclear"], free["eligibilityUnknown"])
        self.assertEqual(0.6, d["break.marginal.freeChoice"]["value"])
        self.assertEqual(["open"], d["break.clear.freeChoice"]["denominator"])
        self.assertEqual(["open", "reset"], d["clearBreakTaken"]["denominator"])
        self.assertEqual(["ran", "threat"], d["break.runners.any"]["numerator"])
        self.assertEqual(["ran", "open"], d["break.beaters.any"]["numerator"])
        self.assertEqual(["ran"], d["break.bring.any"]["numerator"])
        self.assertEqual(["ran", "open"], d["break.throw.any"]["numerator"])
        self.assertEqual(["ran", "passed", "open"], d["break.throw.any"]["denominator"])
        self.assertCountEqual(["blind", "threat"], d["break.throw.any"]["unknown"])
        self.assertNotIn("break.beaters.any", data["team.B"])
        export.deliver(self.g)
        report = (self.folder / "results/coaching.md").read_text()
        self.assertIn("Marginal, loaded beater back | 1/2 (50%) + 1 unclear", report)
        self.assertIn("A beater threw | 2/3 (67%) + 2 unclear", report)

    def test_break_support_reports_missing_counts_without_guessing_from_free_detail(self):
        self.wide()
        pushed = row(
            "break",
            "go",
            1,
            opportunity="clear",
            choice="pass",
            runners=2,
            joining=1,
            bring=1,
            throws=2,
        )
        receipt = self.g.save(
            [
                pushed,
                row("break", "held", 2, opportunity="clear", choice="decline"),
                row("break", "back", 3, opportunity="none", choice="carry"),
                row(
                    "break",
                    "hidden",
                    4,
                    opportunity="marginal",
                    choice="carry",
                    runners=None,
                    beaters=None,
                    bring=None,
                    throw=None,
                ),
            ]
        )
        missing = {"go": ["beaters", "throw"]}
        self.assertEqual(missing, receipt["missing_break_counts"])
        self.assertEqual(missing, self.g.checks()["missing_break_counts"])
        before = table(self.g)["team.A"]
        self.assertEqual(["go", "hidden"], before["break.throw.1"]["unknown"])
        self.assertIsNone(before["break.beaters.1"]["value"])
        # Two throws from one player count as one beater throwing.
        corrected = [*pushed[:6], dict(pushed[6], beaters=1, throw=1), *pushed[7:]]
        self.assertNotIn("missing_break_counts", self.g.save([corrected]))
        with Game(self.folder) as reopened:
            self.assertNotIn("missing_break_counts", reopened.checks())
            self.assertEqual(2, reopened.rows["go"].fields["throws"])
            stats = table(reopened)["team.A"]
            for key in ("break.throw.1", "break.beaters.1"):
                self.assertEqual(["go"], stats[key]["numerator"])
                self.assertEqual(["hidden"], stats[key]["unknown"])

    def test_historical_pressure_fields_cannot_turn_into_new_tactical_claims(self):
        old = {
            "b_pressure": "yes",
            "c_pressure": "yes",
            "coord": "linked",
            "pressure_overlap": "no",
            "shared_target": "no",
            "cover_removed": "no",
        }
        stats = self.finish(
            row("half", "early", 0, 1, side="A", **old),
            row("half", "solo", 2, 3, side="A", b_pressure="no", c_pressure="yes"),
            row("half", "other", 1, 2, side="B", **old),
            row("half", "new", 3, 4, side="B", pressure_code="111111"),
        )
        a, b = stats["team.A"], stats["team.B"]
        self.assertEqual(["early"], a["linkedPressure"]["numerator"])
        self.assertEqual(["early", "solo"], a["bothPressure"]["denominator"])
        for metric in ("sharedPressure", "sharedWhenBoth", "openedWhenShared", "usedWhenOpen"):
            self.assertNotIn(metric, a)
            self.assertEqual(["new"], b[metric]["denominator"])
            self.assertEqual(["other"], b[metric]["unknown"])
        self.assertEqual(["other", "new"], b["linkedPressure"]["numerator"])

    def test_shared_pressure_survives_a_stop_a_declined_opening_and_unclear_cover(self):
        def half(key, t, code):
            return row("half", key, t, t + 0.2, pressure_code=code)

        stats = self.finish(
            track("half"),
            half("attempt", 0, "111111"),
            half("declined", 0.5, "111110"),
            half("held", 1, "11110-"),
            half("obscured", 1.5, "1111??"),
            half("unrelated", 2, "11100-"),
            half("reset", 2.5, "11010-"),
            half("alone", 3, "01----"),
            half("hidden", 3.5, "?1????"),
            half("late", 4, "11111?"),
            row("half", "old", 4.5, 4.7, b_pressure="yes", c_pressure="yes", coord="linked"),
        )
        data = stats["team.A"]
        together = ["attempt", "declined", "held", "obscured", "late"]
        self.assertEqual(together, data["sharedPressure"]["numerator"])
        self.assertEqual(["hidden", "old"], data["sharedPressure"]["unknown"])
        self.assertIn("alone", data["sharedPressure"]["denominator"])
        self.assertNotIn("alone", data["sharedWhenBoth"]["denominator"])
        self.assertEqual(["hidden"], data["sharedWhenBoth"]["eligibilityUnknown"])
        self.assertEqual(["attempt", "declined", "late"], data["openedWhenShared"]["numerator"])
        self.assertIn("held", data["openedWhenShared"]["denominator"])
        self.assertEqual(["attempt", "declined"], data["usedWhenOpen"]["denominator"])
        self.assertEqual(["attempt"], data["usedWhenOpen"]["numerator"])
        self.assertIn("late", data["usedWhenOpen"]["unknown"])
        self.assertEqual(["attempt", "old"], data["linkedWhenBoth"]["numerator"])
        self.assertIn("obscured", data["linkedPressure"]["unknown"])
        self.assertFalse(data["sharedPressure"]["exhaustive"])
        self.assertEqual({"pressure_code": "111110"}, self.g.rows["declined"].fields)
        facts = tagged.build(self.g, stats)["facts"]
        attrs = next(f["attributes"] for f in facts if f["id"] == "declined")
        values = {a["key"]: a["value"] for a in attrs}
        self.assertEqual("yes", values["shared_target"])
        self.assertEqual("no", values["opening_used"])
        self.assertNotIn("pressure_code", values)
        text = export.report(self.g, stats, tagged.build(self.g, stats), 1)
        self.assertIn("Left the opening unused", text)
        self.assertIn("The defense kept its cover", text)
        self.assertIn("Unclear whether cover changed", text)

    def test_coaching_clip_follows_the_late_exchange_after_a_long_setup(self):
        self.g.end = 120
        from tagging.rows import Row

        r = Row(*row("half", "late", 5, 88, pressure_code="111111", b_at=54, q_at=56, use_at=57))
        self.assertEqual((48, 72), export.clip_window(self.g, r)[:2])
        r.fields.update(b_at=4, q_at=None, use_at=90)
        self.assertEqual((0, 23), export.clip_window(self.g, r)[:2])

    def test_one_unambiguous_pressure_record_per_exchange(self):
        self.wide()
        for code in (111111, None, "111", "00????", "110111", "11110?", "1111?-", "11---1"):
            with self.subTest(code=code), self.assertRaises(ValueError):
                self.g.save([row("half", "h", 0, 1, pressure_code=code)])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.g.save([row("half", "h", 0, 1, pressure_code="111111", b_pressure="no")])
        with self.assertRaisesRegex(ValueError, "only on a half"):
            self.g.save([row("drive", "d", 1, outcome=None, pressure_code="111111")])
        self.assertNotIn("h", self.g.rows)

    def test_setups_count_attacks_recoveries_require_loss_and_cut_exposure_is_partial(self):
        stats = self.finish(
            track("shape"),
            track("cut"),
            track("half"),
            row("person", "p", 0, number="8"),
            row("half", "h", 0, 2, b_pressure="yes", c_pressure="yes", b_loss="no", coord="linked"),
            row("shape", "start", 0.2, phase="h", stage="setup", near=2),
            row("shape", "same", 0.4, phase="h", stage="setup", near=2),
            row(
                "half",
                "other",
                2,
                4,
                b_pressure="yes",
                c_pressure=None,
                b_loss="yes",
                b_recovered="no",
            ),
            row("shape", "different", 2.1, phase="other", stage="setup", near=0),
            row("half", "missed", 4, 5, b_pressure="no", c_pressure="yes"),
            row("availability", "seen", 0, 1, actor="p", phase="h", state="off_ball"),
            row("availability", "lost", 1, 2, actor="p", phase="h", state=None),
            row("cut", "move", 0.4, actor="p", phase="h"),
        )
        setup = stats["team.B"]["setup.near.2"]
        self.assertEqual(0.5, setup["value"])
        self.assertEqual(["missed"], setup["unknown"])
        self.assertEqual(["other"], stats["team.A"]["bPressure.recovered"]["denominator"])
        self.assertEqual(["other"], stats["team.A"]["linkedWhenBoth"]["unknown"])
        cut = stats["player.p"]["cutsPerOffBallMinute"]
        self.assertFalse(cut["exhaustive"])
        self.assertEqual(["lost"], cut["unknown"])
        self.assertEqual(1, cut["seconds"])

    def test_observed_cut_rate_is_separate_and_counts_only_live_settled_cuts(self):
        self.wide()
        self.g.save(
            [
                row("clock", "live", 0, 2, None, state="running"),
                row("clock", "pause", 2, 3, None, state="stopped"),
                row("clock", "again", 3, 5, None, state="running"),
                row("half", "h", 1, 4),
                row("half", "away", 4, 5, "B"),
                row("coverage", "some", 0, 5, topic="cut", extent="partial"),
                row("cut", "early", 0.7),
                row("cut", "first", 1.5, phase="h"),
                row("cut", "paused", 2.2, phase="h"),
                row("cut", "second", 3, phase="h"),
            ],
            through=5,
        )
        stats = table(self.g)
        self.assertNotIn("cutsPerHalfCourtMinute", stats["team.A"])
        key = "observedCutsPerHalfCourtMinute"
        m = stats["team.A"][key]
        self.assertEqual(60, m["value"])
        self.assertEqual(2, m["seconds"])
        self.assertEqual(["first", "second"], m["numerator"])
        self.assertEqual(["h"], m["denominator"])
        self.assertFalse(m["exhaustive"])
        self.assertNotIn(key, stats["team.B"])
        self.g.save([row("clock", "pause", 2, 3, None, state=None)])
        self.assertNotIn(key, table(self.g)["team.A"])

    def test_no_square_can_be_observed_even_with_extra_setup_snapshots(self):
        stats = self.finish(
            row("half", "h", 0, 2),
            row("half", "j", 2, 4),
            row("shape", "early", 0.2, phase="h", stage="setup", offense="moving", protect=1),
            row("shape", "later", 0.3, phase="h", stage="setup", offense="square", protect=2),
            row("shape", "finish", 1.9, phase="h", stage="commit", offense="square", protect=2),
        )
        home = stats["team.A"]
        for k in ("setup.offense.square", "setup.offense.kite", "setup.protect.2"):
            self.assertEqual(0, home[k]["value"])
            self.assertEqual(["early"], home[k]["denominator"])
            self.assertEqual(["j"], home[k]["unknown"])
        self.assertEqual(1, home["commit.offense.square"]["value"])
        self.assertEqual(1, home["setup.offense.moving"]["value"])
        self.assertNotIn("setup.offense.square", stats["team.B"])

    def test_import_files_are_compact_and_keep_every_field(self):
        self.finish(row("shot", "s", 1, outcome="missed", distance=[1, 2, 3]))
        self.g.config["teams"][0]["name"] = "Équipe du Nord"
        export.deliver(self.g)
        base = self.folder / "results"
        upload = base / "tagged-run.json"
        target = export.export_for_target(self.g, "existing", "edition", ["first", "second"])
        for path in (upload, target):
            body = path.read_bytes()
            self.assertEqual(body.count(b"\n"), 1)
            self.assertIn("Équipe du Nord".encode(), body)
            self.assertEqual(
                json.dumps(json.loads(body), ensure_ascii=False, separators=(",", ":")) + "\n",
                body.decode(),
            )
        self.assertEqual(tagged.build(self.g, table(self.g)), read(self.folder, "tagged-run.json"))
        self.assertIn(f"{upload.stat().st_size:,} bytes", (base / "coaching.md").read_text())
        self.assertIn("\n  ", (base / "record.json").read_text())

    def test_mapped_export_follows_corrections(self):
        self.finish(row("shot", "s", 1, outcome="missed"))
        export.export_for_target(self.g, "existing", "edition", ["first", "second"])
        self.g.save([row("shot", "s", 1, outcome="goal")])
        export.deliver(self.g)
        doc = read(self.folder, "for-import/tagged-run.json")
        self.assertEqual("edition", doc["run"]["id"])
        self.assertEqual("goal", next(f["value"] for f in doc["facts"] if f["id"] == "s"))
        self.assertEqual(
            self.g.revision, read(self.folder, "for-import/mapping-private.json")["revision"]
        )

    def test_measured_zero_needs_known_full_control_and_the_correct_owner(self):
        stats = self.finish(
            track("control", None),
            row("control", "neutral", 0, 3, None, state="neither"),
            row("control", "hold", 3, 5, "B", state="held"),
            track("goals", "B"),
            track("participation"),
            row("person", "p", 0, number=None),
            row("shift", "s", 0, 5, actor="p", position="beater"),
        )
        self.assertEqual(0, stats["team.A"]["controlMinutes"]["seconds"])
        self.assertEqual(2, stats["team.B"]["controlMinutes"]["seconds"])
        self.assertNotIn("possessionMinutes", stats["team.A"])
        self.assertEqual(["scope_goals"], stats["player.p"]["minus"]["coverage"])
        self.assertNotIn("plus", stats["player.p"])

    def test_warnings_preserve_conflicting_attacks_and_oversized_lineups(self):
        people = [row("person", f"p{i}", 0, number=str(i)) for i in range(7)]
        shifts = [row("shift", f"s{i}", 0, 4, actor=f"p{i}", position="chaser") for i in range(7)]
        self.finish(
            *people,
            *shifts,
            row("half", "a", 0, 3),
            row("half", "b", 1, 4, "B"),
            row("shot", "x", 2, actor="p1", outcome="saved", defender="p3"),
        )
        checks = self.g.checks()
        self.assertEqual([["a", "b"]], checks["half_overlap"])
        self.assertEqual(["s6"], checks["lineup_size"])
        self.assertEqual(["x"], checks["same_side_defender"])
        self.assertIn("a", self.g.rows)
        self.assertIn("b", self.g.rows)

    def test_sharing_lessons_does_not_export_model_prose_or_displace_builtins(self):
        private = row("read", "x", 1, topic="lesson")
        private[-1] = "PRIVATE GAME DETAIL"
        self.finish(private)
        for i in range(15):
            experience.learn(self.g, "time", f"operator cue {i}", date="2030-01-01")
        export.deliver(self.g)
        folder = self.root / "other"
        prepare(folder, Path(self.g.config["path"]), "--use-local-history")
        with Game(folder) as g:
            prompt = analyst.prompt(g, g.chapter(), {"frames": 99}, None)
            self.assertIn("operator cue", prompt)
            self.assertNotIn("PRIVATE GAME DETAIL", prompt)
            history = json.loads(prompt.rsplit("\n\n", 1)[-1])["history"]
            for built in experience.HISTORY["experience"]:
                self.assertIn(built["lesson"], [r["lesson"] for r in history])
