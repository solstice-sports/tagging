"""Quadball's rules and tactics, including the original astra.2 journals."""

from tagging.rows import COMMON_REQUIRED, COMMON_SPANS

from .checks import checks as checks
from .checks import support_check as support_check
from .portable import HISTORY as history
from .portable import competition as competition
from .portable import coverage_topics as coverage_topics
from .portable import describe as describe
from .portable import metric as metric
from .report import cue_time as cue_time
from .report import cues as cues
from .report import examples as examples
from .report import highlights as highlights
from .report import team_details as team_details
from .rows import ENUMS, KINDS, OUTCOMES, REQUIRED, ROLES, SPAN
from .rows import for_measurement as query_row
from .rows import for_save as for_save
from .rows import valid_field as valid_field
from .rows import validate as validate
from .rows import validate_link as validate_link
from .stats import table as table

id = "quadball"
__all__ = ["history", "query_row"]
prefix = ""
definition = {"id": id, "version": 1}
kinds = KINDS | set(COMMON_REQUIRED)
spans = SPAN | COMMON_SPANS
required = {**COMMON_REQUIRED, **REQUIRED}
roles = ROLES
multiple = {}
same_side = ("assist",)
opponents = ()
lineup = ("shift", "box")
exclusive = ("clock", "possession", "control")
requires_clock = True

# The same simple count interface works over existing journals. Keep each
# filter tied to the play where it actually has meaning.
events = {
    "pass": {
        "fields": {
            "ball": ["quaffle", "bludger"],
            "direction": ["in", "out", "across", "front"],
            "behind": ENUMS["behind"],
            "lost": ENUMS["lost"],
            "hoop_end": ENUMS["hoop_end"],
            "play_context": ENUMS["play_context"],
        }
    },
    "handoff": {"fields": {"ball": ["quaffle", "bludger"]}},
    "shot": {"roles": {"assist": "same"}},
    "dunk": {"roles": {"assist": "same"}},
    "goal": {"roles": {"assist": "same"}},
    "beat": {},
    "half": {
        "fields": {
            k: ENUMS[k]
            for k in ("b_pressure", "c_pressure", "c_loss", "b_loss", "b_risk", "c_risk")
        }
    },
    "break": {"fields": {k: ENUMS[k] for k in ("opportunity", "choice")}},
    "decision": {"fields": {k: ENUMS[k] for k in ("chance", "risk")}},
    "reception": {
        "fields": {k: ENUMS[k] for k in ("close", "loaded_threat", "usable", "took_space")}
    },
    "shape": {
        "fields": {
            "stage": ["setup", "commit", "reset"],
            "near": "number",
            "defense": ["split", "stack", "diagonal", "level", "other"],
        }
    },
}
for kind in ("half", "exchange"):
    events.setdefault(kind, {"fields": {}})["fields"].update(
        {
            k: ("yes", "no")
            for k in (
                "b_pressure",
                "c_pressure",
                "pressure_overlap",
                "shared_target",
                "cover_removed",
                "opening_used",
            )
        }
    )
for kind, values in OUTCOMES.items():
    events[kind]["outcomes"] = [v for v in values if v is not None]


def public_fields(row, attributes):
    # The established quadball contract includes coded scouting attributes.
    return attributes
