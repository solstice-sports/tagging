"""Film time and explicit coverage are common to all games."""

from .rows import numeric, require


def assignment(start, end, omitted):
    """Playable portions of a recording. Breaks are never filmed evidence."""
    previous = start
    for lo, hi in omitted:
        require(
            numeric(lo) and numeric(hi) and previous < lo < hi < end,
            "Omitted breaks must be separate, in order and inside the film range.",
        )
        previous = hi
    return holes(start, end, omitted)


def merged(spans):
    result = []
    for a, b in sorted((a, b) for a, b in spans):
        if b <= a:
            continue
        if result and a <= result[-1][1]:
            result[-1][1] = max(result[-1][1], b)
        else:
            result.append([a, b])
    return result


def holes(lo, hi, spans):
    gaps = []
    for a, b in merged(spans):
        if a > lo and lo < hi:
            gaps.append([lo, min(a, hi)])
        lo = max(lo, b)
    if lo < hi:
        gaps.append([lo, hi])
    return gaps


def live_seconds(intervals, clocks):
    live = merged((r.at, r.end) for r in clocks if r.fields["state"] == "running")
    total = 0.0
    for a, b in merged((r.at, r.end) for r in intervals):
        total += sum(max(0, min(b, end) - max(a, start)) for start, end in live)
    return round(total, 5)


def clock_search(assigned, rows):
    """Candidate film for live-play questions. Keep unknown time and both sides of restarts."""
    stopped = [
        (r.at, r.end)
        for r in rows
        if r.kind == "clock"
        and r.fields["state"] == "stopped"
        and not r.fields.get("tentative")
        and r.fields.get("confidence") != "low"
    ]
    return merged(
        (max(lo, a - 2), min(hi, b + 2)) for lo, hi in assigned for a, b in holes(lo, hi, stopped)
    )


def complete(rows, side, topic, start, end):
    # Surveying a gap establishes progress but cannot establish an absence.
    if any(
        (
            (
                r.kind == "coverage"
                and r.fields["topic"] == "picture"
                and r.fields["extent"] == "unreadable"
            )
            or (r.kind == "read" and r.fields["topic"] == "gap")
        )
        and r.overlaps(start, end)
        for r in rows
    ):
        return False
    declared = [
        r
        for r in rows
        if r.kind == "coverage" and r.side in (side, None) and r.fields["topic"] == topic
    ]
    return (
        bool(declared)
        and all(r.fields["extent"] == "tracked" for r in declared)
        and not holes(start, end, [(r.at, r.end) for r in declared])
    )


def tracked(game, rows, side, topic):
    return game.done and all(complete(rows, side, topic, a, b) for a, b in game.assigned)
