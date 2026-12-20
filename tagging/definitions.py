"""Small data-only author interface. More complex calculations belong in Python."""

import re

from .rows import COMMON_REQUIRED, LINKS, atom, numeric, require
from .stats import both

SLUG = re.compile("[a-z][a-z0-9_-]{0,30}")
WORD = re.compile("[a-z][a-z0-9_]{0,39}")
RESERVED = {*COMMON_REQUIRED, "all", "views", "history", "status", "checks"}
FIELDS = {
    *LINKS,
    "links",
    "number",
    "topic",
    "period",
    "outcome",
    "position",
    "score",
    "state",
    "confidence",
    "distance",
    "start_bounds",
    "end_bounds",
    "actor",
    "extent",
    "trigger",
    "unit",
    "final",
    "clock_sec",
    "clock_direction",
    "tentative",
    "basis",
    "low_m",
    "metres",
    "high_m",
    "score_a",
    "score_b",
    "absolute_score",
}


def text(value):
    return isinstance(value, str) and bool(value.strip())


def label(item):
    value = item.get("label")
    return text(value) and "|" not in value and "\n" not in value and len(value) <= 80


def words(values):
    return (
        isinstance(values, list)
        and all(text(v) and WORD.fullmatch(v) for v in values)
        and len(set(values)) == len(values)
    )


def accepts(domain, value):
    if domain is None:
        # This local read field was present but always null. No comparison can resolve it.
        return value is not None and bool(atom(value))
    if domain == "number":
        return numeric(value)
    if domain == "boolean":
        return type(value) is bool
    return isinstance(value, str) and value in domain


def validate_events(events):
    require(isinstance(events, dict) and events, "Supply at least one event.")
    roles, names = {}, set()
    for kind, spec in events.items():
        require(WORD.fullmatch(kind) and kind not in RESERVED, f"Invalid or reserved event {kind}.")
        require(
            isinstance(spec, dict)
            and label(spec)
            and set(spec)
            <= {"label", "actor", "outcomes", "roles", "multiple", "fields", "span", "judgment"},
            f"{kind} needs a short label and supported settings.",
        )
        for key in ("span", "judgment"):
            require(type(spec.get(key, False)) is bool, f"{kind} {key} must be boolean.")
        if "actor" in spec:
            require(text(spec["actor"]) and WORD.fullmatch(spec["actor"]), f"{kind} invalid actor.")
        if "outcomes" in spec:
            require(
                words(spec["outcomes"]) and spec["outcomes"], f"{kind} needs unique outcome codes."
            )
        require(isinstance(spec.get("roles", {}), dict), f"{kind} roles must be an object.")
        for role, side in spec.get("roles", {}).items():
            require(
                WORD.fullmatch(role) and role not in FIELDS and role != spec.get("actor"),
                f"{kind} invalid player role {role}.",
            )
            require(
                side in ("same", "other", "either") and roles.get(role, side) == side,
                f"Use one side for {role} throughout the sport. Choose same, other or either.",
            )
            roles[role] = side
        multiple = spec.get("multiple", [])
        require(
            words(multiple) and set(multiple) <= set(spec.get("roles", {})),
            f"{kind} may repeat only declared roles.",
        )
        require(isinstance(spec.get("fields", {}), dict), f"{kind} fields must be an object.")
        for key, domain in spec.get("fields", {}).items():
            require(WORD.fullmatch(key) and key not in FIELDS, f"Invalid field {key}.")
            require(
                domain in ("number", "boolean") or (words(domain) and domain),
                f"{kind} field {key} needs codes, number or boolean.",
            )
            names.add(key)
    require(not names.intersection(roles), "A field cannot also be a player role.")
    return roles


def validate_counts(events, counts, *, study=False):
    require(isinstance(counts, dict), "Counts must be an object.")
    allowed = {"label", "event", "where", "credit"}
    if study:
        allowed.update(("share", "attempt"))
    for name, spec in counts.items():
        require(
            re.fullmatch("[a-z][a-zA-Z0-9_]{0,49}", name)
            and name not in events
            and name != "observedShiftMinutes"
            and isinstance(spec, dict)
            and set(spec) <= allowed
            and label(spec)
            and text(spec.get("event"))
            and spec["event"] in events,
            f"Invalid count {name}. Give a unique name, event and label.",
        )
        event = events[spec["event"]]
        if "attempt" in spec:
            require(
                spec["event"].startswith("read.")
                and type(spec["attempt"]) is int
                and spec["attempt"] >= 0,
                f"{name} needs a saved attempt number on a read topic.",
            )
        role = spec.get("credit", "actor")
        require(
            text(role)
            and (role == "actor" or event.get("roles", {}).get(role) in ("same", "other")),
            f"{name} needs a role with a known team relation.",
        )
        domains = dict(event.get("fields", {}), outcome=event.get("outcomes", []))
        where = spec.get("where", {})
        share = spec.get("share", {})
        require(
            isinstance(share, dict) and ("share" not in spec or share),
            f"{name} needs a share condition.",
        )
        require(
            isinstance(where, dict) and (where or share or role != "actor" or "attempt" in spec),
            f"{name} needs a condition or a credit.",
        )
        require(not where.keys() & share.keys(), f"{name} filters its own share condition.")
        for key, value in (where | share).items():
            require(
                key in domains and accepts(domains[key], value),
                f"{name} has an invalid {key} filter.",
            )


def check_definition(spec):
    require(
        set(spec) <= {"id", "version", "brief", "score_unit", "events", "counts"},
        "Unknown sport setting. Use id, version, score_unit, brief, events and counts.",
    )
    require(text(spec.get("id")) and SLUG.fullmatch(spec["id"]), "Invalid sport id.")
    require(type(spec.get("version")) is int and spec["version"] == 1, "Use sport version 1.")
    require(
        text(spec.get("score_unit")) and WORD.fullmatch(spec["score_unit"]),
        "Supply a score_unit code.",
    )
    guide = spec.get("brief")
    require(
        text(guide) or isinstance(guide, list) and guide and all(map(text, guide)),
        "Write a short sport brief.",
    )
    roles = validate_events(spec.get("events"))
    validate_counts(spec["events"], spec.get("counts", {}))
    return roles


def matches(conditions):
    def include(row):
        known = True
        for key, expected in conditions.items():
            actual = row.fields.get(key)
            known = both(known, actual == expected if actual is not None else None)
        return known

    return include


def add_counts(book, events, counts, *, populations=None):
    for key, spec in counts.items():
        role = spec.get("credit", "actor")
        kind = spec["event"]
        opponent = events[kind].get("roles", {}).get(role) == "other"
        rows = populations.get(kind) if populations is not None else None
        if "attempt" in spec:
            rows = [r for r in rows if book.game.origins[r.id]["attempt"] == spec["attempt"]]
            require(rows, f"No {kind} observations from this attempt.")
        book.measure(
            key,
            kind,
            using=rows,
            success=matches(spec["share"]) if "share" in spec else None,
            where=matches(spec.get("where", {})),
            credit=role,
            opponent=opponent,
        )
