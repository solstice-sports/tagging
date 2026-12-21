"""Quadball vocabulary. Interpret awards and compact pressure calls only here."""

import re

from tagging.rows import CODE, atom, encode, numeric, require

SPAN = {
    "box",
    "possession",
    "control",
    "holder",
    "half",
    "availability",
    "attack",
}
ACTIONS = [
    "shot",
    "dunk",
    "pass",
    "handoff",
    "drive",
    "tackle",
    "pick",
    "beat",
    "attempt",
    "turnover",
]
KINDS = (
    SPAN
    | set(ACTIONS)
    | {
        "goal",
        "flag_release",
        "flag_catch",
        "card",
        "foul",
        "touch",
        "pickup",
        "fake",
        "drop",
        "recovery",
        "reset",
        "reception",
        "cut",
        "shape",
        "break",
        "support",
        "decision",
        "exchange",
    }
)
ROLES = ["target", "receiver", "assist", "defender", "defender2", "next_holder", "partner"]
YES_NO = ("yes", "no", None)
PRESSURE = (
    "b_pressure",
    "c_pressure",
    "pressure_overlap",
    "shared_target",
    "cover_removed",
    "opening_used",
)
FINISHES = ("goal", "missed", "beaten", "saved", "blocked", None)
TRANSFERS = (
    "complete",
    "incomplete",
    "intercepted",
    "missed",
    "dropped",
    "deflected",
    "out",
    "blocked",
    "turnover",
    None,
)
OUTCOMES = {
    "shot": FINISHES,
    "dunk": FINISHES,
    "pass": TRANSFERS,
    "handoff": TRANSFERS,
    "beat": ("hit", "miss", "caught", "blocked", "deflected", "ineffective", "out", None),
}
ENUMS = {
    "position": ("keeper", "chaser", "seeker", "beater", None),
    "chance": ("low", "medium", "high", None),
    "risk": ("low", "medium", "high", None),
    "opportunity": ("clear", "marginal", "none", None),
    "choice": ("carry", "pass", "delay", "decline", "forced_reset", None),
    "coord": ("linked", "separate", "one", "neither", None),
    "hoop_end": ("attacking", "defending", None),
    "play_context": ("open_play", "restart", "forced_reset", None),
    **{
        key: YES_NO
        for key in [
            "close",
            "loaded_threat",
            "usable",
            "behind",
            "lost",
            "took_space",
            "b_pressure",
            "c_pressure",
            "b_risk",
            "c_risk",
            "b_loss",
            "c_loss",
            "b_recovered",
            "c_recovered",
            "on_broom",
            "unloaded",
        ]
    },
}
BREAK_COUNTS = {"runners": 3, "beaters": 2, "bring": 2, "throw": 2}
COUNTS = {
    "near": 2,
    "back": 4,
    "on_back": 4,
    "loaded_back": 2,
    "other_threats": 2,
    **BREAK_COUNTS,
    "protect": 2,
    "in_front": 4,
    "behind_hoops": 4,
}
REQUIRED = {
    "possession": ["state"],
    "control": ["state"],
    "decision": ["action", "chance", "risk"],
    "shape": ["phase", "stage"],
    "break": ["opportunity", "choice"],
    "support": ["parent"],
    "exchange": ["phase", "pressure_code"],
    **{kind: ["outcome"] for kind in ACTIONS if kind != "turnover"},
}


def is_goal(row):
    return row.kind == "goal" or (row.kind in ("shot", "dunk") and row.fields["outcome"] == "goal")


def flag_award(row):
    """A pull and a ruling are separate observations, including on older journals."""
    f = row.fields
    ruling = {"good": True, "awarded": True, "disallowed": False, "no_good": False}.get(
        f.get("outcome")
    )
    stated = f.get("awarded", ruling)
    if type(stated) is bool and (ruling is None or ruling is stated):
        return stated
    return None


def point_scores(rows, rules):
    """Only older, consistently point-based MLQ boards have an implicit unit."""
    boards = [
        r
        for r in rows
        if r.kind == "scoreboard"
        and "score" in r.fields
        and not r.fields.get("tentative")
        and r.fields.get("basis") not in ("inferred", "reconstructed", "estimate")
    ]
    implicit = rules.lower() == "mlq" and all(
        r.fields.get("unit", "points") == "points" for r in boards
    )
    default = "points" if implicit else None
    points = [r for r in boards if r.fields.get("unit", default) == "points"]
    finals = {tuple(r.fields["score"]) for r in points if r.fields.get("final")}
    return {r.id for r in points if len(finals) <= 1 or not r.fields.get("final")}


def pressure_fields(code):
    """One exchange. The first two positions also record pressure across the phase."""
    require(
        isinstance(code, str) and re.fullmatch(r"[01?]{2}[01?-]{4}", code),
        "Use six pressure_code characters in BQTSRU order.",
    )
    if "0" in code[:2]:
        require(code[2:] == "----", "Use four dashes after an absent threat.")
    else:
        require("-" not in code[2:5], "Use 1, 0 or ? for overlap, target and cover.")
        require(
            code[5] in {"0": "-", "1": "10?", "?": "?"}[code[4]],
            "Rate use only for removed cover. Use - for no cover removed, ? if unclear.",
        )
        require(
            code[5] != "1" or code == "111111",
            "Use requires overlapping threats on the same target and a change in cover.",
        )
    return {k: {"1": "yes", "0": "no"}.get(v) for k, v in zip(PRESSURE, code)}


def pressure_conflict(row):
    f = row.fields
    if row.kind not in ("half", "exchange") or f.get("pressure_code") != "111111":
        return False
    opened, used, covered = (f.get(k) for k in ("open_at", "use_at", "cover_at"))
    return numeric(used) and (
        numeric(opened) and used < opened or numeric(covered) and used >= covered
    )


def quaffle_catch(row, rows):
    action = rows.get(row.fields.get("action"))
    balls = {r.fields["ball"] for r in (row, action) if r and "ball" in r.fields}
    if not balls:
        return True  # Older unqualified reception rows describe quaffle play.
    balls.discard(None)
    if len(balls) == 1:
        return {"quaffle": True, "bludger": False}.get(balls.pop())
    return None


def for_measurement(row):
    """Expand compact observations for coaches without rewriting the journal."""
    if row.kind in ("half", "exchange") and "pressure_code" in row.fields:
        fields = row.fields.copy()
        fields.update(pressure_fields(fields.pop("pressure_code")))
        if pressure_conflict(row):
            # Preserve the original call in the journal. Its timing cannot support a hit.
            fields["opening_used"] = None
        return row._replace(fields=fields)
    # Unqualified attempts and turnovers refer to the quaffle.
    if row.kind not in ("attempt", "turnover"):
        return row
    ball = row.fields.get("ball", "quaffle")
    if ball == "quaffle":
        return row
    kind = {
        ("attempt", "flag"): "flag_attempt",
        ("turnover", "bludger"): "bludger_turnover",
    }.get((row.kind, ball), "other_" + row.kind)
    return row._replace(kind=kind)


def valid_field(r, k, v):
    f = r.fields
    if k == "pressure_code":
        require(
            r.kind in ("half", "exchange"), "Use pressure_code only on a half or linked exchange."
        )
        require(
            not any(name in f for name in (*PRESSURE, "coord")),
            "Give pressure_code alone without duplicate pressure or coord fields.",
        )
        pressure_fields(v)
        return True
    if k in ("offense", "defense", "job1", "job2"):
        return v is None or isinstance(v, str) and CODE.fullmatch(v)
    if k in COUNTS:
        return v is None or type(v) is int and 0 <= v <= COUNTS[k]
    if k in ENUMS:
        return v in ENUMS[k]
    return atom(v)


def validate(r):
    f = r.fields
    if r.kind in ("possession", "control"):
        choices = {
            "possession": ("held", "loose", None),
            "control": ("held", "neither", None),
        }
        require(
            f["state"] in choices[r.kind] and bool(r.side) == (f["state"] == "held"),
            f"{r.id} state or team inconsistent.",
        )
    if r.kind == "break":
        for a, b in [("on_back", "back"), ("bring", "beaters"), ("throw", "beaters")]:
            if f.get(a) is not None and f.get(b) is not None:
                require(f[a] <= f[b], f"{a} cannot exceed {b}.")
        require(
            sum(f.get(k) or 0 for k in ("loaded_back", "other_threats")) <= 2,
            "Do not count the same defending beater twice.",
        )
    if r.kind == "half" and f.get("coord") in ("linked", "separate"):
        require(
            f.get("b_pressure") == f.get("c_pressure") == "yes",
            "Judge linked or separate only when both units exerted pressure.",
        )
    if r.kind == "shape":
        require(
            f["stage"] in ("setup", "commit", "reset"), "Use a setup, commit or reset snapshot."
        )


def validate_link(r, role, other):
    if role == "phase":
        require(
            other.kind == "half"
            and other.at <= r.at < other.end
            and (r.end is None or r.end <= other.end),
            f"{r.id} outside half.",
        )
        if r.kind in ("shape", "cut", "availability", "exchange"):
            require(r.side == other.side, f"{r.id} must use the attacking team.")
        if r.kind == "exchange":
            for k in ("b_at", "q_at", "open_at", "use_at", "cover_at"):
                t = r.fields.get(k)
                require(
                    t is None or numeric(t) and other.at <= t <= other.end,
                    f"{r.id} keep exchange cue times inside the half.",
                )
    if role == "action" and r.kind == "decision":
        require(
            not (r.side and other.side) or r.side == other.side, f"{r.id} wrong team for decision."
        )
        require(
            other.kind in ACTIONS + ["goal"]
            and (not r.actor or not other.actor or r.actor == other.actor),
            f"{r.id} needs its creator's action.",
        )
    if role == "parent" and r.kind == "support":
        require(other.kind == "break", f"{r.id} needs a break.")


def for_save(row, rows):
    """Normalize only the small vocabulary used in formulas, leaving free detail intact."""
    r = row
    f = r.fields
    if (
        r.actor
        and r.side is None
        and r.kind
        in (
            *ACTIONS,
            "goal",
            "flag_catch",
            "card",
            "foul",
            "decision",
            "reception",
            "cut",
            "pickup",
            "support",
        )
    ):
        r = r._replace(side=rows[r.actor].side)
    if is_goal(r) and not r.side and f.get("assist"):
        r = r._replace(side=rows[f["assist"]].side)
    if r.kind in ("goal", "shot", "dunk"):
        require(
            f.get("ball") in ("quaffle", None), f"{r.id} only the quaffle can score a hoop goal."
        )
    if r.kind in ("attempt", "turnover"):
        other = "flag" if r.kind == "attempt" else "bludger"
        require(
            f.get("ball") in ("quaffle", other, None),
            f"{r.id} use ball quaffle, {other} or null.",
        )
    if r.kind == "flag_catch" and f.get("awarded") is not None:
        require(type(f["awarded"]) is bool, f"{r.id} use true, false or null for awarded.")
        require(flag_award(r) is not None, f"{r.id} awarded and outcome disagree.")
    if r.kind == "scoreboard":
        require(
            f.get("unit") in ("points", "goals", None), f"{r.id} use unit points, goals or null."
        )
    if r.kind == "decision":
        require("creator" not in f, f"{r.id} put the creator in the actor column.")
        other = rows[f["action"]]
        if other.actor and not r.actor:
            r = r._replace(actor=other.actor, side=r.side or rows[other.actor].side)
    if r.kind in OUTCOMES:
        outcome = f["outcome"]
        if r.kind in ("shot", "dunk"):
            outcome = {
                "miss": "missed",
                "wide": "missed",
                "block": "blocked",
                "save": "saved",
                "beat": "beaten",
            }.get(outcome, outcome)
        elif r.kind in ("pass", "handoff"):
            outcome = {
                "completed": "complete",
                "miss": "missed",
                "drop": "dropped",
                "interception": "intercepted",
            }.get(outcome, outcome)
            require(
                f.get("ball") in (None, "quaffle", "bludger"),
                f"{r.id} use ball quaffle, bludger or null.",
            )
            require(
                f.get("direction") in (None, "in", "out", "across", "front"),
                f"{r.id} use direction in, out, across, front or null.",
            )
            if f.get("direction"):
                behind = "no" if f["direction"] == "front" else "yes"
                require(f.get("behind") in (None, behind), f"{r.id} behind and direction disagree.")
                f = dict(f, behind=behind)
        elif outcome == "missed":
            outcome = "miss"
        require(
            outcome in OUTCOMES[r.kind],
            f"{r.id} use outcome {encode(OUTCOMES[r.kind])}, put detail in the note.",
        )
        r = r._replace(fields=dict(f, outcome=outcome))
    if r.kind == "attempt":
        require(f["outcome"] != "goal", f"{r.id} record the made shot, dunk or goal once.")
    if r.kind == "shape":
        require(
            f.get("defense") in (None, "split", "stack", "diagonal", "level", "other"),
            f"{r.id} use defense split, stack, diagonal, level, other or null.",
        )
        require(
            (f.get("in_front") or 0) + (f.get("behind_hoops") or 0) <= 4,
            f"{r.id} at most four attacking quaffle players.",
        )
    return r
