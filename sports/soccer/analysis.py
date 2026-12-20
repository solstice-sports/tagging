"""Soccer. Match attempts, non-shot awards and tiebreaks have different denominators."""

from tagging.events import EventSport
from tagging.rows import require
from tagging.stats import outcome


def keeper_save(row):
    f = row.fields
    if f.get("keeper") and f.get("saver"):
        return f["keeper"] == f["saver"]
    if f.get("save_role"):
        return f["save_role"] == "keeper"
    return None


class Soccer(EventSport):
    extra_highlights = (
        ("goals", "Match goals"),
        ("shotsOnTarget", "Shots on target"),
        ("onTargetRate", "Share of shots on target"),
        ("saves", "Saves including goal-line stops"),
        ("keeperSaves", "Saves by the goalkeeper"),
        ("outfieldSaves", "Saves by an outfield player"),
        ("exits", "Departures recorded"),
        ("assists", "Primary assists identified"),
        ("shootoutGoals", "Shootout kicks scored"),
        ("press.forced_loss", "First waves that forced a loss"),
    )

    def validate(self, r):
        super().validate(r)
        f = r.fields
        if r.kind == "shot":
            if f.get("saver") or f.get("save_role"):
                require(f["outcome"] == "saved", f"{r.id} only credit a saver on a save.")
            if f.get("saver") and f.get("keeper") and f.get("save_role"):
                require(
                    keeper_save(r) == (f["save_role"] == "keeper"),
                    f"{r.id} inconsistent save role.",
                )
            if f.get("assist") or f.get("second_assist"):
                require(f["outcome"] == "goal", f"{r.id} only credit assists on goals.")
            require(
                f.get("pressure") is None or type(f["pressure"]) is bool,
                f"{r.id} pressure must be true, false or null.",
            )
            credits = [p for p in (r.actor, f.get("assist"), f.get("second_assist")) if p]
            require(len(set(credits)) == len(credits), f"{r.id} use separate scorer and assists.")
        if r.kind == "sub" and r.actor:
            require(r.actor != f.get("outgoing"), f"{r.id} incoming and outgoing must differ.")
        if r.kind == "award":
            require(not r.actor, f"{r.id} use conceder for the opponent, no shooter.")
        if r.kind in ("shot", "award"):
            require(
                (f.get("period") or "").upper() not in ("SO", "SHOOTOUT"),
                f"{r.id} use shootout for tiebreaks.",
            )

    def measure(self, book):
        goal = outcome("goal")
        on_target = outcome("goal", "saved")
        book.count("goals", ("shot", "award"), where=lambda r: r.kind == "award" or goal(r))
        book.count("shotsOnTarget", "shot", where=on_target)
        book.share("onTargetRate", "shot", on_target)
        book.count("saves", "shot", where=outcome("saved"), credit="saver", opponent=True)
        for name, is_keeper in (("keeperSaves", True), ("outfieldSaves", False)):

            def included(r, wanted=is_keeper):
                saved = outcome("saved")(r)
                if saved is not True:
                    return saved
                value = keeper_save(r)
                return None if value is None else value == wanted

            book.count(name, "shot", where=included, credit="saver", opponent=True)
        for role, label in (("assist", "assists"), ("second_assist", "secondAssists")):
            book.count(
                label, "shot", where=lambda r, key=role: bool(r.fields.get(key)), credit=role
            )
        book.count("shootoutGoals", "shootout", where=goal)
        book.count(
            "exits",
            ("sub", "exit"),
            where=lambda r: r.kind == "exit" or bool(r.fields.get("outgoing")),
            credit=lambda r: r.actor if r.kind == "exit" else r.fields.get("outgoing"),
        )
        book.count("unpairedEntries", "sub", where=lambda r: not r.fields.get("outgoing"))
        book.count("foulsDrawn", "foul", credit="fouled", opponent=True)
        book.share("pressuredShots", "shot", lambda r: r.fields.get("pressure"))
