"""Which parts of the quadball game to surface first for coaches."""

from tagging.rows import numeric

from .rows import pressure_conflict

highlights = (
    ("goals", "Goals"),
    ("catches", "Awarded flag catches"),
    ("disallowedPulls", "Flag pulls ruled out"),
    ("flagReaches", "Flag reaches without a pull"),
    ("shootingEfforts", "Shots and dunks"),
    ("denied", "Scoring attempts stopped before release"),
    ("assists", "Assist credits"),
    ("turnovers", "Quaffle turnovers"),
    ("bludgerTurnovers", "Bludger turnovers"),
    ("passCompletion", "Passes completed, all balls"),
    ("quafflePassCompletion", "Quaffle passes completed"),
    ("bludgerPassCompletion", "Bludger passes completed"),
    ("behindHoopsCompletion", "Quaffle passes involving the back of the hoops"),
    ("attackingBehindCompletion", "Passes behind the attacking hoops in open play"),
    ("attackingBehindOutLoss", "Losses passing back out in that situation"),
    ("behind.in.completion", "Completed into the back"),
    ("behind.out.completion", "Completed back out"),
    ("behind.out.loss", "Possession lost passing back out"),
    ("behind.across.completion", "Completed across the back"),
    ("beatHit", "Beats that hit"),
    ("clearBreakTaken", "Clear breaks taken (all clear openings)"),
    ("advanceInSpace", "Advanced on an open catch"),
    ("advanceUsableSpace", "Advanced on an open catch with room to move"),
    ("openResponse.moving", "Open catch · already moving"),
    ("openResponse.advancing", "Open catch · started forward"),
    ("openResponse.standing", "Open catch · stayed put"),
    ("openResponse.retreating", "Open catch · retreated"),
    ("openResponse.release", "Open catch · released immediately"),
    ("setup.near.2", "Both defensive beaters near center at setup"),
    ("setup.offense.square", "Square at setup"),
    ("setup.offense.kite", "Kite at setup"),
    ("setup.offense.moving", "Still moving at setup"),
    ("commit.offense.square", "Square at first commitment"),
    ("commit.offense.kite", "Kite at first commitment"),
    ("bPressure", "Beater pressure"),
    ("cPressure", "Quaffle pressure"),
    ("bothPressure", "Both units threatened during the attack"),
    ("sharedPressure", "Pressured the same matchup together"),
    ("sharedWhenBoth", "Of attacks with both threats, pressured together"),
    ("openedWhenShared", "Of those joint threats, took away a covering option"),
    ("usedWhenOpen", "Of those openings, tried to use it in time"),
    ("linkedWhenBoth", "Of attacks with both threats, tried to use an opening"),
    ("exchange.shared", "Exchanges with both threats that shared a target"),
    ("exchange.opened", "Shared exchanges that removed cover"),
    ("exchange.used", "Exchanges with an opening used in time"),
    ("cutsPerHalfCourtMinute", "Cuts per live half-court minute"),
    ("observedCutsPerHalfCourtMinute", "Cuts seen per recorded live half-court minute"),
)


def cues(row):
    if row.kind not in ("half", "exchange"):
        return {}
    return {
        key: t
        for key in ("b_at", "q_at", "open_at", "use_at", "cover_at")
        if numeric(t := row.fields.get(key)) and (row.kind == "exchange" or row.at <= t <= row.end)
    }


def cue_time(row):
    """A joint threat can come late in a long setup. Keep the decision in view."""
    if row.kind == "half" and "pressure_code" in row.fields:
        times = [t for k, t in cues(row).items() if k != "cover_at" and t < row.end]
        if times:
            return min(t for t in times if t >= max(times) - 12)
    return row.at


def team_details(result, game, stats, teams, show):
    breaks = []
    for key, label in (
        ("clear.freeChoice", "Clear openings taken"),
        ("clear.withLoaded", "Clear, loaded beater back"),
        ("clear.withoutLoaded", "Clear, no loaded beater back"),
        ("marginal.freeChoice", "Marginal openings taken"),
        ("marginal.withLoaded", "Marginal, loaded beater back"),
        ("marginal.withoutLoaded", "Marginal, no loaded beater back"),
        ("runners.any", "Another quaffle player ran in support"),
        ("beaters.any", "A beater joined"),
        ("bring.any", "A beater brought a bludger"),
        ("throw.any", "A beater threw"),
    ):
        cells = [stats["team." + side].get("break." + key) for side in "AB"]
        if any(cells):
            breaks.append(f"| {label} | {show(cells[0])} | {show(cells[1])} |")
    if breaks:
        result.extend(
            [
                "",
                "## Fast breaks",
                "",
                (
                    "A push starts with a carry or pass. This table excludes forced resets. "
                    "Loaded means at least one defending beater directly back with a bludger. "
                    "Support counts pushes with at least one teammate doing each job. "
                    "A beater can pick up a loose ball and throw without bringing one."
                ),
                "",
                f"| On clear or marginal openings | {teams[0]} | {teams[1]} |",
                "|---|---:|---:|",
                *breaks,
            ]
        )


def examples(result, game, teams, cue):
    patterns = {
        "111111": "Tried to use the opening",
        "111110": "Left the opening unused",
        "11111?": "Opening visible, next decision unclear",
        "11110-": "The defense kept its cover",
        "1111??": "Unclear whether cover changed",
        "11100-": "Simultaneous threats on separate targets",
    }
    examples = {}
    for r in sorted(game.rows.values(), key=lambda x: (x.at, x.id)):
        if (
            r.kind == "half"
            and r.side
            and r.fields.get("pressure_code") in patterns
            and not pressure_conflict(r)
        ):
            examples.setdefault((r.side, r.fields["pressure_code"]), r)
    exchanges = [r for r in game.rows.values() if r.kind == "exchange"]
    if exchanges:
        result.extend(
            [
                "## Separate exchanges",
                "",
                "A phase can have several openings. The phase summary selects one exchange. These clips show the individual calls.",
                "",
            ]
        )
        for row in sorted(exchanges, key=lambda e: e.at):
            if row.side:
                label = (
                    "Timing conflicts with the recorded call"
                    if pressure_conflict(row)
                    else patterns.get(row.fields["pressure_code"], "Other exchange")
                )
                result.append(f"* {teams['AB'.index(row.side)]} · {label} · {cue(row)}")
        result.append("")
    if examples:
        result.extend(
            [
                "## What happened when both units threatened?",
                "",
                "First example of each pattern. A failed pass still counts as trying.",
                "",
                f"| What the defense faced | {teams[0]} | {teams[1]} |",
                "|---|---|---|",
            ]
        )
        for code, label in patterns.items():
            if any((s, code) in examples for s in "AB"):
                a, b = [cue(examples[s, code]) if (s, code) in examples else "—" for s in "AB"]
                result.append(f"| {label} | {a} | {b} |")
        result.append("")
