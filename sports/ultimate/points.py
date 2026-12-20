"""Sequence rules use the original observation IDs. No synthetic plays enter the journal."""

from collections import defaultdict

from tagging.stats import opposite


def incidents(rows):
    """One loss, score and block even when the same interception is seen from both sides."""
    partners = defaultdict(list)
    by_id = {r.id: r for r in rows}
    for row in rows:
        if row.kind not in ("throw", "block"):
            continue
        for relation, key in row.links():
            if relation not in ("action", "same_incident") or by_id[key].kind not in (
                "throw",
                "block",
            ):
                continue
            if by_id[key].kind == row.kind:
                continue
            if key not in partners[row.id]:
                partners[row.id].append(key)
                partners[key].append(row.id)
    throws = []
    blocks = []
    conflicts = []
    for row in rows:
        if row.kind not in ("throw", "block"):
            continue
        links = [by_id[k] for k in partners[row.id]]
        scoring = any(r.fields["outcome"] == "callahan" for r in [row, *links])
        if not scoring:
            (throws if row.kind == "throw" else blocks).append(row)
            continue
        if row.kind == "block" and links:
            continue
        if row.kind == "block":
            # Defense alone is sufficient for a team turnover. Do not invent the thrower.
            throws.append(
                row._replace(
                    side=opposite(row.side),
                    actor=None,
                    fields=dict(row.fields, interceptor=row.actor),
                )
            )
            blocks.append(row)
            continue
        players = {p for p in [row.fields.get("interceptor"), *(b.actor for b in links)] if p}
        if len(players) > 1:
            conflicts.append(row.id)
        defender = next(iter(players)) if len(players) == 1 else None
        side = row.side or next((opposite(b.side) for b in links if b.side), None)
        fields = dict(row.fields, outcome="callahan", interceptor=defender)
        throws.append(row._replace(side=side, fields=fields))
        blocks.append(row._replace(side=opposite(side), actor=defender, fields=fields))
    return throws, blocks, partners, conflicts


def obscured(r):
    return (r.kind == "read" and r.fields["topic"] == "gap") or (
        r.kind == "coverage"
        and r.fields["topic"] == "picture"
        and r.fields["extent"] == "unreadable"
    )


def sequence(game, rows, plays):
    """Resolve only points with known boundaries. Never carry a throw across a loss or a gap."""
    points = {}
    links = defaultdict(list)
    creators = {}
    conflicts = []
    interrupted = set()
    by_id = {r.id: r for r in plays}

    # An opening pull can mark both starts. Open the period first so it
    # doesn't close that point. A throw on the horn belongs before the end.
    boundary = {"period_start": -2, "point_start": -1, "period_end": 1}

    def order(row):
        return row.at, boundary.get(row.kind, 0), row.id

    def finish(horn=None):
        if start is None:
            return
        key = start.id
        if horn:
            links[key].append(horn.id)
        if len(goals) > 1:
            conflicts.append(key)
        if len(goals) > 1:
            points[key] = None
        elif goals and start.side and goals[0]:
            points[key] = "hold" if start.side == goals[0] else "break"
            if gap:
                interrupted.add(key)
        elif not goals and horn and not gap:
            points[key] = "expired"
        else:
            points[key] = None

    for lo, hi in game.assigned:
        start = previous = None
        goals = []
        gap = False
        for raw in sorted(rows, key=order):
            if not (lo <= raw.at < hi or raw.kind == "period_end" and raw.at == hi):
                continue
            r = by_id.get(raw.id, raw)
            if r.kind in ("period_start", "point_start", "period_end"):
                finish(r if r.kind == "period_end" else None)
                start = r if r.kind == "point_start" else None
                previous = None
                goals = []
                gap = False
                continue
            if obscured(r) or r.id in by_id and r.fields["outcome"] is None:
                gap = True
                if start:
                    links[start.id].append(r.id)
                previous = None
                continue
            if r.kind in ("loss", "block", "pull"):
                previous = None
            if r.id not in by_id:
                continue
            if (
                start
                and start.fields.get("period")
                and r.fields.get("period") not in (None, start.fields["period"])
            ):
                finish()
                start = previous = None
            outcome = r.fields["outcome"]
            if outcome in ("callahan", "goal"):
                goals.append(opposite(r.side) if outcome == "callahan" else r.side)
                if start:
                    links[start.id].append(r.id)
            if (
                outcome == "goal"
                and previous
                and previous.at < r.at
                and previous.side == r.side
                and r.actor
                and previous.fields.get("receiver") == r.actor
                and previous.fields.get("period") == r.fields.get("period")
            ):
                creators[r.id] = previous
            previous = r if outcome == "complete" else None
        finish()
    return points, links, creators, conflicts, interrupted
