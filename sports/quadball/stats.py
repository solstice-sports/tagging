"""Calculate from recorded opportunities. Keep every denominator and its film links."""

from collections import defaultdict

from tagging.rows import SIDES
from tagging.stats import both, ids, per_minute, ratio
from tagging.stats import count as count_detail
from tagging.stats import minutes as running_minutes
from tagging.timeline import holes
from tagging.timeline import tracked as fully_tracked

from .rows import BREAK_COUNTS, flag_award, for_measurement, is_goal, quaffle_catch

RESPONSES = ("moving", "advancing", "standing", "retreating", "release")


def reception_response(r):
    """Group equivalent wording without changing the recorded call or inferring space."""
    word = r.fields.get("response")
    if word in RESPONSES:
        return word
    if isinstance(word, str):
        return {"advance": "advancing", "stand": "standing", "releasing": "release"}.get(word)
    return None


def truth(r, field):
    return {"yes": True, "no": False}.get(r.fields.get(field))


def known(r, field, match):
    value = r.fields.get(field)
    return match(value) if value is not None else None


def equals(field, value):
    return lambda r: known(r, field, lambda x: x == value)


def break_choice(opportunity, loaded=None):
    """An enforced restart says nothing about willingness to run."""

    def eligible(row):
        match = equals("opportunity", opportunity)(row)
        free = known(row, "choice", lambda x: x != "forced_reset")
        if loaded is not None:
            match = both(match, known(row, "loaded_back", lambda x: (x > 0) == loaded))
        return both(match, free)

    return eligible


def pressure_with(unit, followup, expected):
    def check(row):
        applied = truth(row, unit + "_pressure")
        if not applied:
            return applied
        fact = truth(row, unit + "_" + followup)
        return None if fact is None else fact == expected

    return check


def table(game):
    rows = sorted(map(for_measurement, game.rows.values()), key=lambda r: (r.at, r.id))
    clocks = [r for r in rows if r.kind == "clock"]
    people = [r for r in rows if r.kind == "person"]
    totals = {}
    full = {}

    def scope(topic, side):
        key = (topic, side)
        if key not in full:
            full[key] = fully_tracked(game, rows, side, topic)
        return full[key]

    def snapshots(attacking, stage):
        seen = set()
        result = []
        for r in rows:
            if r.side != attacking or r.kind != "shape" or r.fields["stage"] != stage:
                continue
            # An additional look at setup is evidence, not another attack.
            phase = r.fields["phase"]
            if stage == "reset" or phase not in seen:
                result.append(r)
                seen.add(phase)
        if stage == "setup":
            # A missing first look stays in the denominator as unknown.
            result.extend(
                r for r in rows if r.kind == "half" and r.side == attacking and r.id not in seen
            )
        return result

    def subject(side, person=None):
        selected = [r for r in rows if r.side == side and (person is None or r.actor == person)]
        groups = defaultdict(list)
        for r in selected:
            groups[r.kind].append(r)
        data = {}
        totals["player." + person if person else "team." + side] = data

        def tracked(topic, owner=side):
            return scope(topic, owner)

        def unassigned(*kinds):
            return [
                r
                for r in rows
                if r.kind in kinds
                and (r.side is None or (person and r.side == side and not r.actor))
            ]

        def count(name, values, topic, *, zero=False, uncertain=()):
            # A tracked team total doesn't settle an individual when credits are missing.
            measured = tracked(topic)
            if values or zero or (measured and not person) or (uncertain and not person):
                data[name] = count_detail(values, topic, measured, uncertain=uncertain)

        def rate(name, candidates, predicate, topic, owner=side, *, eligible=None):
            detail = ratio(candidates, predicate, topic, tracked(topic, owner), eligible=eligible)
            if detail:
                data[name] = detail

        def event_rate(name, kind, predicate, topic, *, eligible=None):
            if person and not groups[kind]:
                return

            def assigned(r):
                in_scope = eligible(r) if eligible else True
                if kind == "reception":
                    in_scope = both(in_scope, quaffle_catch(r, game.rows))
                credited = True if r.side and (not person or r.actor) else None
                return both(in_scope, credited)

            rate(name, groups[kind] + unassigned(kind), predicate, topic, eligible=assigned)

        def minutes(name, intervals, topic):
            if not intervals:
                if topic in ("control", "possession") and tracked(topic):
                    known = [r for r in rows if r.kind == topic and r.fields["state"]]
                    if all(
                        not holes(a, b, [(r.at, r.end) for r in known]) for a, b in game.assigned
                    ):
                        data[name] = {
                            "value": 0,
                            "seconds": 0,
                            "unit": "minutes",
                            "topic": topic,
                            "counted": [],
                            "context": ids(known),
                            "exhaustive": True,
                        }
                return
            data[name] = running_minutes(intervals, clocks, topic, tracked(topic))

        goals = [r for r in selected if is_goal(r)]
        assisted = [
            r
            for r in rows
            if is_goal(r)
            and r.side == side
            and r.fields.get("assist")
            and (not person or r.fields["assist"] == person)
        ]
        uncredited = [
            r
            for r in rows
            if r.side in (None, side)
            and (
                is_goal(r)
                and (not r.side or (person and not r.actor))
                or r.kind in ("dunk", "shot")
                and r.fields["outcome"] is None
            )
        ]
        count("goals", goals, "goals", uncertain=uncredited)
        count("assists", assisted, "assists")
        count(
            "shootingEfforts",
            [r for r in selected if r.kind in ("shot", "dunk", "goal")],
            "shots",
            uncertain=unassigned("shot", "dunk", "goal"),
        )
        unclear_attempts = groups["other_attempt"] + unassigned("other_attempt")
        unclear_losses = groups["other_turnover"] + unassigned("other_turnover")
        count(
            "nonScoringAttempts",
            [
                r
                for r in selected
                if r.kind == "attempt"
                or r.kind in ("shot", "dunk")
                and r.fields.get("outcome") in ("missed", "beaten", "saved", "blocked")
            ],
            "shots",
            uncertain=unassigned("attempt")
            + unclear_attempts
            + [r for r in unassigned("shot", "dunk") if not is_goal(r)]
            + [r for r in selected if r.kind in ("shot", "dunk") and r.fields["outcome"] is None],
        )
        count(
            "denied", groups["attempt"], "shots", uncertain=unassigned("attempt") + unclear_attempts
        )
        count(
            "flagReaches",
            groups["flag_attempt"],
            "flag",
            uncertain=unassigned("flag_attempt") + unclear_attempts,
        )
        count(
            "turnovers",
            groups["turnover"],
            "turnovers",
            uncertain=unassigned("turnover") + unclear_losses,
        )
        count(
            "bludgerTurnovers",
            groups["bludger_turnover"],
            "actions",
            uncertain=unassigned("bludger_turnover") + unclear_losses,
        )
        pulls = groups["flag_catch"]
        for key, ruling in (("catches", True), ("disallowedPulls", False)):
            decided = [r for r in pulls if flag_award(r) is ruling]
            unresolved = [r for r in pulls if flag_award(r) is None]
            unresolved.extend(
                r for r in unassigned("flag_catch") if flag_award(r) in (ruling, None)
            )
            count(key, decided, "flag", zero=bool(pulls), uncertain=unresolved)
            if pulls and not decided:
                data[key]["context"] = ids(r for r in pulls if flag_award(r) is not None)
        for key in ("pass", "handoff", "beat", "tackle", "drive", "pick", "card", "foul", "cut"):
            topic = {"cut": "cut", "card": "cards", "foul": "fouls"}.get(key, "actions")
            count(
                key + ("es" if key == "pass" else "s"),
                groups[key],
                topic,
                uncertain=unassigned(key),
            )
        for kind, label, outcome in [
            ("pass", "passCompletion", "complete"),
            ("beat", "beatHit", "hit"),
        ]:
            event_rate(label, kind, equals("outcome", outcome), "actions")
        for ball in ("quaffle", "bludger"):
            event_rate(
                ball + "PassCompletion",
                "pass",
                equals("outcome", "complete"),
                "actions",
                eligible=equals("ball", ball),
            )

        def behind(r):
            return both(equals("ball", "quaffle")(r), truth(r, "behind"))

        event_rate(
            "behindHoopsCompletion",
            "pass",
            equals("outcome", "complete"),
            "actions",
            eligible=behind,
        )
        if any("hoop_end" in r.fields or "play_context" in r.fields for r in groups["pass"]):

            def attacking(r):
                context = both(
                    equals("hoop_end", "attacking")(r), equals("play_context", "open_play")(r)
                )
                return both(behind(r), context)

            event_rate(
                "attackingBehindCompletion",
                "pass",
                equals("outcome", "complete"),
                "actions",
                eligible=attacking,
            )
            event_rate(
                "attackingBehindOutLoss",
                "pass",
                equals("lost", "yes"),
                "actions",
                eligible=lambda r: both(attacking(r), equals("direction", "out")(r)),
            )
        for direction in ("in", "out", "across"):

            def eligible(r, direction=direction):
                return both(behind(r), equals("direction", direction)(r))

            event_rate(
                f"behind.{direction}.completion",
                "pass",
                equals("outcome", "complete"),
                "actions",
                eligible=eligible,
            )
            event_rate(
                f"behind.{direction}.loss",
                "pass",
                lambda r: truth(r, "lost"),
                "actions",
                eligible=eligible,
            )
        for key in ("shot", "pass", "beat"):
            measured = [r for r in groups[key] if r.fields.get("distance")]
            if measured:
                bands = [
                    round(sum(r.fields["distance"][i] for r in measured) / len(measured), 3)
                    for i in range(3)
                ]
                topic = "shots" if key == "shot" else "actions"
                data[key + "Metres"] = {
                    "value": bands[1],
                    "bounds": bands,
                    "unit": "metres",
                    "topic": topic,
                    "counted": ids(measured),
                    "exhaustive": tracked(topic)
                    and len(measured) == len(groups[key])
                    and not unassigned(key),
                }
        decisions = groups["decision"]
        for chance in ("low", "medium", "high", None):
            for risk in ("low", "medium", "high", None):
                match = [
                    r
                    for r in decisions
                    if r.fields["chance"] == chance and r.fields["risk"] == risk
                ]
                if match:
                    count(f"choice.{chance or 'unknown'}.{risk or 'unknown'}", match, "decision")

        def open_catch(r):
            return both(equals("close", "no")(r), equals("loaded_threat", "no")(r))

        event_rate("openAtCatch", "reception", open_catch, "reception")
        event_rate(
            "advanceInSpace",
            "reception",
            lambda r: truth(r, "took_space"),
            "reception",
            eligible=open_catch,
        )
        event_rate(
            "advanceUsableSpace",
            "reception",
            lambda r: truth(r, "took_space"),
            "reception",
            eligible=lambda r: both(open_catch(r), truth(r, "usable")),
        )
        if any("response" in r.fields for r in groups["reception"]):
            for response in RESPONSES:
                event_rate(
                    "openResponse." + response,
                    "reception",
                    lambda r, target=response: (
                        None if (word := reception_response(r)) is None else word == target
                    ),
                    "reception",
                    eligible=open_catch,
                )

        if person:
            minutes("minutesPlayed", groups["shift"], "participation")
            for label, same in [("plus", True), ("minus", False)]:
                scores = [
                    r
                    for r in rows
                    if is_goal(r)
                    and r.side
                    and (r.side == side) == same
                    and any(i.at <= r.at < i.end for i in groups["shift"])
                ]
                owner = side if same else ("B" if side == "A" else "A")
                covered = tracked("goals", owner) and tracked("participation")
                unclear = [
                    r
                    for r in rows
                    if (
                        is_goal(r)
                        and not r.side
                        or r.kind in ("dunk", "shot")
                        and r.fields["outcome"] is None
                        and r.side in (None, owner)
                    )
                    and any(i.at <= r.at < i.end for i in groups["shift"])
                ]
                if scores or groups["shift"] and covered:
                    count(label, scores, "goals", zero=True, uncertain=unclear)
                    data[label].update(
                        context=ids(groups["shift"]),
                        exhaustive=covered and not unclear,
                    )
                    # A goal can be visible during a clock gap. Keep the recorded shift
                    # credit and the conflicting clock evidence together.
                    outside = [
                        r
                        for r in scores
                        if not any(
                            c.at <= r.at < c.end and c.fields["state"] == "running" for c in clocks
                        )
                    ]
                    if outside:
                        data[label]["outsideLiveClock"] = ids(outside)
                        data[label]["context"] += ids(
                            c for c in clocks if any(c.at <= r.at < c.end for r in outside)
                        )
            exposures = [
                r
                for r in groups["availability"]
                if r.fields.get("state") == "off_ball" and r.fields.get("phase")
            ]
            minutes("offBallMinutes", exposures, "cut")
            unseen = [
                r
                for r in groups["availability"]
                if r.fields.get("state") in (None, "unknown", "unseen") or not r.fields.get("phase")
            ]
            if unseen and exposures:
                data["offBallMinutes"].update(unknown=ids(unseen), exhaustive=False)
        else:
            unseen = []
            exposures = groups["half"]
            minutes("halfCourtMinutes", exposures, "half")
            for key in ("possession", "control"):
                minutes(key + "Minutes", groups[key], key)
            breaks = groups["break"]
            clear = [r for r in breaks if r.fields.get("opportunity") == "clear"]

            def take(r):
                return known(r, "choice", lambda x: x in ("carry", "pass"))

            rate("clearBreakAvailable", breaks, equals("opportunity", "clear"), "break")
            rate("clearBreakTaken", breaks, take, "break", eligible=equals("opportunity", "clear"))
            for level in ("clear", "marginal"):
                for key, loaded in (
                    ("freeChoice", None),
                    ("withLoaded", True),
                    ("withoutLoaded", False),
                ):
                    rate(
                        f"break.{level}.{key}",
                        breaks,
                        take,
                        "break",
                        eligible=break_choice(level, loaded),
                    )
            strata = defaultdict(list)
            for r in clear:
                counts = [
                    r.fields.get(k) for k in ("on_back", "back", "loaded_back", "other_threats")
                ]
                suffix = ".".join(str(x) if x is not None else "unknown" for x in counts)
                strata[suffix].append(r)
            for suffix, opportunities in strata.items():
                rate("clearBreakTaken." + suffix, opportunities, take, "break")

            def pushed(r):
                return both(known(r, "opportunity", lambda x: x in ("clear", "marginal")), take(r))

            for field, maximum in BREAK_COUNTS.items():
                rate(
                    f"break.{field}.any",
                    breaks,
                    lambda r, field=field: known(r, field, bool),
                    "break",
                    eligible=pushed,
                )
                for n in range(maximum + 1):
                    rate(f"break.{field}.{n}", breaks, equals(field, n), "break", eligible=pushed)
            for unit in ("b", "c"):
                rate(unit + "Pressure", exposures, equals(unit + "_pressure", "yes"), "half")
                for key in ("risk", "loss"):
                    rate(
                        unit + "Pressure." + key,
                        exposures,
                        equals(unit + "_" + key, "yes"),
                        "half",
                        eligible=equals(unit + "_pressure", "yes"),
                    )
                rate(
                    unit + "Pressure.recovered",
                    exposures,
                    equals(unit + "_recovered", "yes"),
                    "half",
                    eligible=lambda r, unit=unit: both(
                        truth(r, unit + "_pressure"), truth(r, unit + "_loss")
                    ),
                )
                for key in ("risk", "loss"):
                    for value, prefix in [(True, "with"), (False, "without")]:
                        rate(
                            f"{unit}Pressure.{prefix}_{key}",
                            exposures,
                            pressure_with(unit, key, value),
                            "half",
                        )

            def both_pressed(r):
                return both(truth(r, "b_pressure"), truth(r, "c_pressure"))

            def layered(r):
                # Use the original marker. Older journals allowed custom field names.
                return "pressure_code" in game.rows[r.id].fields

            def shared(r):
                if not layered(r):
                    return both(both_pressed(r), None)
                same = both(truth(r, "pressure_overlap"), truth(r, "shared_target"))
                return both(both_pressed(r), same)

            def opened(r):
                if not layered(r):
                    return shared(r)
                return both(shared(r), truth(r, "cover_removed"))

            def linked(r):
                if layered(r):
                    return both(opened(r), truth(r, "opening_used"))
                # A historical call answers the strict question only.
                if (
                    all(k in r.fields for k in ("b_pressure", "c_pressure"))
                    and both_pressed(r) is False
                ):
                    return False
                return equals("coord", "linked")(r)

            rate("bothPressure", exposures, both_pressed, "half")
            if any(map(layered, exposures)):
                rate("sharedPressure", exposures, shared, "half")
                rate("sharedWhenBoth", exposures, shared, "half", eligible=both_pressed)
                rate("openedWhenShared", exposures, opened, "half", eligible=shared)
                rate("usedWhenOpen", exposures, linked, "half", eligible=opened)
            rate("linkedPressure", exposures, linked, "half")
            rate("linkedWhenBoth", exposures, linked, "half", eligible=both_pressed)
            # The phase keeps its original single judgment. Separate linked
            # readings can describe several attempts during the same attack.
            exchanges = groups["exchange"]
            if exchanges:
                for name, success, eligible in (
                    ("exchange.shared", shared, both_pressed),
                    ("exchange.opened", opened, shared),
                    ("exchange.used", linked, opened),
                ):
                    rate(name, exchanges, success, "exchange", eligible=eligible)
                    if name in data:
                        data[name]["context"] = list(
                            dict.fromkeys(r.fields["phase"] for r in exchanges)
                        )

            for stage in ("setup", "commit", "reset"):
                shapes = snapshots(side, stage)
                # Setup shape is recorded from the attacker's point of view.
                # Preserve the difference between no squares in the recorded
                # formations and no readable formations. Keep custom labels too.
                for field, options in [
                    ("offense", {"square", "kite", "moving"}),
                    ("protect", {0, 1, 2}),
                    ("job1", set()),
                    ("job2", set()),
                ]:
                    options.update(
                        r.fields[field] for r in shapes if r.fields.get(field) is not None
                    )
                    for value in sorted(options, key=str):
                        rate(f"{stage}.{field}.{value}", shapes, equals(field, value), "shape")
                opponent = "B" if side == "A" else "A"
                defended = snapshots(opponent, stage)
                for field, codes in [
                    ("near", [0, 1, 2]),
                    ("defense", ["split", "stack", "diagonal", "level", "other"]),
                ]:
                    for value in codes:
                        rate(
                            f"{stage}.{field}.{value}",
                            defended,
                            equals(field, value),
                            "shape",
                            opponent,
                        )
        observed = [
            r
            for r in groups["cut"]
            if any(i.at <= r.at < i.end for i in exposures)
            and any(i.at <= r.at < i.end and i.fields["state"] == "running" for i in clocks)
        ]
        tracked_rate = tracked("cut") and (person is not None or tracked("half"))
        # Team volume can use the observed part of a game, provided its clock
        # is known. Missing off-ball coverage cannot establish a zero or a
        # comparable player rate.
        if exposures and (tracked_rate or (not person and observed)):
            detail = per_minute(observed, exposures, clocks, "cut", tracked_rate, unseen)
            if detail:
                key = "cutsPerOffBallMinute" if person else "cutsPerHalfCourtMinute"
                if not tracked_rate:
                    key = "observedCutsPerHalfCourtMinute"
                data[key] = detail

        for name, measurement in data.items():
            if measurement.get("counted") == []:
                owner = ("B" if side == "A" else "A") if name == "minus" else side
                measurement["coverage"] = [
                    r.id
                    for r in rows
                    if r.kind == "coverage"
                    and r.fields["topic"] == measurement["topic"]
                    and r.side in (owner, None)
                ]

    for side in SIDES:
        subject(side)
    for player in people:
        subject(player.side, player.id)
    return totals
