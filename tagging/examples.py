"""Let a sport author check a small invented game before spending any film usage."""

import json
import shlex
import tempfile
from pathlib import Path

from . import VERSION, portable, sport, tagged
from .export import clock, report, show
from .record import Game, now
from .rows import encode, numeric, require
from .stats import table


def example_file(name):
    folder = sport.SPORTS / name if name in sport.available() else Path(name).expanduser()
    if folder.is_file():
        folder = folder.parent
    return folder / "example.json"


def verify(stats, expected):
    require(isinstance(expected, dict) and expected, "Provide expected values by subject.")
    checked = 0
    for subject, metrics in expected.items():
        require(
            subject in stats and isinstance(metrics, dict), f"Unknown example subject {subject}."
        )
        for key, target in metrics.items():
            require(key in stats[subject], f"No result for {subject} {key}.")
            detail = stats[subject][key]
            subset = target if isinstance(target, dict) else {"value": target}
            require(subset, f"Specify an expected result for {key}.")
            for field, wanted in subset.items():
                require(
                    field in detail and detail[field] == wanted,
                    f"{subject} {key}.{field} expected {wanted}, got {detail.get(field)}.",
                )
            checked += 1
    require(checked, "Check at least one example value.")
    return checked


def revisions(name, path=None):
    """Use the real save, reopen, calculation, report and portable writer in a temporary folder."""
    profile = sport.select(name)
    example = json.loads(
        (Path(path).expanduser() if path else example_file(name)).read_text(encoding="utf-8"),
        object_pairs_hook=sport.unique,
    )
    require(
        isinstance(example, dict)
        and set(example) == {"seconds", "steps"}
        and isinstance(example["steps"], list)
        and example["steps"],
        "Provide seconds and at least one example step.",
    )
    seconds = example["seconds"]
    require(numeric(seconds) and seconds > 0, "Example duration must be positive.")
    config = {
        **profile,
        "model": "synthetic",
        "version": VERSION,
        "rules": "unspecified",
        "title": "Synthetic example",
        "questions": "",
        "prepared": now(),
        "frames": 1,
        "sha256": "0" * 64,  # The example has no recording to attach.
        "initial": None,
        "date": None,
        "chapter": max(1, int(seconds) + 1),
        "range": [0, seconds],
        "media": {
            "sound": False,
            "width": 80,
            "height": 60,
            "duration": seconds,
            "fps": 1,
            "stream": 0,
        },
        "teams": [{"id": "a", "name": "Example A"}, {"id": "b", "name": "Example B"}],
        "game_id": "example",
        "run_id": "example",
        "youtube": None,
        "offset": 0,
    }
    with tempfile.TemporaryDirectory() as folder:
        with Game(folder, config) as g:
            g.view(
                {
                    "start": 0,
                    "end": seconds,
                    "crop": [0, 0, 80, 60],
                    "frame_times": [0],
                    "audio_seconds": 0,
                }
            )
        for step in example["steps"]:
            require(
                isinstance(step, dict)
                and "rows" in step
                and "expect" in step
                and set(step) <= {"rows", "expect", "remove"},
                "Each step needs rows and expect.",
            )
            with Game(folder) as g:
                g.save(step["rows"], remove=step.get("remove", []), through=seconds)
            with Game(folder) as g:
                stats = table(g)
                checked = verify(stats, step["expect"])
                doc = tagged.build(g, stats)
                report(g, stats, doc, len(encode(doc).encode()))
                yield (
                    g,
                    stats,
                    {
                        "revision": g.revision,
                        "facts": len(doc["facts"]),
                        "measurements": len(doc["cells"]),
                        "checked": checked,
                        "values": {
                            subject: {key: stats[subject][key]["value"] for key in keys}
                            for subject, keys in step["expect"].items()
                        },
                    },
                )


def run_example(name, path=None):
    steps = []
    for game, _, result in revisions(name, path):
        steps.append(result)
    return {"sport": game.sport.id, "synthetic": True, "steps": steps}


def demo(save=None):
    """Use the actual sport example and journal for the numbers and the follow-up."""
    if save is not None:
        save = save.expanduser()
        require(save.suffix == ".solstice", "Choose a new file ending in .solstice.")
    print("Hockey · invented plays · no film or model used")
    print("How often did Team A get the puck on target?")
    for game, stats, _ in revisions("hockey"):
        shot = game.rows["b"]
        print(f"\nCall {game.revision} · shot b at {clock(shot.at)} was {shot.fields['outcome']}")
        print("  Team A on target  ", show(stats["team.A"]["onTargetShare"]))
        print("  Team B saves      ", show(stats["team.B"]["saves"]))
        if save is not None:
            packet = portable.contents(game)
    print("\nShot d is still unclear. The shootout counts separately.")
    print("* These counts cover the observed plays only.")
    if save is None:
        print("Keep both calls with  python3 -m tagging demo --save work/hockey.solstice")
        return
    save.parent.mkdir(parents=True, exist_ok=True)
    with save.open("x", encoding="utf-8") as file:
        file.write(packet)
    file_arg = shlex.quote(str(save.absolute()) if str(save).startswith("-") else str(save))
    print(f"See the correction    python3 -m tagging trace {file_arg} b")
    print(
        f"Find the plays        python3 -m tagging explain {file_arg} team.A onTargetShare --replays"
    )
