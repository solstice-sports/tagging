"""Replay a private, append-only journal. A single transaction commits each tool call."""

import contextlib
import json
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from .rows import encode, numeric, parse, require, validate_links
from .sport import restore
from .timeline import assignment, clock_search, holes, merged


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def conflicts(rows, sport):
    groups = defaultdict(list)
    for r in rows.values():
        if r.kind in sport.lineup:
            groups["lineup:" + r.actor].append(r)
        if r.kind in sport.exclusive:
            groups[r.kind].append(r)
    for key, items in groups.items():
        prev = None
        for r in sorted(items, key=lambda x: x.at):
            if prev and r.at < prev.end:
                yield f"{key} overlaps {prev.id} and {r.id}"
            if not prev or prev.end < r.end:
                prev = r


@contextlib.contextmanager
def exclusive(folder):
    """Lock only the game being changed. Process exit releases the OS lock."""
    import fcntl

    with (folder / ".writer").open("a") as fp:
        try:
            fcntl.flock(fp, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("A writer already has this game open. Use status.") from None
        yield


class Game:
    def __init__(self, folder, config=None):
        self.folder = Path(folder).expanduser().resolve()
        path = self.folder / "game.sqlite3"
        if config is None:
            require(path.is_file(), "No saved game in this folder. Use prepare first.")
        else:
            require(not path.exists(), "There is already a game here. Use resume.")
            restore(config)
        self.db = sqlite3.connect(path)
        self.rows, self.views, self.attempts = {}, {}, []
        self.origins = {}
        self.wide = defaultdict(list)
        self.surveyed = []
        self.current_attempt = None
        self.revision, self.summary = 0, ""
        try:
            if config is not None:
                with self.db:
                    self.db.execute("CREATE TABLE journal (at TEXT, event TEXT, data TEXT)")
                    self.add("prepare", config)
            for ts, event, data in self.db.execute("SELECT * FROM journal ORDER BY rowid"):
                self.apply(event, json.loads(data), ts)
            require(hasattr(self, "config"), "Incomplete game database.")
            validate_links(self.rows, self.sport)
        except BaseException:
            self.db.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.db.close()

    def add(self, event, data):
        stamp = now()
        self.db.execute("INSERT INTO journal VALUES (?,?,?)", (stamp, event, encode(data)))
        return stamp

    def write(self, event, data):
        with self.db:
            stamp = self.add(event, data)
        self.apply(event, data, stamp)
        # Reopening the journal never gives a new analyst the old analyst's pictures.
        if event == "begin":
            self.current_attempt = len(self.attempts)
        elif event == "end":
            self.current_attempt = None

    def apply(self, event, data, ts):
        if event == "prepare":
            self.config = data
            self.sport = restore(data)
            self.frame_limit = data.get("frames")
            self.start, self.end = data["range"]
            self.omitted = data.get("omit", [])
            assignment(self.start, self.end, self.omitted)
            self.through = self.start
            self.changed = ts
        elif event == "recording":
            self.config["path"] = data
        elif event == "frame_limit":
            self.frame_limit = data
        elif event == "view":
            self.views[data["id"]] = data
            m = self.config["media"]
            if data["frame_times"] and (
                data["crop"] == [0, 0, m["width"], m["height"]] or data.get("field_view") is True
            ):
                self.wide[data["attempt"]].extend(
                    data.get("picture_spans", [[data["start"], data["end"]]])
                )
        elif event == "save":
            require(
                not ("facts" in data or "retire" in data),
                "This research journal uses a different format. Translate its saved observations first.",
            )
            for key in data["remove"]:
                del self.rows[key]
                del self.origins[key]
            attempt = data.get("attempt", len(self.attempts))
            for raw in data["edits"]:
                r = self.parse_row(raw, self.end)
                self.rows[r.id] = r
                self.origins[r.id] = {"revision": self.revision + 1, "attempt": attempt}
            self.through = data["through"]
            # Only real pictures in a committed prefix pass to the next observer.
            # An editable declaration about a gap never becomes picture evidence.
            self.surveyed = merged(
                [
                    *self.surveyed,
                    *((a, min(b, self.through)) for a, b in self.wide[attempt]),
                ]
            )
            self.summary = data["summary"]
            self.revision += 1
            self.changed = ts
        elif event == "begin":
            self.attempts.append(dict(data, start=ts, status="interrupted"))
        elif event == "usage":
            self.attempts[-1]["tokens"] = data
        elif event == "end":
            self.attempts[-1].update(data, end=ts)
        elif event != "lesson":
            raise ValueError(f"Unsupported journal entry {event}. Use the original kit.")

    @property
    def done(self):
        return self.through == self.end

    def updated_links(self, row):
        """Changes are a reason to check a dependent reading, not proof it is wrong."""
        version = self.origins[row.id]["revision"]
        return sorted(
            key
            for key in row.references(self.sport.roles)
            if self.origins[key]["revision"] > version
        )

    def origin(self, rid):
        """Private attribution for one version, excluded from the shared stats file."""
        return self.attribution(self.origins[rid])

    def attribution(self, source):
        attempt = source["attempt"]
        if not attempt:
            return source
        record = self.attempts[attempt - 1]
        return {
            **source,
            "model": record.get("model"),
            "question": record.get("focus") or self.config.get("questions"),
        }

    def changes(self, rid):
        """Recover prior observations on request, including withdrawals. Never count old rows."""
        result = []
        attempt = revision = 0
        for stamp, event, data in self.db.execute(
            "SELECT at, event, data FROM journal WHERE event IN ('begin', 'save') ORDER BY rowid"
        ):
            if event == "begin":
                attempt += 1
                continue
            revision += 1
            edit = json.loads(data)
            row = next((r for r in edit["edits"] if r[1] == rid), None)
            if row is not None or rid in edit["remove"]:
                source = {"revision": revision, "attempt": edit.get("attempt", attempt)}
                result.append({"savedAt": stamp, "source": self.attribution(source), "row": row})
        return result

    @property
    def assigned(self):
        return assignment(self.start, self.end, self.omitted)

    @property
    def resume_at(self):
        return next((hi for lo, hi in self.omitted if lo == self.through), self.through)

    def segment(self, at, *, closing=False):
        for a, b in self.assigned:
            if a <= at < b or (closing and at == b):
                return a, b
        raise ValueError("Time lies outside the assigned intervals.")

    def parse_row(self, raw, limit):
        r = parse(raw, self.views, self.start, limit, self.sport)
        if self.omitted:
            a, b = self.segment(r.at, closing=r.kind == "period_end")
            require(r.end is None or r.end <= b, "Split intervals at omitted breaks.")
            for key in ("start_bounds", "end_bounds"):
                if key in r.fields:
                    require(
                        a <= r.fields[key][0] and r.fields[key][2] <= b,
                        "Keep time bounds inside one assigned interval.",
                    )
        return r

    def chapter(self):
        if self.done:
            return self.end
        # Film timestamps are decimal seconds. Binary subtraction at 1024.1 - 424.1
        # loses a fraction of a second and used to reopen the very same chapter.
        current = self.resume_at
        a, b = self.segment(current)
        start = Decimal(str(a))
        size = self.config["chapter"]
        n = (Decimal(str(current)) - start) // size + 1
        return min(b, float(start + n * size))

    def gaps(self, until, rows=None):
        rows = self.rows if rows is None else rows
        wide = [*self.surveyed, *self.wide[self.current_attempt or 0]]
        # Explicitly record an unavailable picture (e.g. an audio-only tail).
        # This permits completion but survives as unreadable coverage in the export.
        wide.extend(
            (r.at, r.end)
            for r in rows.values()
            if r.kind == "coverage"
            and r.fields["topic"] == "picture"
            and r.fields["extent"] == "unreadable"
        )
        gaps = {"wide": holes(self.start, until, wide + self.omitted)}
        if self.sport.requires_clock:
            clock = [(r.at, r.end) for r in rows.values() if r.kind == "clock"]
            gaps["clock"] = holes(self.start, until, clock + self.omitted)
        return gaps

    def view(self, details):
        if self.omitted:
            _, stop = self.segment(details["start"])
            require(details["end"] <= stop, "Do not watch across an omitted break.")
        key = f"v{len(self.views) + 1}"
        self.write("view", dict(details, id=key, attempt=self.current_attempt or 0))
        return key

    def save(self, edits, *, remove=None, summary=None, through=None):
        remove = [] if remove is None else remove
        through = self.through if through is None else through
        summary = self.summary if summary is None else summary
        require(isinstance(summary, str), "Summary must be text.")
        require(
            numeric(through)
            and (through == self.through or self.resume_at < through <= self.chapter()),
            "Invalid checkpoint.",
        )
        require(
            isinstance(remove, list)
            and all(isinstance(x, str) and x in self.rows for x in remove)
            and len(set(remove)) == len(remove),
            "Remove existing IDs once each.",
        )
        require(isinstance(edits, list), "Supply an array of rows.")
        candidate = {k: v for k, v in self.rows.items() if k not in remove}
        changed = set(remove)
        for raw in edits:
            r = self.parse_row(raw, self.chapter())
            require(r.id not in changed, f"{r.id} repeated in one edit.")
            require(
                r.id not in self.rows or r.kind == self.rows[r.id].kind,
                "Keep row kinds stable. To reclassify, remove and add under a new ID.",
            )
            candidate[r.id] = r
            changed.add(r.id)
        validate_links(candidate, self.sport)
        # Every edit reads the same candidate. Check all dependents after
        # normalization, even if the user changed only the referenced play.
        normalized = [self.sport.for_save(candidate[raw[1]], candidate) for raw in edits]
        candidate.update((row.id, row) for row in normalized)
        validate_links(candidate, self.sport)
        gaps = self.gaps(through, candidate)
        require(
            not any(gaps.values()),
            "Checkpoint needs wide views"
            + (" and clock" if "clock" in gaps else "")
            + ". Gaps "
            + encode(gaps)[:600],
        )
        overlap = next(conflicts(candidate, self.sport), None)
        require(not overlap, overlap)
        self.write(
            "save",
            {
                "edits": [list(r) for r in normalized],
                "remove": remove,
                "through": through,
                "summary": summary,
                "attempt": self.current_attempt or 0,
            },
        )
        return {
            "revision": self.revision,
            "through": self.through,
            "rows": len(self.rows),
            **self.sport.support_check(candidate[raw[1]] for raw in edits),
        }

    def checks(self):
        seen, warnings = defaultdict(list), defaultdict(list)
        rows = sorted(self.rows.values(), key=lambda r: r.at)

        def witnessed(row, key):
            v = self.views[key]
            spans = list(v.get("picture_spans", [[v["start"], v["end"]]]))
            if v.get("audio_seconds"):
                spans.append([v["start"], v["start"] + v["audio_seconds"]])
            return any(
                row.overlaps(a, b) or row.kind == "period_end" and row.at == b for a, b in spans
            )

        for r in rows:
            if (
                r.kind == "coverage"
                and r.fields["topic"] == "picture"
                and r.fields["extent"] == "unreadable"
            ):
                warnings["picture_unavailable"].append(r.id)
            if r.kind == "person" and r.fields["number"] is not None:
                seen[r.side + r.fields["number"]].append(r.id)
            if not any(witnessed(r, key) for key in r.views):
                warnings["time_outside_view"].append(r.id)
        warnings["same_jersey"] = [v for v in seen.values() if len(v) > 1]
        self.sport.checks(self, rows, warnings)
        return {
            **{k: v for k, v in warnings.items() if v},
            **self.sport.support_check(rows),
        }

    def usage(self):
        totals = [a["tokens"] for a in self.attempts if "tokens" in a]
        credits = 0
        for t in totals:
            cached = t.get("cachedInputTokens", 0)
            fresh = max(t.get("inputTokens", 0) - cached, 0)
            credits += (fresh * 200 + cached * 10 + t.get("outputTokens", 0) * 1000) / 1e6
        return {
            "views": len(self.views),
            "frames": sum(len(v["frame_times"]) for v in self.views.values()),
            "study_credit_equivalents_20261212": round(credits, 4) if totals else None,
            "elapsed_seconds_reported": round(
                sum(a.get("elapsed_seconds", 0) for a in self.attempts), 2
            ),
            "sound_seconds": round(sum(v["audio_seconds"] for v in self.views.values()), 2),
            "attempts": len(self.attempts),
            "tokens_reported": sum(
                a.get("tokens", {}).get("totalTokens", 0) for a in self.attempts
            ),
            "attempts_without_tokens": sum("tokens" not in a for a in self.attempts),
        }

    def status(self):
        return {
            "sport": self.sport.id,
            "assigned": self.assigned,
            "clock_search": clock_search(self.assigned, self.rows.values()) if self.done else None,
            "surveyed": self.surveyed,
            "provisional": [
                r.id
                for r in self.rows.values()
                if (r.end or r.at) > self.through or r.at == self.through and r.kind != "period_end"
            ],
            "resume_at": self.resume_at,
            "through": self.through,
            "chapter_end": self.chapter(),
            "end": self.end,
            "done": self.done,
            "counts": Counter(r.kind for r in self.rows.values()),
            "usage": self.usage(),
            "first_pass_frame_limit": self.frame_limit,
            "gaps": self.gaps(self.chapter()),
            "revision": self.revision,
            "summary": self.summary,
        }
