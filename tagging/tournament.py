"""Private, offline index of one event. A shirt link is a working assumption."""

from collections import Counter, defaultdict
from itertools import pairwise

from .portable import open_record
from .rows import SIDES, require


def play(game, row):
    return row.kind not in game.sport.lineup and row.kind not in ("read", "story", "period_end")


def appearance(game, person, rows, team):
    shifts = [r for r in rows if r.kind == "shift"]
    roles = {r.fields["position"] for r in shifts if r.fields.get("position")}
    plays = [r for r in rows if play(game, r)]
    counts = Counter(row.kind for row in plays)
    # A repeated observation is a reason to check the attribution, not a new stat.
    kind = min(counts, key=lambda k: (-counts[k], k), default=None)

    def latest(items):
        return max(items, key=lambda r: (r.at, r.id), default=person)

    offset = game.config["offset"] if game.config.get("youtube") else None
    clips = []
    for row in (person, latest(shifts), latest(plays)):
        if any(c["watch"][0] <= row.at < c["watch"][1] for c in clips):
            continue
        left, right = game.segment(row.at)
        watch = [max(left, row.at - 8), min(right, row.at + 10)]
        clip = {"id": row.id, "watch": watch}
        if offset is not None:
            clip["youtubeWatch"] = [max(0, t + offset) for t in watch]
        clips.append(clip)
    return {
        "team": team,
        "number": person.fields.get("number"),
        "confidence": person.fields.get("confidence"),
        "roles": sorted(roles),
        "peak": [kind, counts[kind]],
        "clips": clips,
    }


def people(paths, limit=6):
    """References are [game ID, person ID]. Never attach anonymous records by appearance."""
    games, teams, players = {}, {}, {}
    shirts = defaultdict(list)
    nearby = {}
    separate, cases = [], []
    sources, runs, sports = set(), set(), set()
    for path in paths:
        with open_record(path.expanduser()) as (game, _):
            c = game.config
            gid = c["game_id"]
            require(gid not in games and c["run_id"] not in runs, "Duplicate game or run ID.")
            runs.add(c["run_id"])
            sports.add(game.sport.id)
            require(len(sports) == 1, "Choose one sport per event.")
            video = c.get("youtube")
            for source, start in (("film", 0), ("youtube", c.get("offset", 0))):
                key = video if source == "youtube" else c.get("sha256")
                if key:
                    span = (source, key, start + game.start, start + game.end)
                    require(span not in sources, "Same recording section supplied twice.")
                    sources.add(span)
            sides = {}
            for side, t in zip(SIDES, c["teams"]):
                team = sides[side] = t["id"]
                require(team not in ("team-a", "team-b"), "Use stable tournament team IDs.")
                require(teams.setdefault(team, t["name"]) == t["name"], "Team ID changed names.")
            roster = {}
            games[gid] = {
                "revision": game.revision,
                "complete": game.done,
                "teams": list(sides.values()),
                "youtube": video,
                "players": roster,
            }
            actors = defaultdict(list)
            local = defaultdict(list)
            for row in game.rows.values():
                if row.actor:
                    actors[row.actor].append(row)
            for row in game.rows.values():
                if row.kind != "person":
                    continue
                team = sides[row.side]
                ref = (gid, row.id)
                info = appearance(game, row, actors[row.id], team)
                players[ref] = roster[row.id] = info
                if info["number"] is None:
                    separate.append(ref)
                    cases.append(("unknown", [ref]))
                else:
                    local[team, info["number"]].append(ref)
            for key, refs in local.items():
                if len(refs) == 1:
                    shirts[key].extend(refs)
                else:
                    cases.append(("conflict", sorted(refs)))
                    separate.extend(refs)
                    events = sorted(
                        (r.at, r.actor, r.id)
                        for _, pid in refs
                        for r in actors[pid]
                        if play(game, r)
                    )
                    pairs = [
                        (b[0] - a[0], a, b)
                        for a, b in pairwise(events)
                        if a[1] != b[1] and game.segment(a[0]) == game.segment(b[0])
                    ]
                    if pairs and min(pairs)[0] <= 10:
                        nearby[min(refs)] = min(pairs)[1:]

    schedule = Counter(t for g in games.values() for t in g["teams"])
    for (team, _), refs in shirts.items():
        if len(refs) == 1 and schedule[team] > 1:
            cases.append(("seen_once", refs))

    def priority(item):
        reason, refs = item
        return reason != "conflict", -max(players[r]["peak"][1] for r in refs), refs

    review = []
    for reason, refs in sorted(cases, key=priority)[:limit]:
        gid, pid = refs[0]
        who = players[gid, pid]
        team, number = who["team"], who["number"]
        worn = {p["number"] for p in games[gid]["players"].values() if p["team"] == team}
        # One lead per absent shirt. A player can change role between games.
        roles = set(who["roles"])

        def fit(ref, roles=roles):
            other = players[ref]
            return -len(roles.intersection(other["roles"])), -other["peak"][1], ref

        candidates = [
            min(group, key=fit)
            for (club, shirt), group in shirts.items()
            if club == team and (shirt not in worn or reason == "conflict" and shirt == number)
        ]
        case = {"reason": reason, "players": refs, "compare": sorted(candidates, key=fit)}
        if refs[0] in nearby:
            case["nearby"] = nearby[refs[0]]
        review.append(case)

    groups = [
        {"team": t, "number": n, "players": sorted(refs)} for (t, n), refs in sorted(shirts.items())
    ]
    return {
        "review": review,
        "remaining": len(cases) - len(review),
        "groups": groups,
        "separate": sorted(separate),
        "teams": teams,
        "games": games,
    }


def shortlist(index):
    """Small first read. Use the private index for all comparisons and source clocks."""

    def brief(ref):
        gid, pid = ref
        item = index["games"][gid]["players"][pid]
        return {
            "ref": ref,
            "team": item["team"],
            "shirt": item["number"],
            "roles": item["roles"],
            "peak": item["peak"],
            "watch": [c["watch"] for c in item["clips"]],
        }

    cases = [
        {
            **case,
            "players": [brief(ref) for ref in case["players"]],
            "compare": [brief(ref) for ref in case["compare"][:2]],
        }
        for case in index["review"]
    ]
    return {
        "games": len(index["games"]),
        "unfinished": [g for g, data in index["games"].items() if not data["complete"]],
        "shirts": len(index["groups"]),
        "separate": len(index["separate"]),
        "review": cases,
        "remaining": index["remaining"],
    }
