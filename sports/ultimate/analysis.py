"""Ultimate. Keep a defensive credit separate from a change of possession."""

from tagging.events import EventSport
from tagging.rows import numeric, require
from tagging.stats import outcome

from .points import incidents, sequence


def huck(r):
    dy = r.fields.get("dy")
    return None if dy is None else dy >= 40


def losing_player(r):
    return r.fields.get("target") if r.fields.get("outcome") == "drop" else r.actor


def scorer(r):
    return r.fields.get("interceptor" if r.fields["outcome"] == "callahan" else "receiver")


class Ultimate(EventSport):
    extra_highlights = (
        ("goals", "Goals including defensive scores"),
        ("assists", "Assisted scores"),
        ("preAssists", "Identified completions immediately before assists"),
        ("blocks", "Blocks including scoring interceptions"),
        ("holdRate", "Receiving team scored among resolved scoring points"),
        ("breakRate", "Pulling team scored among resolved scoring points"),
        ("unresolvedPoints", "Points without a settled result"),
        ("expiredPoints", "Points that expired without a goal"),
        ("completions", "Completed throws including goals"),
        ("completionRate", "Completion rate"),
        ("failedThrows", "Failed throws including drops"),
        ("turnovers", "All possession losses"),
        ("estimatedCompletedYards", "Net downfield yards on completed throws (estimate)"),
        ("hucks", "Deep throws of at least 40 downfield yards"),
        ("huckCompletion", "Deep throws completed"),
        ("reset_window.continuation", "Resets that opened a continuation"),
    )

    def validate(self, r):
        super().validate(r)
        if r.kind != "throw":
            return
        f = r.fields
        if f.get("dy") is not None:
            require(
                numeric(f["dy"]) and -120 <= f["dy"] <= 120,
                f"{r.id} give signed downfield yards from -120 to 120 or null.",
            )
        if f.get("resolution_yd") is not None:
            require(
                f.get("dy") is not None and 0 < f["resolution_yd"] <= 120,
                f"{r.id} provide a positive yard resolution with dy.",
            )
        if f.get("receiver"):
            require(
                f["outcome"] in ("goal", "complete") and f["receiver"] != r.actor,
                f"{r.id} receiver must catch the throw from another player. Use target on a miss.",
            )
        if f.get("interceptor"):
            require(f["outcome"] == "callahan", f"{r.id} interceptor is for a defensive score.")

    def validate_link(self, r, role, other):
        super().validate_link(r, role, other)
        if (
            r.kind == "block"
            and role == "action"
            or r.kind == "throw"
            and role == "action"
            and other.kind == "block"
            or role == "same_incident"
            and r.kind in ("throw", "block")
        ):
            throw, block = (r, other) if r.kind == "throw" else (other, r)
            require(
                throw.kind == "throw"
                and block.kind == "block"
                and throw.fields["outcome"] in ("away", "callahan", None)
                and (not r.side or not other.side or r.side != other.side),
                f"{r.id} link a block to the opposing loss only.",
            )

    def checks(self, game, rows, warnings):
        super().checks(game, rows, warnings)
        throws, _, links, conflicts = incidents(rows)
        _, _, _, incomplete, interrupted = sequence(game, rows, throws)
        warnings["conflicting_interceptor"].extend(conflicts)
        warnings["multiple_scores_in_point"].extend(incomplete)
        warnings["point_continuity_uncertain"].extend(sorted(interrupted))
        for row in rows:
            if row.kind == "block" and len(links.get(row.id, ())) > 1:
                warnings["ambiguous_throw_link"].append(row.id)
            if (
                game.config.get("rules", "").lower() == "ufa"
                and (row.fields.get("period") or "").startswith("OT")
                and (row.fields.get("clock_sec") or 0) > 300
            ):
                warnings["clock_outside_period"].append(row.id)

    def measure(self, book):
        goal = outcome("goal")
        caught = outcome("complete", "goal")
        failed = outcome("away", "drop", "callahan")
        throws, blocks, partners, _ = incidents(book.rows)
        # A block-only defensive score establishes the loss and the award.
        # Keep the throw attempt denominator restricted to actual throw observations.
        attempts = [r for r in throws if r.kind == "throw"]
        losses = throws + [r for r in book.rows if r.kind == "loss"]
        book.count(
            "goals",
            ("throw", "block"),
            where=outcome("goal", "callahan"),
            credit=scorer,
            opponent=outcome("callahan"),
            using=throws,
            context=partners,
        )
        book.count("blocks", ("block", "throw"), using=blocks, context=partners)
        book.count("assists", "throw", where=goal, using=attempts)
        book.count("completions", "throw", where=caught, using=attempts)
        book.count("receptions", "throw", where=caught, credit="receiver", using=attempts)
        book.share("completionRate", "throw", caught, using=attempts)
        book.count("failedThrows", "throw", where=failed, credit=losing_player, using=attempts)
        book.count(
            "turnovers",
            ("throw", "loss", "block"),
            where=lambda r: r.kind == "loss" or failed(r),
            credit=losing_player,
            using=losses,
            context=partners,
        )
        book.count("drops", "throw", where=outcome("drop"), credit="target")
        book.count("hucks", "throw", where=huck)
        book.share("huckCompletion", "throw", caught, where=huck, using=attempts)
        book.total(
            "estimatedCompletedYards",
            "throw",
            lambda r: r.fields.get("dy"),
            "yards",
            where=caught,
            using=attempts,
        )
        points, links, creators, _, interrupted = sequence(book.game, book.rows, throws)
        if creators:
            book.count(
                "preAssists",
                ("throw", "loss", "block"),
                using=[r for r in throws if r.id in creators],
                credit=lambda r: creators[r.id].actor,
                context={k: [v.id] for k, v in creators.items()},
            )
        if points:
            scope = ("point_start", "throw", "block")
            starts = [
                r._replace(fields=dict(r.fields, tentative=True)) if r.id in interrupted else r
                for r in book.rows
                if r.kind == "point_start"
            ]
            proof = {"using": starts, "context": links, "credit": None}

            def scored(r):
                return None if points[r.id] is None else points[r.id] != "expired"

            book.share("holdRate", scope, lambda r: points[r.id] == "hold", where=scored, **proof)
            book.share(
                "breakRate",
                scope,
                lambda r: points[r.id] == "break",
                where=scored,
                opponent=True,
                **proof,
            )
            book.count("unresolvedPoints", scope, where=lambda r: points[r.id] is None, **proof)
            book.count("expiredPoints", scope, where=lambda r: points[r.id] == "expired", **proof)
