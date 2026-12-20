"""One editable game. Validate references and measurements, never decide a play."""

import json
import math
import re
from typing import NamedTuple

SIDES = ("A", "B")
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,59}")
CODE = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]{0,99}")
COMMON_SPANS = {"clock", "shift", "coverage"}
COMMON_REQUIRED = {
    "person": ["number"],
    "shift": ["position"],
    "clock": ["state"],
    "coverage": ["topic", "extent"],
    "scoreboard": ["score"],
    "period_start": [],
    "period_end": [],
    "read": ["topic"],
    "story": ["topic", "action"],
}
LINKS = ("phase", "action", "parent", "counter")
CONFIDENCE = ("high", "medium", "low", None)
EXTENTS = ("tracked", "partial", "unreadable", "unknown", "not_tracked")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def numeric(n):
    return type(n) in (float, int) and math.isfinite(n)


def atom(value):
    return (
        value is None
        or type(value) is bool
        or numeric(value)
        or (isinstance(value, str) and CODE.fullmatch(value))
    )


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


class Row(NamedTuple):
    kind: str
    id: str
    at: float
    end: float | None
    side: str | None
    actor: str | None
    fields: dict
    views: list
    note: str

    def overlaps(self, lo, hi):
        return self.at < hi and (self.end > lo if self.end is not None else self.at >= lo)

    def people(self, roles):
        for role in roles:
            value = self.fields.get(role)
            if isinstance(value, list):
                for person in value:
                    yield role, person
            elif value is not None:
                yield role, value

    def links(self):
        for name in LINKS:
            if self.fields.get(name):
                yield name, self.fields[name]
        for link in self.fields.get("links", []):
            yield link["relation"], link["id"]

    def references(self, roles):
        return {
            key for _, key in [("actor", self.actor), *self.people(roles), *self.links()] if key
        }


def valid_extra_links(items):
    return isinstance(items, list) and all(
        isinstance(link, dict)
        and set(link) == {"relation", "id"}
        and isinstance(link["relation"], str)
        and CODE.fullmatch(link["relation"])
        and link["relation"] not in LINKS
        and isinstance(link["id"], str)
        and IDENTIFIER.fullmatch(link["id"])
        for link in items
    )


def parse(raw, views, lo, hi, sport):
    require(isinstance(raw, list) and len(raw) == 9, "Need nine columns per row.")
    r = Row(*raw)
    require(isinstance(r.kind, str) and r.kind in sport.kinds, "Unknown row kind.")
    require(isinstance(r.id, str) and IDENTIFIER.fullmatch(r.id), "Use a short stable ID.")
    require(
        numeric(r.at) and lo <= r.at <= hi and (r.at < hi or r.kind == "period_end"),
        f"{r.id} outside assigned film.",
    )
    require(r.end is None or numeric(r.end) and r.at < r.end <= hi, f"{r.id} invalid end.")
    require(r.kind not in sport.spans or r.end is not None, f"{r.id} needs an interval.")
    require(r.side in (*SIDES, None), "Use A, B or null.")
    require(r.kind != "person" or r.side and r.actor is None, "Person needs a side and null actor.")
    require(r.kind not in sport.lineup or r.actor and r.side, "Supply player and side.")
    require(r.actor is None or isinstance(r.actor, str), "Actor must be a person ID or null.")
    require(isinstance(r.note, str) and r.note.strip(), "Include a short explanation.")
    require(
        isinstance(r.views, list)
        and r.views
        and all(isinstance(v, str) and v in views for v in r.views),
        f"{r.id} needs real view IDs.",
    )
    f = r.fields
    require(isinstance(f, dict), "Fields must be a JSON object.")
    for key in sport.required.get(r.kind, ()):
        require(key in f, f"{r.id} needs {key}. Use null for an unknown value.")
    for k, v in f.items():
        require(isinstance(k, str) and CODE.fullmatch(k), f"Invalid field on {r.id}.")
        if k == "number":
            valid = v is None or isinstance(v, str) and re.fullmatch("[0-9]{1,3}", v)
        elif k in ("start_bounds", "end_bounds", "distance"):
            valid = (
                isinstance(v, list)
                and len(v) == 3
                and all(map(numeric, v))
                and 0 <= v[0] <= v[1] <= v[2]
            )
            if k != "distance":
                valid = (
                    valid
                    and lo <= v[0]
                    and v[2] <= hi
                    and v[1] == (r.at if k == "start_bounds" else r.end)
                )
            else:
                valid = valid or v is None
        elif k == "score":
            valid = (
                isinstance(v, list) and len(v) == 2 and all(type(n) is int and n >= 0 for n in v)
            )
        elif k in ("period", "topic", "trigger", "outcome"):
            valid = v is None or isinstance(v, str) and CODE.fullmatch(v)
        elif k == "links":
            valid = valid_extra_links(v)
        elif k in sport.roles and isinstance(v, list):
            known = [p for p in v if p is not None]
            valid = (
                k in sport.multiple.get(r.kind, ())
                and all(isinstance(p, str) and IDENTIFIER.fullmatch(p) for p in known)
                and len(set(known)) == len(known)
            )
        elif k in sport.roles or k in LINKS:
            valid = v is None or isinstance(v, str) and IDENTIFIER.fullmatch(v)
        elif k == "confidence":
            valid = v in CONFIDENCE
        elif k == "extent":
            valid = v in EXTENTS
        else:
            valid = sport.valid_field(r, k, v)
        require(valid, f"{r.id} invalid {k}. Use coded values, put prose in the note.")
    if r.kind == "clock":
        require(
            f["state"] in ("running", "stopped", None) and not r.side,
            f"{r.id} state or team inconsistent.",
        )
    if r.kind == "scoreboard" and "final" in f:
        require(type(f["final"]) is bool, "Use true or false for a final score.")
    if r.kind in ("coverage", "story", "read"):
        require(isinstance(f["topic"], str), "Supply a topic code.")
    if r.kind == "story":
        require(r.side, f"{r.id} needs the team that should see this story.")
    sport.validate(r)
    return r


def validate_links(rows, sport):
    for r in rows.values():
        for role, person in [("actor", r.actor), *r.people(sport.roles)]:
            if person is None:
                continue
            require(
                person in rows and rows[person].kind == "person", f"{r.id} missing person {person}"
            )
            if r.side and (role == "actor" or role in sport.same_side):
                require(rows[person].side == r.side, f"{r.id} wrong side for {role}.")
            if r.side and role in sport.opponents:
                require(rows[person].side != r.side, f"{r.id} wrong side for {role}.")
        for role in sport.required.get(r.kind, ()):
            if role in LINKS:
                require(r.fields.get(role), f"{r.id} needs {role}.")
        seen = set()
        for role, key in r.links():
            require(
                key in rows
                and key != r.id
                and rows[key].kind != "person"
                and (role, key) not in seen,
                f"{r.id} invalid {role}.",
            )
            seen.add((role, key))
            sport.validate_link(r, role, rows[key])
