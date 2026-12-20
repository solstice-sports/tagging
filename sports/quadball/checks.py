"""Consistency checks. A warning never decides the play."""

from collections import Counter, defaultdict

from tagging.timeline import holes

from .rows import ACTIONS, BREAK_COUNTS, flag_award, is_goal, point_scores, pressure_conflict


def support_check(rows):
    """Keep partial saves. Distinguish omitted fields from deliberate unknowns."""
    missing = {}
    for r in rows:
        if (
            r.kind == "break"
            and r.fields["opportunity"] in ("clear", "marginal")
            and r.fields["choice"] in ("pass", "carry")
        ):
            absent = [k for k in BREAK_COUNTS if k not in r.fields]
            if absent:
                missing[r.id] = absent
    return {"missing_break_counts": missing} if missing else {}


def checks(game, rows, warnings):
    shifts = defaultdict(list)
    for r in rows:
        if r.kind == "shift":
            shifts[r.actor].append(r)
    last_phase = {}
    goals = {}
    totals = Counter()
    for r in rows:
        if pressure_conflict(r):
            warnings["opening_timing_conflict"].append(r.id)
        if r.kind in ("half", "attack"):
            prev = last_phase.get(r.kind)
            if prev and r.at < prev.end:
                warnings[r.kind + "_overlap"].append([prev.id, r.id])
            if not prev or r.end > prev.end:
                last_phase[r.kind] = r
        if (
            r.kind
            in (
                *ACTIONS,
                "goal",
                "flag_catch",
                "break",
                "half",
                "attack",
                "cut",
                "decision",
                "shape",
                "reception",
            )
            and not r.side
        ):
            warnings["team_unknown"].append(r.id)
        if r.kind not in ("box", "shift", "story", "read", "coverage", "person"):
            people = [r.actor, r.fields.get("assist"), r.fields.get("receiver")]
            if any(p and not any(s.at <= r.at < s.end for s in shifts[p]) for p in people):
                warnings["actor_outside_shift"].append(r.id)
        if r.side and any(
            game.rows[p].side == r.side
            for p in (r.fields.get("defender"), r.fields.get("defender2"))
            if p
        ):
            warnings["same_side_defender"].append(r.id)
        if is_goal(r):
            prev = goals.get(r.side)
            if prev and r.at - prev.at <= 2:
                warnings["possible_duplicate_goal"].append([prev.id, r.id])
            goals[r.side] = r
            totals[r.side] += 10
        if r.kind == "flag_catch":
            awarded = flag_award(r)
            if awarded:
                totals[r.side] += 35
            elif awarded is None:
                warnings["flag_award_unknown"].append(r.id)
    rules = game.config.get("rules", "")
    if game.done and rules.lower() == "mlq" and game.config.get("initial"):
        points = point_scores(rows, rules)
        score = [v + totals[t] for t, v in zip("AB", game.config["initial"])]
        for r in rows:
            if (
                r.kind == "scoreboard"
                and r.id in points
                and r.fields.get("final")
                and r.fields["score"] != score
            ):
                issue = (
                    "recorded_score_unresolved"
                    if warnings.get("flag_award_unknown")
                    else "recorded_score_mismatch"
                )
                warnings[issue].append(r.id)
    for side in ("A", "B"):
        active = []
        for s in (r for r in rows if r.kind == "shift" and r.side == side):
            active = [i for i in active if i.end > s.at] + [s]
            if (
                len(active) > 7
                or sum(i.fields["position"] not in ("seeker", None) for i in active) > 6
            ):
                warnings["lineup_size"].append(s.id)
        if game.done and any(r.kind == "clock" and r.fields["state"] == "running" for r in rows):
            if not any(r.kind == "story" and r.side == side for r in rows):
                warnings["missing_story"].append(side)
            if not any(r.kind == "coverage" and r.side in (None, side) for r in rows):
                warnings["missing_coverage"].append(side)
    for kind in ("possession", "control"):
        spans = [(r.at, r.end) for r in rows if r.kind == kind and r.fields["state"]]
        for r in rows:
            if r.kind == "clock" and r.fields["state"] == "running":
                warnings[kind + "_unknown"].extend(holes(r.at, r.end, spans))
