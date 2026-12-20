"""Keep opportunities, unknowns and contributing facts with every measurement."""

from .rows import SIDES, numeric, require
from .timeline import holes, live_seconds, merged
from .timeline import tracked as fully_tracked


def ids(rows):
    return list(dict.fromkeys(r.id for r in rows))


def both(a, b):
    """Three-valued AND. A known exclusion settles eligibility."""
    if a is False or b is False:
        return False
    if a is None or b is None:
        return None
    return True


def count(values, topic, tracked, *, uncertain=()):
    detail = {
        "value": len(values) if values or not uncertain else None,
        "unit": "count",
        "topic": topic,
        "counted": ids(values),
        "exhaustive": tracked and not uncertain,
    }
    if uncertain:
        detail["unknown"] = ids(uncertain)
    return detail


def ratio(candidates, predicate, topic, tracked, *, eligible=None):
    """Exclude unclear calls from the fraction. Keep them as clickable evidence."""
    observed, unresolved = [], []
    for r in candidates:
        decision = eligible(r) if eligible else True
        if decision is None:
            unresolved.append(r)
        elif decision:
            observed.append((r, predicate(r)))
    if not observed and not unresolved:
        return
    hit = [r for r, v in observed if v is True]
    total = [r for r, v in observed if v is not None]
    unknown = [r for r, v in observed if v is None] + unresolved
    detail = {
        "value": round(len(hit) / len(total), 6) if total else None,
        "unit": "ratio",
        "numerator": ids(hit),
        "denominator": ids(total),
        "unknown": ids(unknown),
        "topic": topic,
        "exhaustive": tracked and not unknown,
    }
    if unresolved:
        detail["eligibilityUnknown"] = ids(unresolved)
    return detail


def minutes(intervals, clocks, topic, is_tracked):
    """Only the observed running clock counts. Bound the missing parts by their film time."""
    used = [r for r in clocks if any(i.overlaps(r.at, r.end) for i in intervals)]
    seconds = live_seconds(intervals, used)
    missing = merged(
        gap
        for i in intervals
        for gap in holes(i.at, i.end, [(r.at, r.end) for r in used if r.fields["state"]])
    )
    value = None if missing else round(seconds / 60, 6)
    detail = {
        "value": value,
        "seconds": seconds,
        "unit": "minutes",
        "topic": topic,
        "counted": ids(intervals),
        "context": ids(used),
        "exhaustive": is_tracked and not missing,
    }
    if missing:
        upper = seconds + sum(b - a for a, b in missing)
        detail["bounds"] = [round(seconds / 60, 6), None, round(upper / 60, 6)]
    return detail


def per_minute(events, intervals, clocks, topic, is_tracked, unknown=()):
    exposure = minutes(intervals, clocks, topic, is_tracked)
    if exposure["value"] is None or not exposure["seconds"]:
        return None
    detail = {
        "value": round(len(events) * 60 / exposure["seconds"], 6),
        "unit": "rate",
        "topic": topic,
        "numerator": ids(events),
        "denominator": ids(intervals),
        "seconds": exposure["seconds"],
        "context": ids(clocks),
        "exhaustive": is_tracked and not unknown,
    }
    if unknown:
        detail["unknown"] = ids(unknown)
    return detail


def table(game):
    return game.sport.table(game)


class Book:
    """Compute directly from the current rows. No derived credits live in the journal."""

    def __init__(self, game):
        self.game = game
        self.rows = sorted(game.rows.values(), key=lambda r: (r.at, r.id))
        self.people = {r.id: r.side for r in self.rows if r.kind == "person"}
        self.stats = {f"team.{s}": {} for s in SIDES}
        self.stats.update({f"player.{p}": {} for p in self.people})
        self.coverage = {}

    def tracked(self, side, kind):
        key = (side, kind)
        if key not in self.coverage:
            self.coverage[key] = fully_tracked(self.game, self.rows, side, kind)
        return self.coverage[key]

    def count(self, name, kinds, **options):
        self.measure(name, kinds, **options)

    def share(self, name, kinds, success, **options):
        self.measure(name, kinds, success=success, **options)

    def total(self, name, kinds, amount, unit, **options):
        """Sum supported numeric values. Missing quantities are never treated as zero."""
        self.measure(name, kinds, amount=amount, unit=unit, **options)

    def duration(self, name, kinds, **options):
        """Union of intervals intersected with observed running game time, in minutes."""
        self.measure(name, kinds, duration=True, **options)

    def measure(
        self,
        name,
        kinds,
        *,
        success=None,
        amount=None,
        unit=None,
        duration=False,
        using=None,
        context=None,
        **options,
    ):
        kinds = (kinds,) if isinstance(kinds, str) else kinds
        rows = [r for r in self.rows if r.kind in kinds] if using is None else list(using)
        require(
            len({r.id for r in rows}) == len(rows) and all(r.id in self.game.rows for r in rows),
            f"{name} needs one saved row per opportunity.",
        )
        for subject, tracked, certain, unclear, excluded, sources in self.groups(
            kinds, rows, **options
        ):
            if success:
                doubtful = {r.id for r in unclear}
                detail = ratio(
                    certain + unclear,
                    success,
                    kinds[0],
                    tracked,
                    eligible=lambda r, missing=doubtful: None if r.id in missing else True,
                )
                if detail is None:
                    continue
            elif duration:
                if not certain:
                    continue
                require(all(r.end is not None for r in certain), f"{name} needs intervals.")
                detail = minutes(
                    certain,
                    [r for r in self.rows if r.kind == "clock"],
                    kinds[0],
                    tracked and not unclear,
                )
                if unclear:
                    detail["unknown"] = ids(unclear)
            else:
                if not (certain or unclear or excluded or tracked):
                    continue
                quantities = []
                if amount:
                    measured = []
                    for r in certain:
                        value = amount(r)
                        if value is None:
                            unclear.append(r)
                        else:
                            require(numeric(value), f"{name} expects numbers or null.")
                            quantities.append(value)
                            measured.append(r)
                    certain = measured
                detail = count(certain, kinds[0], tracked, uncertain=unclear)
                if amount:
                    detail.update(
                        unit=unit,
                        value=round(sum(quantities), 6) if certain or not unclear else None,
                    )
                if not certain and excluded:
                    detail["context"] = ids(excluded)
                if not certain and tracked:
                    detail["coverage"] = [
                        r.id
                        for r in self.rows
                        if r.kind == "coverage"
                        and r.fields["topic"] in kinds
                        and (r.side is None or r.side in sources)
                    ]
            if options.get("opponent") is True:
                # A save can replace a block on the opposing team's record. Keep
                # the rest of that opportunity set as context, never as hits.
                linked = {r.id for r in certain + unclear}
                other = [r.id for r in rows if r.side in sources and r.id not in linked]
                if other:
                    detail["context"] = list(dict.fromkeys([*detail.get("context", ()), *other]))
            if context:
                extra = [key for r in certain + unclear for key in context.get(r.id, ())]
                if extra:
                    detail["context"] = list(dict.fromkeys([*detail.get("context", ()), *extra]))
            provisional = ids(r for r in certain if r.fields.get("tentative"))
            if provisional:
                detail.update(tentative=provisional, exhaustive=False)
            require(name not in self.stats[subject], f"Duplicate measurement {name}.")
            self.stats[subject][name] = detail

    def groups(self, kinds, rows, *, where=None, credit="actor", opponent=False):
        """A row is an opportunity once. Both its team and its players may earn credit."""
        outcomes = {r.id: where(r) if where else True for r in rows}
        people = {}
        owners = {}
        for r in rows:
            person = (
                credit(r)
                if callable(credit)
                else (r.actor if credit == "actor" else r.fields.get(credit))
            )
            people[r.id] = person if isinstance(person, list) else [person]
            away = opponent(r) if callable(opponent) else opponent
            owners[r.id] = None if away is None else opposite(r.side) if away else r.side

        for side in SIDES:
            # A single measurement can combine a team's own scores and
            # opportunities credited to it on the other team's action.
            sources = SIDES if callable(opponent) else (opposite(side) if opponent else side,)
            tracked = all(self.tracked(s, k) for s in sources for k in kinds)
            candidates = [r for r in rows if owners[r.id] in (None, side)]
            players = {p for r in candidates for p in people[r.id] if p} if credit else set()
            for player in [None, *sorted(players)]:
                if player is not None and self.people[player] != side:
                    continue
                subject = "team." + side if player is None else "player." + player
                certain, unclear, excluded = [], [], []
                for r in candidates:
                    if player and player not in people[r.id] and None not in people[r.id]:
                        continue
                    assigned = owners[r.id] is not None and (not player or player in people[r.id])
                    decision = outcomes[r.id]
                    if decision is False:
                        if assigned:
                            excluded.append(r)
                    elif decision is None or not assigned:
                        unclear.append(r)
                    else:
                        certain.append(r)
                yield subject, tracked, certain, unclear, excluded, sources


def opposite(side):
    return {"A": "B", "B": "A", None: None}[side]


def outcome(*values):
    def matches(row):
        result = row.fields.get("outcome")
        return result in values if result is not None else None

    return matches
