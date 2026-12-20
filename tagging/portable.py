"""A private game is a sequence of observations, never a database or a media location."""

import contextlib
import hashlib
import json
import os
import re
import tempfile
from datetime import date, datetime
from pathlib import Path

from . import film
from .record import Game, exclusive
from .rows import encode, numeric, require
from .sport import unique

FORMAT = "solstice.game-record"
FILENAME = "private-game.solstice"
# Only durable coaching data travels. Skip host paths, account limits and token reports.
FIELDS = {
    "prepare": frozenset(
        [
            "title",
            "teams",
            "youtube",
            "offset",
            "rules",
            "date",
            "initial",
            "questions",
            "chapter",
            "frames",
            "range",
            "omit",
            "model",
            "version",
            "sha256",
            "media",
            "prepared",
            "game_id",
            "run_id",
            "journal_version",
            "sport",
            "sport_adapter",
            "brief",
            "sport_hash",
        ]
    ),
    "begin": frozenset(["model", "target", "checkpoint", "focus", "new_reads"]),
    "view": frozenset(
        [
            "start",
            "end",
            "fps",
            "crop",
            "size",
            "frame_times",
            "picture_spans",
            "audio_seconds",
            "reason",
            "field_view",
            "id",
            "attempt",
        ]
    ),
    "save": frozenset(["edits", "remove", "through", "summary", "attempt"]),
    "end": {"status"},
    "lesson": {"date", "topic", "status", "lesson", "source"},
}
MEDIA = {"width", "height", "fps", "duration", "stream", "sound"}
TEAM = {"id", "name", "kit"}


def select_fields(data, allowed):
    # The saved sport definition's fingerprint depends on key order.
    return {k: v for k, v in data.items() if k in allowed}


def contents(game):
    lines = []
    for stamp, event, raw in game.db.execute("SELECT * FROM journal ORDER BY rowid"):
        if event in ("recording", "usage"):
            continue
        value = json.loads(raw)
        if event != "frame_limit":
            value = select_fields(value, FIELDS[event])
        if event == "prepare":
            value["media"] = select_fields(value["media"], MEDIA)
            value["teams"] = [select_fields(t, TEAM) for t in value["teams"]]
            for team in value["teams"]:
                team.setdefault("kit", None)
        lines.append(encode([stamp, event, value]) + "\n")
    body = "".join(lines)
    key = hashlib.sha256(body.encode()).hexdigest()
    packet = encode({"format": FORMAT, "version": 1, "sha256": key}) + "\n" + body
    # Do not replace a recoverable copy with a journal the kit cannot read.
    _, events = decode(packet.encode())
    for _ in events:
        pass
    return packet


def validate_setup(c):
    def identifier(value):
        return re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}", value)

    require(
        c["title"].strip()
        and len(c["title"]) <= 240
        and all(identifier(c[k]) for k in ("game_id", "run_id"))
        and all(isinstance(c[k], str) and c[k] for k in ("version", "model", "brief"))
        and all(isinstance(c[k], str) for k in ("questions", "rules"))
        and (c["date"] is None or date.fromisoformat(c["date"]).isoformat() == c["date"])
        and isinstance(c["prepared"], str)
        and (
            c["initial"] is None
            or (
                isinstance(c["initial"], list)
                and len(c["initial"]) == 2
                and all(type(n) is int and n >= 0 for n in c["initial"])
            )
        )
        and re.fullmatch("[0-9a-f]{64}", c["sha256"]),
        "Invalid game identity.",
    )
    a, b = c["teams"]
    require(
        a["id"] != b["id"]
        and all(
            set(t) == TEAM
            and t["name"].strip()
            and len(t["name"]) <= 240
            and identifier(t["id"])
            and (t["kit"] is None or isinstance(t["kit"], str))
            for t in (a, b)
        ),
        "The game needs two distinct sides.",
    )
    media = c["media"]
    start, stop = c["range"]
    require(
        set(media) == MEDIA
        and all(type(media[k]) is int and media[k] > 0 for k in ("width", "height"))
        and type(media["stream"]) is int
        and media["stream"] >= 0
        and type(media["sound"]) is bool
        and numeric(media["fps"])
        and media["fps"] > 0
        and all(numeric(n) for n in (start, stop, media["duration"], c["offset"]))
        and 0 <= start < stop <= media["duration"]
        and start + c["offset"] >= 0
        and all(type(c[k]) is int and c[k] > 0 for k in ("chapter", "frames"))
        and (
            re.fullmatch(r"[A-Za-z0-9_-]{11}", c["youtube"])
            if c["youtube"] is not None
            else c["offset"] == 0
        ),
        "Invalid recording or clock.",
    )


def decode(packet):
    # Use exact bytes. JSON reserialization can change a timestamp or sport definition.
    header, _, body = packet.partition(b"\n")
    meta = {"format": FORMAT, "version": 1, "sha256": hashlib.sha256(body).hexdigest()}
    require(
        header == encode(meta).encode() and body.endswith(b"\n"),
        "Expected an intact private game file. Download a fresh copy.",
    )
    return meta["sha256"], journal(body)


def journal(body):
    try:
        yield from entries(body)
    except (
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        ArithmeticError,
        RecursionError,
    ) as exc:
        raise ValueError("Incomplete private record. Use the kit that saved it.") from exc


def entries(body):
    attempts = 0
    active = False
    views = 0
    for i, line in enumerate(body[:-1].split(b"\n")):
        entry = json.loads(line.decode(), object_pairs_hook=unique)
        require(isinstance(entry, list) and len(entry) == 3, "Expected a game event.")
        stamp, event, data = entry
        datetime.fromisoformat(stamp)
        require((i == 0) == (event == "prepare"), "Expected one initial setup.")
        if event == "frame_limit":
            require(type(data) is int and data > 0, "Invalid frame limit.")
        else:
            require(
                event in FIELDS and isinstance(data, dict) and set(data) <= FIELDS[event],
                "Unexpected private game data.",
            )
        if event == "prepare":
            validate_setup(data)
            media = data["media"]
            start, stop = data["range"]
            through = start
        if event == "begin":
            require(
                isinstance(data["model"], str)
                and data["model"]
                and isinstance(data.get("new_reads", False), bool)
                and (data["focus"] is None or isinstance(data["focus"], str))
                and numeric(data["target"])
                and numeric(data["checkpoint"])
                and start <= data["checkpoint"] <= data["target"] <= stop,
                "Invalid analysis attempt.",
            )
            attempts += 1
            active = True
        if event == "end":
            require(active and isinstance(data["status"], str), "Invalid attempt ending.")
            active = False
        if event == "lesson":
            require(
                set(data) == FIELDS[event] and all(isinstance(v, str) for v in data.values()),
                "Incomplete lesson.",
            )
        if event in ("view", "save"):
            attempt = data.get("attempt", attempts)
            require(type(attempt) is int and 0 <= attempt <= attempts, "Invalid attempt.")
        if event == "view":
            views += 1
            x, y, w, h = data["crop"]
            require(
                data["id"] == f"v{views}"
                and "attempt" in data
                and (
                    "fps" not in data
                    or numeric(data["fps"])
                    and 0 <= data["fps"] <= media["fps"] + 0.001
                )
                and all(type(n) is int for n in data["crop"])
                and 0 <= x < x + w <= media["width"]
                and 0 <= y < y + h <= media["height"]
                and (
                    "size" not in data
                    or len(data["size"]) == 2
                    and all(type(n) is int and n > 0 for n in data["size"])
                )
                and isinstance(data.get("reason", ""), str)
                and isinstance(data.get("field_view", False), bool)
                and numeric(data["start"])
                and numeric(data["end"])
                and start <= data["start"] < data["end"] <= stop
                and isinstance(data["frame_times"], list)
                and all(
                    numeric(t) and data["start"] <= t < data["end"] for t in data["frame_times"]
                )
                and all(
                    numeric(a) and numeric(b) and data["start"] <= a < b <= data["end"]
                    for a, b in data.get("picture_spans", [])
                )
                and numeric(data["audio_seconds"])
                and data["audio_seconds"] >= 0,
                "Invalid saved film view.",
            )
        if event == "save":
            require(
                numeric(data["through"])
                and through <= data["through"] <= stop
                and isinstance(data["summary"], str)
                and isinstance(data["remove"], list)
                and isinstance(data["edits"], list),
                "Invalid checkpoint.",
            )
            through = data["through"]
        yield stamp, event, data


def recording(game, path):
    path = path.expanduser().resolve()
    require(
        path.is_file() and film.fingerprint(path) == game.config["sha256"],
        "Choose the exact original recording. This file does not match the game.",
    )
    probe = film.probe(path)
    require(
        all(probe[k] == game.config["media"][k] for k in MEDIA),
        "The recording does not match the saved media settings.",
    )
    # Local only. A file can never nominate a path or enable reading neighbouring games.
    game.write("recording", str(path))


def restore(source, destination, media=None):
    """Only make the new journal visible after its observations and links have replayed."""
    from .stats import table

    require(source.is_file(), "Choose an existing .solstice file to restore.")
    destination.mkdir(parents=True, exist_ok=True)
    with exclusive(destination), tempfile.TemporaryDirectory(dir=destination) as scratch:
        scratch = Path(scratch)
        require(
            not any(p for p in destination.iterdir() if p != scratch and p.name != ".writer"),
            "Restore to a new or empty game folder.",
        )
        try:
            version, events = decode(source.read_bytes())
            stamp, _, setup = next(events)
            with Game(scratch, setup) as game, game.db:
                game.db.execute("UPDATE journal SET at=?", (stamp,))
                game.db.executemany(
                    "INSERT INTO journal VALUES (?,?,?)",
                    ((at, event, encode(data)) for at, event, data in events),
                )
            with Game(scratch) as game:
                game.status()
                table(game)
                if media is not None:
                    recording(game, media)
        except (
            KeyError,
            TypeError,
            IndexError,
            AttributeError,
            ArithmeticError,
            RecursionError,
            StopIteration,
        ) as exc:
            raise ValueError("Incomplete private record. Use the kit that saved it.") from exc
        target = destination / "game.sqlite3"
        require(not target.exists(), "Restore to a new or empty game folder.")
        os.replace(scratch / "game.sqlite3", target)
        return version


@contextlib.contextmanager
def open_record(path):
    if path.is_dir():
        with Game(path) as game:
            yield game, None
    else:
        require(path.is_file(), "Choose an existing game folder or .solstice file.")
        with tempfile.TemporaryDirectory() as folder:
            version = restore(path, Path(folder))
            with Game(folder) as game:
                yield game, version
