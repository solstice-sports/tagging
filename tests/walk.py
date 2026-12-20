"""Cold-start test for a clone or ZIP. Takes one new scratch directory as its argument."""

import argparse
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

from test_round_trip import exercise, read, walkthrough


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("scratch", type=Path)
    folder = parser.parse_args().scratch.resolve()
    folder.mkdir(parents=True)
    game = walkthrough(folder)
    original = read(game, "tagged-run.json")
    exercise("export", game)
    assert read(game, "tagged-run.json") == original
    assert original["game"]["recordedScore"] == {"a": 10, "b": 0}
    assert original["film"]["youtubeOffsetSec"] == 15
    assert [p["number"] for p in original["people"]] == ["03", None, "08"]
    assert len(original["facts"]) == 39
    assert all(c["contributions"] for c in original["cells"])
    print(game / "results" / "tagged-run.json")


if __name__ == "__main__":
    main()
