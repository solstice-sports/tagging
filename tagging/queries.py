"""Ask new questions of the local observations without modifying a game or using a model."""

import hashlib
import json
from collections import defaultdict

from . import CALCULATIONS
from .definitions import add_counts, validate_counts
from .rows import SIDES, Row, encode, numeric, require
from .sport import unique
from .stats import Book, table


def observations(game):
    """Project each private read topic as a separate set of observations for local queries."""
    book = Book(game)
    groups = defaultdict(list)
    for row in book.rows:
        if row.kind == "read":
            kind = "read." + row.fields["topic"]
            groups[kind].append(row)
    # Several readings may describe one play. A complete game does not imply
    # that a later question was asked at every possible opportunity.
    for kind in groups:
        for side in SIDES:
            book.coverage[side, kind] = False
    return book, groups


def observed_fields(rows):
    """Only accept filters supported by this topic's own coded observations."""
    values = defaultdict(list)
    for row in rows:
        for k, v in row.fields.items():
            if k != "topic":
                values[k].append(v)
    fields = {}
    for key, raw in values.items():
        seen = [v for v in raw if v is not None]
        if not seen:
            fields[key] = None
        elif all(isinstance(v, str) for v in seen):
            values_seen = set(seen)
            fields[key] = ["yes", "no"] if values_seen <= {"yes", "no"} else sorted(values_seen)
        elif all(map(numeric, seen)):
            fields[key] = "number"
        elif all(type(v) is bool for v in seen):
            fields[key] = "boolean"
    outcomes = fields.pop("outcome", [])
    return {"fields": fields, "outcomes": outcomes}


def study(game, path):
    sport = game.sport
    counts = json.loads(path.expanduser().read_text(encoding="utf-8"), object_pairs_hook=unique)
    require(counts, "Supply one or more named counts.")
    book, groups = observations(game)
    events = {**sport.events, **{k: observed_fields(v) for k, v in groups.items()}}
    validate_counts(events, counts, study=True)
    used = {name for name, _ in sport.highlights}
    require(not used.intersection(counts), "Give the extra counts new names.")
    book.rows = [sport.query_row(r) for r in book.rows]
    add_counts(book, events, counts, populations=groups)
    return {
        "run": game.config["run_id"],
        "revision": game.revision,
        "through": game.through,
        "assigned": game.assigned,
        "provisional": game.status()["provisional"],
        "sport": sport.id,
        "sport_hash": game.config.get("sport_hash"),
        "calculations": CALCULATIONS,
        "counts": counts,
        "study_hash": hashlib.sha256(encode(counts).encode()).hexdigest(),
        "measurements": {k: v for k, v in book.stats.items() if v},
    }


def measurements(game, subject, report=None):
    if report is not None:
        answer = report["measurements"].get(subject)
    else:
        book, groups = observations(game)
        for key, rows in groups.items():
            book.count(key, key, using=rows)
        answer = {**table(game).get(subject, {}), **book.stats.get(subject, {})}
    require(answer, "Choose team.A, team.B or player.ID with observations.")
    return answer


def first_look(start, end, fields, left, right, offset=None):
    """Use film seconds for local playback. Apply the source offset only to YouTube."""
    # A point can reference a lead-up or follow-through. Spans own only their own cues.
    lo, hi = (left, right) if end is None else (max(left, start), min(right, end))
    markers = {
        k: t for k, t in fields.items() if k.endswith("_at") and numeric(t) and lo <= t <= hi
    }
    at = start if end is None else min((t for t in markers.values() if t < end), default=start)
    times = [at, *markers.values()]
    early, late = min(times), max(times)
    if late - early > 140:
        early = late = at
    window = [max(left, early - 5), min(right, late + 6)]
    result = {"at": at, "watch": window}
    if markers:
        result["cues"] = markers
    if offset is not None:
        result["youtubeSec"] = max(0, at + offset)
        result["youtubeWatch"] = [max(0, t + offset) for t in window]
    return result


def replay(game, row):
    """Locate the decision, keeping the full event and any parent phase recoverable."""
    left, right = game.segment(row.at, closing=row.kind == "period_end")
    offset = game.config["offset"] if game.config.get("youtube") else None
    return {
        "start": row.at,
        "end": row.end,
        **first_look(row.at, row.end, row.fields, left, right, offset),
        **{
            k: row.fields[k]
            for k in ("phase", "action", "parent", "counter", "links")
            if row.fields.get(k)
        },
    }


def trace(game, rid):
    """Expand just one play. Keep withdrawn calls out of current measurements."""
    changes = game.changes(rid)
    require(changes, "Unknown observation. Choose an evidence ID from explain.")
    views = {}
    history = []
    for entry in changes:
        raw = entry["row"]
        if raw is None:
            history.append(entry)
            continue
        row = Row(*raw)
        views.update((key, game.views[key]) for key in row.views)
        history.append({**entry, "row": row._asdict(), "replay": replay(game, row)})

    def links():
        for row in game.rows.values():
            for relation, other in row.links():
                if row.id == rid:
                    yield "to", relation, game.rows[other]
                if other == rid:
                    yield "from", relation, row

    current = game.rows.get(rid)
    return {
        "id": rid,
        "run": game.config.get("run_id"),
        "sport": game.sport.id,
        "film": {
            "sha256": game.config.get("sha256"),
            "youtubeId": game.config.get("youtube"),
            "youtubeOffsetSec": game.config.get("offset", 0),
            "assigned": game.assigned,
        },
        "revision": game.revision,
        "withdrawn": current is None,
        "history": history,
        "views": views,
        "linkedRowsEditedLater": game.updated_links(current) if current else [],
        "links": [
            {
                "direction": direction,
                "relation": relation,
                "id": other.id,
                "kind": other.kind,
                "side": other.side,
                "topic": other.fields.get("topic"),
                "replay": replay(game, other),
            }
            for direction, relation, other in links()
        ],
    }


def explain(game, subject, name, extra=None, *, replays=False):
    report = study(game, extra) if extra else None
    stats = measurements(game, subject, report)
    if name is None:
        return {"subject": subject, "revision": game.revision, "metrics": sorted(stats)}
    require(
        name in stats,
        "No supported measurement. Available keys include " + ", ".join(sorted(stats)[:30]),
    )
    stat = stats[name]
    roles = {}
    for key in (
        "counted",
        "numerator",
        "denominator",
        "eligibilityUnknown",
        "outsideLiveClock",
        "unknown",
        "context",
        "tentative",
        "coverage",
    ):
        for rid in stat.get(key, ()):
            roles.setdefault(rid, []).append(key)
    facts = []
    sources = {}
    provisional = set(game.status()["provisional"])
    for rid in sorted(roles, key=lambda key: (game.rows[key].at, key)):
        row = game.rows[rid]
        changed = game.updated_links(row)
        if not replays:
            origin = game.origin(rid)
            attempt = origin["attempt"]
            sources[attempt] = {k: v for k, v in origin.items() if k in ("model", "question")}
        facts.append(
            {
                "id": rid,
                "kind": row.kind,
                "roles": roles[rid],
                **replay(game, row),
                "side": row.side,
                "actor": row.actor,
                "provisional": rid in provisional,
                "saved": game.origins[rid],
                **({"linkedRowsEditedLater": changed} if changed else {}),
                **(
                    {}
                    if replays
                    else {
                        "fields": row.fields,
                        "views": row.views,
                        "note": row.note,
                    }
                ),
            }
        )
    return {
        "subject": subject,
        "metric": name,
        "revision": game.revision,
        "run": game.config.get("run_id"),
        **(
            {"definition": report["counts"][name], "study_hash": report["study_hash"]}
            if report
            else {}
        ),
        **({"sources": sources} if sources else {}),
        "measurement": (
            {k: stat[k] for k in ("value", "unit", "topic", "exhaustive") if k in stat}
            if replays
            else stat
        ),
        "evidence": facts,
    }
