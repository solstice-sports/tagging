"""A local sport file gives the observer a vocabulary and earns linked basic stats."""

import hashlib

from . import ROOT
from .definitions import accepts, add_counts, check_definition
from .rows import CODE, COMMON_REQUIRED, COMMON_SPANS, atom, numeric, require
from .stats import Book, outcome


class EventSport:
    extra_highlights = ()
    requires_clock = False
    lineup = ("shift",)
    exclusive = ("clock",)
    history = None

    def __init__(self, definition):
        roles = check_definition(definition)
        self.definition = definition
        self.id = definition["id"]
        self.prefix = f"sport.{self.id}."
        self.unit = definition["score_unit"]
        self.events = definition["events"]
        self.kinds = set(COMMON_REQUIRED) | self.events.keys()
        self.spans = COMMON_SPANS | {k for k, e in self.events.items() if e.get("span")}
        self.required = {
            **COMMON_REQUIRED,
            **{k: ["outcome"] for k, e in self.events.items() if "outcomes" in e},
        }
        self.roles = tuple(roles)
        self.multiple = {k: e.get("multiple", ()) for k, e in self.events.items()}
        self.same_side = {k for k, relation in roles.items() if relation == "same"}
        self.opponents = {k for k, relation in roles.items() if relation == "other"}
        self.coverage_topics = tuple(self.events)
        self.counts = definition.get("counts", {})
        self.highlights = [
            *((k, e["label"]) for k, e in self.events.items()),
            *((k, c["label"]) for k, c in self.counts.items()),
            *self.extra_highlights,
        ]

    def brief(self):
        core = (ROOT / "sports" / "RECORD.md").read_text(encoding="utf-8")
        notes = self.definition["brief"]
        guide = [
            f"# {self.id} · both sides",
            notes if isinstance(notes, str) else "\n\n".join(notes),
            f"## Events and judgments\nUse {self.unit} as the unit for the main score.",
        ]
        for kind, entry in self.events.items():
            parts = [kind, entry["label"]]
            if entry.get("span"):
                parts.append("interval")
            if entry.get("judgment"):
                parts.append("judgment, explain the cues")
            if "actor" in entry:
                parts.append("actor " + entry["actor"])
            for role, relation in entry.get("roles", {}).items():
                form = "list of IDs" if role in self.multiple[kind] else "ID"
                parts.append(f"{role} ({relation} side, {form})")
            if "outcomes" in entry:
                parts.append("outcome required, " + ", ".join(entry["outcomes"]) + " or null")
            for key, domain in entry.get("fields", {}).items():
                parts.append(
                    key
                    + " ("
                    + (domain if isinstance(domain, str) else ", ".join(domain))
                    + " or null)"
                )
            guide.append("* " + " · ".join(parts))
        return "\n\n".join(guide + [core])

    def valid_field(self, r, key, value):
        domain = self.events.get(r.kind, {}).get("fields", {}).get(key)
        if domain:
            return value is None or accepts(domain, value)
        if key == "position":
            return value is None or isinstance(value, str) and CODE.fullmatch(value)
        if key == "tentative":
            return type(value) is bool
        if key == "clock_sec":
            return value is None or numeric(value) and value >= 0
        if key == "clock_direction":
            return value in ("up", "down", None)
        return atom(value)

    def validate(self, r):
        spec = self.events.get(r.kind, {})
        f = r.fields
        if "outcomes" in spec:
            require(
                f["outcome"] is None or f["outcome"] in spec["outcomes"],
                f"{r.id} invalid outcome for {r.kind}. Choose {spec['outcomes']} or null.",
            )
        if "clock_sec" in f and f["clock_sec"] is not None:
            require(
                f.get("clock_direction") and f.get("period"),
                f"{r.id} needs the clock direction and period.",
            )
        if r.kind == "scoreboard":
            require(
                "unit" in f and (f["unit"] is None or isinstance(f["unit"], str)),
                f"{r.id} give the unit, e.g. {self.unit}, or null.",
            )
        for role in self.roles:
            if role in f:
                require(role in spec.get("roles", {}), f"{r.id} invalid role {role}.")
                if role in self.multiple.get(r.kind, ()):
                    require(
                        f[role] is None or isinstance(f[role], list),
                        f"{r.id} use a list for {role}.",
                    )
        if r.kind == "coverage":
            require(len(self.prefix + f["topic"]) <= 128, "Use a shorter coverage topic.")

    def validate_link(self, r, role, other):
        if role == "phase":
            require(
                other.end is not None
                and other.at <= r.at < other.end
                and (r.end is None or r.end <= other.end),
                f"{r.id} outside its phase.",
            )

    def for_save(self, r, rows):
        if r.kind in self.events and r.actor and r.side is None:
            return r._replace(side=rows[r.actor].side)
        return r

    def support_check(self, rows):
        return {}

    def query_row(self, row):
        return row

    def checks(self, game, rows, warnings):
        finals = self.direct_finals(rows)
        if len({tuple(r.fields["score"]) for r in finals}) > 1:
            warnings["conflicting_final_scores"].extend(r.id for r in finals)
        for r in rows:
            if r.kind in self.events and not r.side:
                warnings["team_unknown"].append(r.id)
            if r.kind in self.events and r.fields.get("tentative"):
                warnings["tentative_event"].append(r.id)
        if game.done:
            for side in ("A", "B"):
                if not any(r.kind == "story" and r.side == side for r in rows):
                    warnings["missing_story"].append(side)
                if not any(r.kind == "coverage" and r.side in (None, side) for r in rows):
                    warnings["missing_coverage"].append(side)

    def describe(self, r):
        event = self.events.get(r.kind, {})
        group = "judgment" if r.kind in ("read", "story") or event.get("judgment") else "event"
        return (
            self.prefix + r.kind,
            group,
            event.get("actor") or ("actor" if r.actor else None),
            r.fields.get("outcome"),
            r.fields,
        )

    def metric(self, section, name, detail):
        # The receiver recognizes formulas by the *last* component of sourcePath.
        # Keep a whole scoped leaf even when the sport calls something "goals".
        leaf = self.prefix + name
        if len(leaf) > 110:
            leaf = leaf[:92] + "." + hashlib.sha256(leaf.encode()).hexdigest()[:16]
        metric = f"astra.{section}.{leaf}"
        return metric, [section, leaf], detail["value"], []

    def public_fields(self, row, attributes):
        # Extra codes are useful for local research. Export only declared
        # fields and the common vocabulary, never arbitrary local keys.
        keys = {
            "period",
            "clock_sec",
            "clock_direction",
            "position",
            "outcome",
            "topic",
            "extent",
            "tentative",
            "basis",
            "trigger",
            "low_m",
            "metres",
            "high_m",
        }
        if row.kind == "scoreboard":
            keys.update(("score_a", "score_b", "unit", "final"))
        keys.update(self.events.get(row.kind, {}).get("fields", {}))
        return {k: v for k, v in attributes.items() if k in keys}

    def direct_finals(self, rows):
        return [
            r
            for r in rows
            if r.kind == "scoreboard"
            and r.fields.get("unit") == self.unit
            and r.fields.get("final") is True
            and not r.fields.get("tentative")
            and r.fields.get("basis", "observed")
            in ("observed", "shown", "announced", "direct", "audio", "graphic")
        ]

    def competition(self, config, rows):
        # With no sport-specific scoring reducer in v1 the reader treats the
        # last absolute anchor as final, even in a partial film. Earlier boards
        # travel as timed observations carrying their scores in attributes.
        finals = self.direct_finals(rows)
        eligible = (
            {r.id for r in finals}
            if len({tuple(r.fields["score"]) for r in finals}) == 1
            else set()
        )
        return eligible, self.id, None

    def cue_time(self, row):
        return row.at

    def cues(self, row):
        return {}

    def team_details(self, result, game, stats, teams, show):
        labels = dict(self.highlights)
        shares = []
        for kind, entry in self.events.items():
            for value in entry.get("outcomes", ()):
                name = f"{kind}.{value}"
                if name in labels:
                    continue
                cells = [stats["team." + side].get(name) for side in "AB"]
                if any(cells):
                    label = entry["label"] + " · " + value.replace("_", " ")
                    shares.append(f"| {label} | {show(cells[0])} | {show(cells[1])} |")
        if shares:
            result.extend(
                [
                    "",
                    "## Outcomes",
                    "",
                    f"| Share among known outcomes | {teams[0]} | {teams[1]} |",
                    "|---|---:|---:|",
                    *shares,
                ]
            )
        players = []
        for r in sorted(game.rows.values(), key=lambda r: (r.side or "", r.id)):
            if r.kind != "person":
                continue
            numbers = stats["player." + r.id]
            line = [
                f"{label} {show(numbers[key])}"
                for key, label in labels.items()
                if key in numbers and numbers[key]["value"] not in (None, 0)
            ]
            if line:
                shirt = "#" + r.fields["number"] if r.fields["number"] else "Unknown"
                players.append(
                    f"| {teams['AB'.index(r.side)]} | {shirt} · {r.id} | {' · '.join(line)} |"
                )
        if players:
            result.extend(
                [
                    "",
                    "## Player credits",
                    "",
                    "Positive credits only. IDs separate players even when numbers repeat. Unidentified plays still count for the team.",
                    "",
                    "| Team | Shirt and ID | Observed |",
                    "|---|---|---|",
                    *players,
                ]
            )

    def examples(self, result, game, teams, cue):
        examples = {}
        for r in sorted(game.rows.values(), key=lambda r: (r.at, r.id)):
            if r.side and self.events.get(r.kind, {}).get("judgment"):
                examples.setdefault((r.kind, r.fields.get("outcome"), r.side), r)
        if examples:
            result.extend(
                ["## Tactical examples", "", "First example for each judgment and outcome.", ""]
            )
            for (kind, outcome, side), r in examples.items():
                label = self.events[kind]["label"]
                result.append(
                    f"* {teams['AB'.index(side)]} · {label} · {(outcome or 'unclear').replace('_', ' ')} · {cue(r)} — {r.note}"
                )
            result.append("")

    def measure(self, book):
        """Additional, sport-specific calculations can use ordinary Python."""

    def table(self, game):
        book = Book(game)
        for kind, entry in self.events.items():
            book.count(kind, kind)
            for value in entry.get("outcomes", []):
                book.share(f"{kind}.{value}", kind, outcome(value))
        add_counts(book, self.events, self.counts)
        book.duration("observedShiftMinutes", "shift")
        self.measure(book)
        return book.stats
