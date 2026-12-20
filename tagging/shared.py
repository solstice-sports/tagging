"""Follow a shared Astra measurement to the film. No database, recording or model required."""

import json
from collections import defaultdict

from . import LEGACY_VERSION, VERSION, tagged
from .queries import first_look
from .rows import numeric, require
from .sport import unique


def contributors(cell):
    """Astra uses coverage fact IDs for unknowns, span references for tracked time."""
    roles = defaultdict(list)
    for item in cell["contributions"]:
        key, evidence = item["role"], item["evidence"]
        for fid in evidence["factIds"]:
            roles[fid].append("unknown" if key == "coverage" else key)
        for ref in evidence["sourceRefs"]:
            if ref["kind"] == "coverage":
                roles[ref["id"]].append("coverage")
    for ref in cell["sourceRefs"]:
        if ref["kind"] in ("tentative", "eligibilityUnknown"):
            roles[ref["id"]].append(ref["kind"])
    return roles


def time_of(fact):
    time = fact["time"]
    if "span" in time:
        return time["span"]["startSec"], time["span"]["endSec"]
    return time["filmSec"], None


def shared(doc, subject, name, replays):
    run = doc["run"]
    require(
        doc["format"] == "solstice.tagged-game"
        and doc["version"] == 1
        and run["producerVersion"] in (VERSION, LEGACY_VERSION),
        "Use a Tagged Game v1 file from this kit.",
    )
    tagged.check(doc)
    film = doc["film"]
    offset = film["youtubeOffsetSec"] if film else None
    require(offset is None or numeric(offset), "Invalid film offset.")
    segments = [(s["startSec"], s["endSec"]) for s in doc["game"]["filmSpans"]]
    require(
        all(numeric(a) and numeric(b) and 0 <= a < b for a, b in segments), "Invalid film span."
    )
    sides = {t["id"]: t["side"].upper() for t in doc["teams"]}
    facts = {f["id"]: f for f in doc["facts"]}
    fields = {}
    by_topic = defaultdict(list)
    neighbors = defaultdict(list)
    for fid, f in facts.items():
        fields[fid] = unique((x["key"], x["value"]) for x in f["attributes"])
        kind, topic = f["kind"], fields[fid].get("topic")
        if (
            topic
            and (kind == "scouted_read" or kind.endswith(".read"))
            and f["teamId"]
            and subject == "team." + sides[f["teamId"]]
        ):
            by_topic["read." + topic].append(fid)
        for edge in f["links"]:
            target, key = edge["factId"], edge["relation"]
            require(target in facts, "Missing linked observation.")
            neighbors[fid].append(("to", key, target))
            neighbors[target].append(("from", key, fid))

    cells = {c["metricId"]: c for c in doc["cells"] if c["rowId"] == subject}
    metrics = {m["id"]: m for m in doc["metrics"] if m["id"] in cells}
    require(metrics or by_topic, "Choose a team or player with observations in this file.")
    result = {
        "source": "shared",
        "run": run["id"],
        "subject": subject,
        "completeness": run["completeness"],
        "youtubeId": film["youtubeId"] if film else None,
    }
    if not name:
        return {**result, "metrics": sorted([*metrics, *by_topic])}
    if name in by_topic:
        roles = {fid: ["counted"] for fid in by_topic[name]}
        measurement = {"value": len(roles), "unit": "observations", "exhaustive": False}
    else:
        if name not in cells:
            keys = []
            for key, item in metrics.items():
                leaf = item["sourcePath"][-1]
                short = (
                    leaf.split(".", 2)[-1]
                    if leaf.startswith("sport.")
                    else leaf.removeprefix("observed.")
                )
                if name in (short, leaf):
                    keys.append(key)
            require(len(keys) == 1, "Omit the metric to list exact keys for this subject.")
            name = keys[0]
        cell = cells[name]
        roles = contributors(cell)
        measurement = {
            "value": cell["value"],
            "unit": metrics[name]["unit"],
            "exhaustive": {"kind": "scope", "id": "tracked"} in cell["sourceRefs"],
        }
    require(set(roles) <= facts.keys(), "Missing contributor to this measurement.")

    def nearby(direction, relation, other):
        f = facts[other]
        return {
            "id": other,
            "direction": direction,
            "relation": relation,
            "kind": f["kind"],
            "side": sides.get(f["teamId"]),
            "start": time_of(f)[0],
            "topic": fields[other].get("topic"),
        }

    def describe(fid):
        f, values = facts[fid], fields[fid]
        start, end = time_of(f)
        require(
            numeric(start) and (end is None or numeric(end) and start <= end), "Invalid fact time."
        )
        span = next(((a, b) for a, b in segments if a <= start < b), None)
        if span is None:
            span = next(((a, b) for a, b in segments if start == b), None)
        require(span and (end is None or end <= span[1]), "Fact lies outside the assigned film.")
        markers = {
            k: v
            for k, v in values.items()
            if k.endswith("_at") and numeric(v) and span[0] <= v <= span[1]
        }
        # A span can start well before the first recorded cue. Keep the full span too.
        at = min(
            (v for v in markers.values() if end is not None and start <= v < end), default=start
        )
        row = {
            "id": fid,
            "kind": f["kind"],
            "roles": roles[fid],
            "side": sides.get(f["teamId"]),
            "start": start,
            "end": end,
            **first_look(at, markers, *span, offset),
            "links": [nearby(*edge) for edge in neighbors[fid]],
        }
        if not replays:
            row.update(fields=values, value=f["value"], people=f["people"], quality=f["quality"])
        return row

    evidence = sorted(map(describe, roles), key=lambda r: (r["start"], r["id"]))
    return {**result, "metric": name, "measurement": measurement, "evidence": evidence}


def explain_file(path, subject, name=None, *, replays=False):
    require(
        path.suffix.lower() == ".json", "Choose a game folder or a shared Tagged Game JSON file."
    )
    try:
        doc = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
        return shared(doc, subject, name, replays)
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError, RecursionError) as exc:
        raise ValueError("Incomplete or malformed Tagged Game v1 file.") from exc
