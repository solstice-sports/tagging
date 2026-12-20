"""Optional splits from the same releases, including unresolved outcomes."""

from tagging.definitions import matches
from tagging.events import EventSport
from tagging.stats import outcome


class Hockey(EventSport):
    extra_highlights = (
        ("onTargetShare", "Game attempts on target"),
        ("screenedShare", "Game attempts with a screen"),
    )

    def measure(self, book):
        game = matches({"stage": "game"})
        book.share("onTargetShare", "release", outcome("goal", "saved"), where=game)
        book.share("screenedShare", "release", lambda r: r.fields.get("screened"), where=game)
