"""Full offline walkthrough with synthetic video and observations. No inference or network."""

import argparse
import json
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

from test_round_trip import exercise, make_film, read

from tagging.examples import example_file, run_example, verify
from tagging.sport import available


def walk(root, name, source):
    game = root / name
    fixture = json.loads(example_file(name).read_text(encoding="utf-8"))
    assert fixture["seconds"] == 10
    run_example(name)
    exercise(
        "prepare",
        game,
        source,
        "--a",
        "Maple",
        "--b",
        "Birch",
        "--chapter",
        5,
        "--end",
        10,
        "--sport",
        name,
        "--youtube-id",
        "fictional01",
        "--offset",
        15,
    )
    exercise("run", game, "--one-chapter", mode="example")
    assert json.loads(exercise("status", game))["through"] == 5
    exercise("resume", game, mode="example")
    assert json.loads(exercise("status", game))["done"]
    raw = read(game, "record.json")
    assert raw["progress"]["surveyed"] == [[0, 10]]
    assert len(raw["views"]) == 2
    before = read(game, "tagged-run.json")
    assert "PRIVATE" not in json.dumps(before)
    assert "Synthetic tactical example" not in json.dumps(before)
    assert not any("missing" in i["code"] for i in before["issues"])
    verify(read(game, "stats.json")["measurements"], fixture["steps"][0]["expect"])
    exercise("export", game)
    assert read(game, "tagged-run.json") == before
    (game / "before.json").write_text(json.dumps(before))
    for i in range(1, max(2, len(fixture["steps"]))):
        exercise("revisit", game, "Check the example.", mode="example")
        if i < len(fixture["steps"]):
            verify(read(game, "stats.json")["measurements"], fixture["steps"][i]["expect"])
    exercise("clips", game)
    assert list((game / "results" / "clips").glob("*.mp4"))
    assert "Synthetic example after replay" in (game / "results" / "coaching.md").read_text()
    after = read(game, "tagged-run.json")
    assert after["run"]["id"] == before["run"]["id"]
    assert all(c["contributions"] for c in after["cells"])
    assert all(v["status"] == "saved" for v in read(game, "receipt.json")["attempts"])
    private = game / "results" / "private-game.solstice"
    copy = root / "restored" / name
    exercise("restore", private, copy)
    exercise("export", copy)
    assert read(copy, "stats.json") == read(game, "stats.json")
    assert read(copy, "tagged-run.json") == after
    assert private.read_bytes() == (copy / "results" / private.name).read_bytes()
    print(game / "results" / "tagged-run.json", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scratch", type=Path)
    parser.add_argument("names", nargs="*")
    args = parser.parse_args()
    dest = args.scratch.resolve()
    dest.mkdir(parents=True)
    demo = make_film(dest, seconds=10)
    for sport in args.names or available():
        walk(dest, sport, demo)
