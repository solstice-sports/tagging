"""Run from a clone or extracted release with Python 3.10+ on macOS or Linux."""

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import sqlite3
import sys
import uuid
from datetime import date
from pathlib import Path

from . import MODEL, VERSION, __version__, analyst, codex, experience, film, portable, sport
from .record import Game, exclusive, now
from .rows import encode, require
from .timeline import assignment


def clock(value):
    try:
        parts = value.split(":")
        if not 1 <= len(parts) <= 3:
            raise ValueError
        seconds = 0.0
        for i, part in enumerate(parts):
            n = float(part)
            if not math.isfinite(n) or n < 0 or (i and n >= 60):
                raise ValueError
            seconds = 60 * seconds + n
        return seconds
    except ValueError:
        raise argparse.ArgumentTypeError("Use seconds or hh:mm:ss.s") from None


def positive(value):
    if int(value) < 1:
        raise argparse.ArgumentTypeError("Use a positive integer.")
    return int(value)


def code(value):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}", value):
        raise argparse.ArgumentTypeError("Use a Solstice ID.")
    return value


def doctor():
    found = {name: bool(shutil.which(name)) for name in ("ffmpeg", "ffprobe", "codex", "yt-dlp")}
    print(encode(found))
    require(
        all(found[k] for k in ("ffmpeg", "ffprobe", "codex")), "Install the missing required tools."
    )
    with codex.connection() as host:
        limits = host.limits()
        host.start(analyst.SPECS)
    print(
        encode(
            {
                "model": MODEL,
                "tier": "default",
                "subscription": True,
                "windows": limits,
                "tools": [t["name"] for t in analyst.SPECS],
                "inference": False,
            }
        )
    )


def prepare(folder, args):
    profile = sport.select(args.sport)
    teams = [
        {"id": team_id, "name": name.strip(), "kit": kit}
        for team_id, name, kit in zip(args.team_ids, (args.a, args.b), (args.kit_a, args.kit_b))
    ]
    title = args.title or " vs ".join(t["name"] for t in teams)
    require(
        all(0 < len(v.strip()) <= 240 for v in (title, args.a, args.b)),
        "Check team names and title.",
    )
    require(teams[0]["id"] != teams[1]["id"], "The two sides need different IDs.")
    require(
        args.date is None or date.fromisoformat(args.date).isoformat() == args.date,
        "Use YYYY-MM-DD.",
    )
    require(args.initial is None or min(args.initial) >= 0, "Scores cannot be negative.")
    parsed = film.youtube(args.source)
    youtube = args.youtube_id or parsed
    require(not parsed or youtube == parsed, "Film ID disagrees with the URL.")
    require(not youtube or re.fullmatch(r"[-_A-Za-z0-9]{11}", youtube), "Invalid YouTube ID.")
    require(
        math.isfinite(args.offset)
        and (not args.offset or youtube)
        and args.start + args.offset >= 0,
        "Check film ID and offset.",
    )
    require(not parsed or args.offset == 0, "Use zero offset for an original YouTube link.")
    questions = (
        Path(args.questions).expanduser().read_text(encoding="utf-8") if args.questions else ""
    )
    source_key = hashlib.sha256(args.source.encode()).hexdigest()
    options = {
        "source_key": source_key,
        "title": title.strip(),
        "teams": teams,
        "youtube": youtube,
        "offset": args.offset,
        "rules": args.rules,
        "date": args.date,
        "initial": args.initial,
        "questions": questions,
        "chapter": args.chapter,
        "frames": args.frames,
        "requested_range": [args.start, args.end],
        "share_lessons": args.use_local_history,
        "requested_ids": [args.game_id, args.run_id],
    }
    if args.omit:
        options["omit"] = args.omit
        assignment(args.start, args.end if args.end is not None else math.inf, args.omit)
    if (folder / "game.sqlite3").exists():
        with Game(folder) as game:
            require(
                all(game.config.get(k) == v for k, v in options.items())
                and game.config.get("omit") == args.omit
                and game.sport.id == profile["sport"]["id"]
                and (
                    "sport" not in game.config or game.config["sport_hash"] == profile["sport_hash"]
                ),
                "A different setup is saved here. Select another folder or resume the existing one.",
            )
            print("Matching game already prepared. Use resume.")
            print(encode(game.status()))
            return
    require(
        not any(p for p in folder.iterdir() if p.name != ".writer"),
        "Choose a new or empty folder. To reuse an earlier download, pass its file path as the source in a new folder, with --youtube-id when applicable.",
    )
    path = film.resolve(args.source, folder)
    meta = film.probe(path)
    stop = args.end if args.end is not None else meta["duration"]
    require(
        args.start < stop <= meta["duration"], f"Choose a range within {meta['duration']} seconds."
    )
    assigned = assignment(args.start, stop, args.omit or [])
    report = film.smoke(path, meta, *max(assigned, key=lambda s: s[1] - s[0]))
    digest = film.fingerprint(path)
    keys = [digest, args.start, stop, args.team_ids]
    if profile["sport"]["id"] != sport.DEFAULT:
        keys.append(profile["sport"]["id"])
    if args.omit:
        keys.append(args.omit)
    identity = hashlib.sha256(encode(keys).encode()).hexdigest()[:24]
    config = dict(
        options,
        version=VERSION,
        model=MODEL,
        range=[args.start, stop],
        path=str(path),
        sha256=digest,
        media=meta,
        preflight=report,
        prepared=now(),
        **profile,
        game_id=args.game_id or "game_" + identity,
        run_id=args.run_id or "astra_" + uuid.uuid4().hex,
    )
    with Game(folder, config):
        pass
    print(
        encode(
            {
                "game": config["game_id"],
                "run": config["run_id"],
                "sport": profile["sport"]["id"],
                "media": meta,
                "range": config["range"],
                "assigned": assigned,
                "sample": report,
                "free_gib": round(shutil.disk_usage(folder).free / 2**30, 2),
                "chapter_seconds": args.chapter,
                "frame_ceiling": args.frames,
            }
        )
    )
    print("Local preparation only. No tagging started.")
    if profile["sport"]["id"] == sport.DEFAULT:
        print(
            "Historical first passes on two broadcasts took 5h47–5h55 and about 1.9–2.2% of one "
            "Pro Max week. Your usage can differ. A frame limit is not a subscription limit."
        )
    else:
        print(
            "No measured usage estimate for this version. A frame limit is not a subscription limit."
        )
    if not meta["sound"]:
        print("Silent recording. No sound-based evidence will be available.")


def parse_args(argv):
    p = argparse.ArgumentParser(
        prog="python3 -m tagging",
        description="Analyze both teams from one recording. Try demo offline or see START-HERE.md.",
    )
    p.add_argument("--version", action="version", version=f"Solstice Tagging {__version__}")
    sub = p.add_subparsers(dest="action", required=True)
    demo = sub.add_parser(
        "demo", help="Follow a corrected hockey shot offline. Only Python is needed."
    )
    demo.add_argument(
        "--save",
        type=Path,
        metavar="FILE.solstice",
        help="Keep the invented game in a new file for offline questions.",
    )
    sub.add_parser("doctor", help="Check local tools and Codex without inference.")
    event = sub.add_parser("tournament", help="Index shirts and shortlist replays offline.")
    event.add_argument("games", type=Path, nargs="+", help="Game folders or private files.")
    event.add_argument("--index", action="store_true", help="Include all groups and film windows.")
    event.add_argument("--limit", type=positive, default=6, help="Replay cases (default 6).")
    sports = sub.add_parser(
        "sports", help="List sports or preview a named sport or JSON file offline."
    )
    sports.add_argument("sport", nargs="?")
    mode = sports.add_mutually_exclusive_group()
    mode.add_argument(
        "--fields", action="store_true", help="List the events, roles and filters for extra counts."
    )
    mode.add_argument(
        "--check",
        nargs="?",
        const="",
        metavar="FILE",
        help="Try a synthetic example (defaults to example.json beside the sport).",
    )
    history = sub.add_parser("history", help="Show the dated notebook for this work directory.")
    history.add_argument("root", type=Path)
    history.add_argument("--sport", help="Select a sport and its matching history.")
    restore = sub.add_parser("restore", help="Reopen a private game in a new folder offline.")
    restore.add_argument("record", type=Path)
    restore.add_argument("folder", type=Path)
    restore.add_argument("--film", type=Path, help="Optional original recording on this device.")
    commands = {}
    for key, purpose in (
        ("prepare", "Identify a recording and test a small view locally."),
        ("attach", "Connect an exact local copy of the original film to this game."),
        ("run", "Watch one game or continue a checkpoint."),
        ("resume", "Continue from saved evidence."),
        ("status", "Show progress and receipt totals."),
        ("study", "Calculate counts or shares from saved events and reads. Prints JSON."),
        ("explain", "Find plays in a game folder, private .solstice or shared tagged-run.json."),
        ("trace", "Show one private observation, previous calls, linked plays and film views."),
        ("learn", "Save a local operator lesson without changing film facts."),
        ("revisit", "Ask Astra a focused follow-up on a finished game."),
        ("export", "Regenerate the local results without calling Astra."),
        ("clips", "Cut the coaching examples and counterexamples and link them in the report."),
        ("clip", "Cut a local clip around a saved row."),
    ):
        cmd = commands[key] = sub.add_parser(key, help=purpose)
        cmd.add_argument("folder", type=Path)
    commands["study"].add_argument("counts", type=Path, help="JSON object of extra counts.")
    commands["trace"].add_argument("id", help="Observation ID from explain.")
    commands["attach"].add_argument("film", type=Path)
    commands["explain"].add_argument("subject", help="team.A, team.B or player.ID")
    commands["explain"].add_argument(
        "metric", nargs="?", help="Omit to list keys including read.TOPIC follow-ups."
    )
    commands["explain"].add_argument(
        "--replays", action="store_true", help="List film windows and roles without prior notes."
    )
    commands["explain"].add_argument(
        "--counts", type=Path, help="Explain a measurement from a study file."
    )
    init = commands["prepare"]
    init.add_argument("source", help="Film path or single-video HTTPS link.")
    init.add_argument(
        "--sport",
        default=sport.DEFAULT,
        help="A sport name or sport JSON file. Defaults to quadball.",
    )
    init.add_argument("--a", required=True, help="First team name.")
    init.add_argument("--b", required=True, help="Second team name.")
    init.add_argument("--kit-a", default="")
    init.add_argument("--kit-b", default="")
    init.add_argument("--title")
    init.add_argument("--date")
    init.add_argument("--rules", default="unspecified", help="mlq or the actual competition rules.")
    init.add_argument("--initial", nargs=2, type=int, metavar=("A", "B"))
    init.add_argument("--questions", help="Personal scouting brief as a UTF-8 text file.")
    init.add_argument(
        "--use-local-history",
        action="store_true",
        help="Use local lessons from sibling games in the same work directory.",
    )
    init.add_argument("--start", type=clock, default=0.0)
    init.add_argument("--end", type=clock)
    init.add_argument(
        "--omit",
        nargs=2,
        type=clock,
        action="append",
        metavar=("FROM", "TO"),
        help="Leave a known intermission out of the assignment. Repeat in order.",
    )
    init.add_argument(
        "--chapter", type=positive, default=600, help="Seconds between fresh contexts."
    )
    init.add_argument("--frames", type=positive, default=12000)
    for cmd in (init, commands["export"]):
        cmd.add_argument("--team-ids", nargs=2, type=code)
        cmd.add_argument("--game-id", type=code)
        cmd.add_argument("--run-id", type=code)
    init.set_defaults(team_ids=["team-a", "team-b"])
    init.add_argument("--youtube-id")
    init.add_argument(
        "--offset", type=float, default=0.0, help="YouTube time minus source time, seconds."
    )
    for action in ("run", "resume", "revisit"):
        cmd = commands[action]
        cmd.add_argument("--minutes", type=positive, help="Wall-time budget this invocation.")
        cmd.add_argument(
            "--frames", type=positive, help="Total first-pass ceiling or focused replay allowance."
        )
        if action == "revisit":
            cmd.add_argument(
                "--new-reads",
                action="store_true",
                help="Protect all existing rows and allow only new interpretations.",
            )
            cmd.add_argument(
                "focus",
                nargs="?",
                default=(
                    "Consult this game's record, open questions and dated lessons. Pick only the "
                    "most consequential checks. If none warrant replay, save that finding."
                ),
            )
        else:
            cmd.add_argument("--one-chapter", action="store_true")
    commands["clip"].add_argument("id")
    commands["clip"].add_argument("--pad", type=positive, default=5)
    commands["clip"].add_argument(
        "--stop-before",
        type=clock,
        metavar="SECONDS",
        help="Export a silent clip from --pad seconds before the row to this far before it.",
    )
    commands["learn"].add_argument("topic")
    commands["learn"].add_argument("lesson")
    commands["learn"].add_argument("--date", type=date.fromisoformat)
    # Older argparse versions can consume the optional final positional
    # before a flag, then reject the question or metric following it.
    if argv and argv[0] in ("revisit", "explain"):
        action = argv[0]
        return commands[action].parse_intermixed_args(argv[1:], argparse.Namespace(action=action))
    return p.parse_args(argv)


def main():
    os.umask(0o077)
    a = parse_args(sys.argv[1:])
    if a.action == "demo":
        from .examples import demo

        return demo(a.save)
    if a.action == "doctor":
        return doctor()
    if a.action == "tournament":
        from .tournament import people, shortlist

        index = people(a.games, a.limit)
        print(encode(index if a.index else shortlist(index)))
        return
    if a.action == "sports":
        if a.check is not None:
            from .examples import example_file, run_example

            require(a.sport or not a.check, "Give a sport name before --check FILE.")
            result = (
                run_example(a.sport, a.check)
                if a.sport
                else [
                    run_example(name) for name in sport.available() if example_file(name).is_file()
                ]
            )
            print(json.dumps(result, indent=2))
        elif a.fields:
            require(a.sport, "Name a sport or definition to inspect.")
            print(
                json.dumps(
                    sport.restore(sport.select(a.sport)).events, indent=2, ensure_ascii=False
                )
            )
        else:
            print(sport.select(a.sport)["brief"] if a.sport else "\n".join(sport.available()))
        return
    if a.action == "history":
        selected = sport.restore(sport.select(a.sport or sport.DEFAULT))
        games = experience.library(a.root.expanduser())
        if a.sport:
            games = [g for g in games if g.get("sport", sport.DEFAULT) == selected.id]
        print(
            json.dumps(
                {
                    "background": selected.history,
                    "games": games,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return
    folder = a.folder.expanduser().resolve()
    if a.action == "restore":
        version = portable.restore(a.record.expanduser(), folder, a.film)
        print(f"Restored private game {version[:12]} to {folder}. No analysis started.")
        print("Use resume or revisit only if you trust the sport instructions in this file.")
        return
    if a.action == "attach":
        with exclusive(folder), Game(folder) as game:
            portable.recording(game, a.film)
        print("Recording verified and connected locally.")
        return
    if a.action == "explain" and folder.is_file() and folder.suffix.lower() != ".solstice":
        from .shared import explain_file

        require(
            a.counts is None,
            "Use the original game folder or a private .solstice copy for extra calculations.",
        )
        data = explain_file(folder, a.subject, a.metric, replays=a.replays)
        print(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False))
        return
    if a.action == "prepare":
        folder.mkdir(parents=True, exist_ok=True)
        with exclusive(folder):
            return prepare(folder, a)
    if a.action in ("status", "study", "explain", "trace"):
        from .queries import explain, study, trace

        with portable.open_record(folder) as (game, version):
            if a.action == "status":
                data = {**game.status(), "checks": game.checks()}
            elif a.action == "study":
                data = study(game, a.counts)
            elif a.action == "trace":
                data = trace(game, a.id)
            else:
                data = explain(game, a.subject, a.metric, a.counts, replays=a.replays)
            if version:
                data = {"recordVersion": version, **data}
            print(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False))
        return
    with exclusive(folder), Game(folder) as game:
        if a.action == "clip":
            path = analyst.check_source(game)
            require(a.id in game.rows, "Unknown row ID.")
            r = game.rows[a.id]
            left, right = game.segment(r.at, closing=r.kind == "period_end")
            if a.stop_before is not None:
                require(0 < a.stop_before < a.pad, "Use 0 < --stop-before < --pad.")
                start = max(left, r.at - a.pad)
                stop = round(r.at - a.stop_before, 12)
                # A row ID or source filename can give away the result.
                key = hashlib.sha256(encode([game.config["sha256"], start, stop]).encode())
                dest = folder / "lead-ins" / f"play-{key.hexdigest()[:16]}.mp4"
                dest.parent.mkdir(exist_ok=True)
                last = film.lead_in(path, game.config["media"], start, stop, dest)
                print(f"Last source picture {last:.6f}s, {r.at - last:.6f}s before the row.")
                print(dest)
                return
            dest = folder / f"{r.id}.mp4"
            film.clip(
                path,
                game.config["media"],
                max(left, r.at - a.pad),
                min(right, (r.end or r.at) + a.pad),
                dest,
            )
            print(dest)
            return
        from .export import coaching_clips, deliver, export_for_target

        if a.action == "export" and any((a.team_ids, a.game_id, a.run_id)):
            require(
                a.game_id and a.run_id and a.team_ids and a.team_ids[0] != a.team_ids[1],
                "Provide the matching source game ID, run ID and two distinct ordered team IDs.",
            )
            print(export_for_target(game, a.game_id, a.run_id, a.team_ids))
            return

        try:
            if a.action == "clips":
                coaching_clips(game, analyst.check_source(game))
            elif a.action == "learn":
                experience.learn(game, a.topic, a.lesson, a.date.isoformat() if a.date else None)
            elif a.action != "export":
                analyst.run(
                    game,
                    focus=getattr(a, "focus", None),
                    new_reads=getattr(a, "new_reads", False),
                    once=getattr(a, "one_chapter", False),
                    minutes=a.minutes,
                    frames=a.frames,
                )
        finally:
            deliver(game)
            print(f"{'Finished' if game.done else 'Partial'} · {folder / 'results'}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("Interrupted. Completed saves are persistent. Use status, then resume.")
    except (ValueError, RuntimeError, OSError, sqlite3.Error) as exc:
        sys.exit(f"Tagging stopped. {exc}")
