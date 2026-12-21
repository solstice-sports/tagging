"""Project quadball awards and measurements into Solstice's existing definitions."""

import hashlib
import json
import math

from tagging import ROOT

from .rows import flag_award, for_measurement, is_goal, point_scores

HISTORY = json.loads((ROOT / "history.json").read_text(encoding="utf-8"))
NATIVE = {
    "box": ("box_stay", "participation", "in_box"),
    "control": ("control_interval", "control", None),
    "possession": ("possession", "possession", None),
    "holder": ("holder_observation", "control", "holder"),
    "shot": ("shot", "shots", "shooter"),
    "dunk": ("attempt", "shots", "shooter"),
    "attempt": ("attempt", "shots", "shooter"),
    "flag_attempt": ("flag_attempt", "flag", "seeker"),
    "turnover": ("turnover", "turnovers", "player"),
    "bludger_turnover": ("bludger_turnover", "control", "actor"),
    "card": ("card", "cards", "penalized"),
    "foul": ("foul", "fouls", "player"),
    "flag_catch": ("flag_catch", "flag", "catcher"),
    "flag_release": ("flag_release", "flag", None),
}


def describe(r):
    """Return the fact's vocabulary, primary credit, value and public fields."""
    if r.kind == "exchange":
        return "scouted_exchange", "judgment", None, None, for_measurement(r).fields
    r = for_measurement(r)
    f = r.fields
    kind, family, role = NATIVE.get(r.kind, ("scouted_" + r.kind, "scouting", "actor"))
    if is_goal(r):
        kind, family, role = "goal", "goals", "scorer"
    if r.kind == "flag_catch" and flag_award(r) is not True:
        kind, role = "flag_pull", "puller"
    if not r.actor and kind not in (
        "goal",
        "turnover",
        "shot",
        "attempt",
        "flag_attempt",
        "bludger_turnover",
    ):
        role = None
    fields = dict(f)
    if r.kind in ("shot", "dunk", "attempt"):
        fields["method"] = r.kind
    value = f.get("outcome", f.get("state", f.get("position")))
    if is_goal(r):
        value = "goal"
    if r.kind in ("possession", "control"):
        value = "has_" + r.kind if r.side else (value or "unknown")
    return kind, family, role, value, fields


def comparison(name):
    entry = HISTORY["results"].get(name)
    if not entry:
        return []
    measures = [{"key": k, "value": v, "unit": "count"} for k, v in entry.items() if k != "method"]
    return [
        {
            "reference": "quadball-reference-hand-tagged",
            "method": entry["method"],
            "scope": "astra.twoDevelopmentBroadcasts.202612",
            "measures": measures,
        }
    ]


def metric_code(section, name):
    root = (
        "site.box"
        if name in ("goals", "assists", "minutesPlayed", "turnovers", "plus", "minus")
        else "astra"
    )
    key = f"{root}.{section}.{name}"
    if len(key) > 128:
        key = key[:106] + "." + hashlib.sha256(key.encode()).hexdigest()[:16]
    return key


def metric(section, name, detail):
    # Solstice recognizes formulas by the field in sourcePath, even for
    # astra.* metrics. An exact reducer can turn a clock gap or unknown
    # credit into a number and discard the evidence of uncertainty.
    observed = (
        detail.get("unknown")
        or detail.get("outsideLiveClock")
        or (detail["unit"] == "minutes" and detail.get("bounds"))
    )
    native = metric_code(section, name).startswith("site.box.") or name in (
        "controlMinutes",
        "cards",
        "fouls",
        "catches",
    )
    # A zero backed by a rejected pull needs its own evidence. The
    # native catch reducer only returns awarded plays and coverage.
    preserve = (observed and native) or (name == "catches" and not detail.get("counted"))
    field = "observed." + name if preserve else name
    metric = metric_code(section, field)
    path = metric.split(".", 2)[1:] if metric.startswith("astra.") else metric.split(".")[1:]
    value = detail["value"]
    if name in ("minutesPlayed", "controlMinutes") and value is not None:
        # The app's native minutes formulas round to a tenth.
        value = math.floor(detail["seconds"] / 6 + 0.5) / 10
    return (
        metric,
        path,
        value,
        comparison("scorers" if name == "goals" and section == "players" else name),
    )


def competition(config, rows):
    mlq = config["rules"].lower() == "mlq"
    return (
        point_scores(rows, config["rules"]),
        "mlq" if mlq else None,
        {"goalPoints": 10, "catchPoints": 35, "catchEndRule": None} if mlq else None,
    )


coverage_topics = (
    "clock",
    "participation",
    "goals",
    "assists",
    "cards",
    "fouls",
    "flag",
    "shots",
    "turnovers",
    "possession",
    "control",
    "actions",
    "half",
    "shape",
    "break",
    "reception",
    "cut",
    "decision",
)
