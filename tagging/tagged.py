"""Portable Solstice Tagged Game v1 writer. Only structured fields cross this boundary."""

import hashlib
import re
from collections import Counter

from sports import default_sport

from . import CALCULATIONS, LEGACY_VERSION, VERSION
from .rows import LINKS, encode, require
from .timeline import merged, tracked

__all__ = ["build", "check", "comparison"]

COMMON = {
    "shift": ("shift", "participation", "on_pitch"),
    "clock": ("clock_interval", "clock", None),
    "person": ("identification", "participation", "player"),
    "scoreboard": ("score_anchor", "scores", None),
}


def comparison(name):
    """Compatibility for existing quadball callers. New reports ask the selected sport."""
    return default_sport().portable.comparison(name)


def span(a, b):
    return {"startSec": a, "endSec": b}


def timing(r):
    def bounds(key, best):
        if key not in r.fields:
            return {"bestSec": best}
        lo, _, hi = r.fields[key]
        return {"earliestSec": lo, "bestSec": best, "latestSec": hi}

    start = bounds("start_bounds", r.at)
    if r.end is None:
        return {"filmSec": r.at, "bracket": start}
    return {
        "span": span(r.at, r.end),
        "startBracket": start,
        "endBracket": bounds("end_bounds", r.end),
    }


def evidence(facts=(), views=(), *, precise=False):
    spans = [(v["start"], v["end"]) for v in views]
    if precise:
        intervals = []
        for v in views:
            if v["frame_times"]:
                intervals.extend(v.get("picture_spans", [[v["start"], v["end"]]]))
            if v["audio_seconds"]:
                intervals.append([v["start"], min(v["end"], v["start"] + v["audio_seconds"])])
        spans = merged(intervals)
    return {
        "factIds": list(facts),
        "spans": [span(a, b) for a, b in spans],
        "pointSecs": [],
        "stillIds": [],
        "sourceRefs": [{"kind": "view", "id": v["id"]} for v in views],
    }


def signals(fields=None):
    result = [{"kind": "status", "code": "inferred"}]
    if fields and fields.get("confidence"):
        result.append(
            {"kind": "source_confidence", "scale": "ordinal", "value": fields["confidence"]}
        )
    return result


def score(values):
    return {"a": values[0], "b": values[1]} if values else None


def fact(game, team_ids, r, index, points):
    f = dict(r.fields)
    if "score" in f and r.id not in points:
        f["score_a"], f["score_b"] = f["score"]
    if f.get("distance"):
        f.update(zip(("low_m", "metres", "high_m"), f["distance"]))
    if r.kind in COMMON:
        kind, family, role = COMMON[r.kind]
        value = f.get("outcome", f.get("state", f.get("position")))
        if r.kind == "shift":
            value = f["position"]
        if r.kind == "clock":
            value = "live" if value == "running" else (value or "unknown")
            f.pop("state", None)
        if r.kind == "scoreboard" and r.id not in points:
            kind = "score_observation"
    else:
        kind, family, role, value, f = game.sport.describe(r._replace(fields=f))
    people = []
    if role:
        people.append({"role": role, "personId": r.id if r.kind == "person" else r.actor})
    # A role with a null person means a known credit to an unidentified player in V1.
    # In this record a null assist means no supported attribution.
    people.extend({"role": k, "personId": p} for k, p in r.people(game.sport.roles))
    links = [{"relation": k, "factId": key} for k, key in r.links()]
    hidden = {
        *game.sport.roles,
        *LINKS,
        "links",
        "confidence",
        "number",
        "score",
        "distance",
        "start_bounds",
        "end_bounds",
    }
    attrs = {k: v for k, v in f.items() if k not in hidden}
    attrs = game.sport.public_fields(r, attrs)
    return {
        "id": r.id,
        "kind": kind,
        "family": family,
        "sequence": index,
        "period": f.get("period"),
        "teamId": team_ids.get(r.side),
        "people": people,
        "relatedFactIds": list(dict.fromkeys(s["factId"] for s in links)),
        "links": links,
        "time": timing(r),
        "gameTimeSec": None,
        "scoreAfter": score(f["score"]) if r.id in points else None,
        "value": value,
        "attributes": [{"key": k, "value": v} for k, v in attrs.items()],
        "quality": signals(f),
        "evidence": [
            evidence(views=[game.views[k] for k in r.views], precise="sport" in game.config)
        ],
        "provenance": [{"kind": "astra", "id": r.id}],
    }


def cell_id(game, order, subject, metric):
    if "sport" not in game.config:
        return f"cell.{order}.{metric}"
    identity = encode([game.sport.id, CALCULATIONS, subject, metric])
    return "cell." + hashlib.sha256(identity.encode()).hexdigest()[:32]


def measurements(game, team_ids, stats):
    rows, metrics, cells = [], {}, []
    for order, (subject, amounts) in enumerate(stats.items()):
        kind, key = subject.split(".", 1)
        player = kind == "player"
        side = game.rows[key].side if player else key
        section = "players" if player else "teams"
        rows.append(
            {
                "id": subject,
                "section": section,
                "teamId": team_ids[side],
                "personIds": [key] if player else [],
                "dimensions": [],
                "order": order,
            }
        )
        for name, detail in amounts.items():
            metric, path, value, comparisons = game.sport.metric(section, name, detail)
            if metric not in metrics:
                metrics[metric] = {
                    "id": metric,
                    "section": section,
                    "sourcePath": path,
                    "labelKey": metric,
                    "unit": detail["unit"],
                    "recipe": None,
                    "dependencies": [],
                    "order": len(metrics),
                    "comparison": comparisons,
                    "quality": signals(),
                }
            contributions = []
            for field in ("counted", "numerator", "denominator", "context", "unknown"):
                if detail.get(field):
                    contributions.append(
                        {
                            "role": "coverage" if field == "unknown" else field,
                            "evidence": evidence(detail[field]),
                        }
                    )
            if detail.get("coverage"):
                # A measured zero is backed by the tracked interval, not a nonexistent play.
                proof = evidence()
                for key in detail["coverage"]:
                    r = game.rows[key]
                    proof["spans"].append(span(r.at, r.end))
                    proof["sourceRefs"].append({"kind": "coverage", "id": key})
                contributions.append({"role": "coverage", "evidence": proof})
            quality = signals()
            if detail.get("bounds"):
                low, _, high = detail["bounds"]
                quality.append(
                    {"kind": "value_bounds", "low": low, "high": high, "unit": detail["unit"]}
                )
            refs = [{"kind": "scope", "id": "tracked" if detail["exhaustive"] else "partial"}]
            if "sport" in game.config:
                for reason in ("eligibilityUnknown", "tentative"):
                    refs.extend({"kind": reason, "id": key} for key in detail.get(reason, ()))
            cells.append(
                {
                    "id": cell_id(game, order, subject, metric),
                    "rowId": subject,
                    "metricId": metric,
                    "value": value,
                    "quality": quality,
                    "contributions": contributions,
                    "sourceRefs": refs,
                }
            )
    return rows, list(metrics.values()), cells


def build(game, stats):
    c = game.config
    teams = [
        {"id": t["id"], "side": side.lower(), "name": t["name"], "shortName": side, "kit": []}
        for t, side in zip(c["teams"], "AB")
    ]
    team_ids = {t["shortName"]: t["id"] for t in teams}
    source = sorted(game.rows.values(), key=lambda r: (r.at, r.id))
    people, coverage = [], []
    for r in source:
        if r.kind == "person":
            shifts = [s for s in source if s.kind == "shift" and s.actor == r.id]
            roles = Counter(s.fields["position"] for s in shifts if s.fields["position"])
            people.append(
                {
                    "id": r.id,
                    "teamId": team_ids[r.side],
                    "number": r.fields["number"],
                    "position": next(iter(roles)) if len(roles) == 1 else None,
                    "positions": [{"position": k, "value": None, "unit": "minutes"} for k in roles],
                    "rosterSourceRef": None,
                    "quality": signals(r.fields),
                    "stillIds": [],
                    "shiftFactIds": [s.id for s in shifts],
                }
            )
        if r.kind == "coverage":
            item = {
                "id": r.id,
                "family": game.sport.prefix + r.fields["topic"],
                "status": r.fields["extent"],
                "spans": [span(r.at, r.end)],
                "quality": signals(r.fields),
            }
            if r.side:
                item["rowId"] = "team." + r.side
            coverage.append(item)
    points, ruleset, rules = game.sport.competition(c, source)
    if not game.done and "sport" in c:
        # Edits ahead of the checkpoint are available for the next observer.
        # A board there is still evidence, but cannot settle the current export.
        points = points.difference(game.status()["provisional"])
    facts = [fact(game, team_ids, r, i, points) for i, r in enumerate(source)]
    rows, metrics, cells = measurements(game, team_ids, stats)
    issues = [{"code": k, "count": len(v)} for k, v in game.checks().items() if v]
    if not game.done:
        issues.append({"code": "incomplete_pass", "count": 1})
    if c["media"]["sound"] and not any(v["audio_seconds"] for v in game.views.values()):
        issues.append({"code": "audio_not_sampled", "count": 1})
    if any(r.kind == "clock" and not r.fields["state"] for r in source):
        issues.append({"code": "unresolved_clock", "count": 1})
    finals = [r for r in source if r.kind == "scoreboard" and r.fields.get("final") is True]
    final = next((r for r in reversed(finals) if r.id in points), None)
    if final is None and finals:
        final = finals[-1]
    if final and final.id not in points:
        issues.append({"code": "final_points_unknown", "count": 1})
        final = None
    film = None
    if c["youtube"]:
        film = {
            "youtubeId": c["youtube"],
            "youtubeOffsetSec": c["offset"],
            "widthPx": c["media"]["width"],
            "heightPx": c["media"]["height"],
            "stills": [],
        }
    run = {
        "id": c["run_id"],
        "source": "native-export",
        "sourceGameId": c["game_id"],
        "parentRunId": None,
        "finishedAt": game.changed if game.done else None,
        "producerVersion": VERSION if "sport" in c else LEGACY_VERSION,
        "completeness": "complete"
        if game.done and not issues and fully_tracked(game, source, coverage)
        else "partial",
    }
    info = {
        "title": c["title"],
        "eventTitle": None,
        "date": c["date"],
        "ruleset": ruleset,
        "rules": rules,
        "filmSpans": [span(a, b) for a, b in game.assigned],
        "initialScore": score(c["initial"]),
        "recordedScore": score(final.fields["score"]) if final else None,
        "recordedScoreFactIds": [final.id] if final else [],
    }
    result = {
        "format": "solstice.tagged-game",
        "version": 1,
        "run": run,
        "game": info,
        "film": film,
        "teams": teams,
        "people": people,
        "facts": facts,
        "rows": rows,
        "metrics": metrics,
        "cells": cells,
        "coverage": coverage,
        "correspondence": [],
        "issues": issues,
    }
    check(result)
    return result


def fully_tracked(game, rows, coverage):
    core = game.sport.coverage_topics
    return all(item["status"] == "tracked" for item in coverage) and all(
        tracked(game, rows, side, topic) for side in ("A", "B") for topic in core
    )


def check(doc):
    """Check links and coordinates locally. The receiving application owns full decoding."""
    index = {}
    for k in ("facts", "people", "teams", "rows", "metrics", "cells", "coverage"):
        index[k] = {item["id"]: item for item in doc[k]}
        require(len(index[k]) == len(doc[k]), f"Duplicate {k} ID.")
        require(
            all(re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,159}", key) for key in index[k]),
            f"Invalid {k} ID.",
        )
    for metric in doc["metrics"]:
        require(
            all(
                re.fullmatch("[a-zA-Z][a-zA-Z0-9_.:-]{0,127}", value)
                for value in [metric["id"], *metric["sourcePath"]]
            ),
            "Invalid metric path.",
        )
    for f in doc["facts"]:
        require(f["teamId"] in index["teams"] or f["teamId"] is None, "Unknown team.")
        require(
            all(p["personId"] is None or p["personId"] in index["people"] for p in f["people"]),
            "Unknown player.",
        )
        require(all(k in index["facts"] for k in f["relatedFactIds"]), "Missing fact.")
    used = set()
    for cell in doc["cells"]:
        pair = cell["rowId"], cell["metricId"]
        require(
            pair not in used and pair[0] in index["rows"] and pair[1] in index["metrics"],
            "Invalid or duplicate stat.",
        )
        used.add(pair)
        require(
            any(c["evidence"]["factIds"] or c["evidence"]["spans"] for c in cell["contributions"]),
            f"Missing measurement evidence for {pair}.",
        )
        for c in cell["contributions"]:
            require(
                all(i in index["facts"] for i in c["evidence"]["factIds"]), "Missing contributor."
            )
    encode(doc)
