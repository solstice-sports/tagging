# /// script
# requires-python = ">=3.10"
# dependencies = ["tiktoken==0.14.0"]
# ///
"""Check the release inventory and context limits. Use --measure to see the counts.

Only Austin Wallace approves changes to the inventory and limits. Simplify an
oversized file in place. Never transfer code just to meet a limit.
"""

import argparse
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Keep every path explicit. Even an otherwise uncapped test must be intentional.
UNCAPPED = {
    ".github/ISSUE_TEMPLATE/commercial-licence.md",
    ".github/ISSUE_TEMPLATE/run-went-wrong.md",
    ".github/workflows/tests.yml",
    ".gitignore",
    "CITATION.cff",
    "CLAUDE.md",
    "GEMINI.md",
    "LICENSE",
    "tests/scripted_host.py",
    "tests/test_evidence.py",
    "tests/test_examples.py",
    "tests/test_field_cases.py",
    "tests/test_lessons.py",
    "tests/test_portable.py",
    "tests/test_record.py",
    "tests/test_release.py",
    "tests/test_round_trip.py",
    "tests/test_sports.py",
    "tests/walk.py",
    "tests/walk_sports.py",
}

CAPS = {
    "AGENTS.md": 1000,
    "BRIEF.md": 3900,
    "CONTRIBUTING.md": 1100,
    "README.md": 1100,
    "SECURITY.md": 750,
    "START-HERE.md": 5400,
    "docs/add-a-sport.md": 2100,
    "docs/before-after.md": 2150,
    "docs/coach-prompts.md": 1600,
    "docs/paired.csv": 600,
    "docs/tournaments.md": 1350,
    "examples/after-step.json": 100,
    "examples/defending-pressure.json": 150,
    "examples/defending-pressure.md": 500,
    "examples/quadball-counts.json": 150,
    "examples/repeat-attacks.md": 700,
    "examples/soccer-counts.json": 200,
    "examples/table-tennis/example.json": 400,
    "examples/table-tennis/sport.json": 300,
    "examples/usq-winter-classic-2026.csv": 1500,
    "history.json": 1250,
    "pyproject.toml": 200,
    "sports/RECORD.md": 1000,
    "sports/__init__.py": 200,
    "sports/hockey/BRIEF.md": 250,
    "sports/hockey/analysis.py": 150,
    "sports/hockey/example.json": 700,
    "sports/hockey/sport.json": 350,
    "sports/quadball/__init__.py": 900,
    "sports/quadball/checks.py": 1100,
    "sports/quadball/example.json": 650,
    "sports/quadball/portable.py": 1350,
    "sports/quadball/report.py": 1800,
    "sports/quadball/rows.py": 3650,
    "sports/quadball/stats.py": 5200,
    "sports/soccer/BRIEF.md": 600,
    "sports/soccer/analysis.py": 1050,
    "sports/soccer/example.json": 600,
    "sports/soccer/sport.json": 550,
    "sports/ultimate/BRIEF.md": 600,
    "sports/ultimate/analysis.py": 1750,
    "sports/ultimate/example.json": 450,
    "sports/ultimate/points.py": 1300,
    "sports/ultimate/sport.json": 350,
    "sports/volleyball/BRIEF.md": 200,
    "sports/volleyball/example.json": 350,
    "sports/volleyball/sport.json": 300,
    "tagging/__init__.py": 200,
    "tagging/__main__.py": 4900,
    "tagging/analyst.py": 3950,
    "tagging/codex.py": 1900,
    "tagging/definitions.py": 1950,
    "tagging/events.py": 2900,
    "tagging/examples.py": 1500,
    "tagging/experience.py": 850,
    "tagging/export.py": 3450,
    "tagging/film.py": 3850,
    "tagging/portable.py": 2950,
    "tagging/queries.py": 2200,
    "tagging/record.py": 3800,
    "tagging/rows.py": 2050,
    "tagging/shared.py": 1700,
    "tagging/sport.py": 1000,
    "tagging/stats.py": 2550,
    "tagging/tagged.py": 3650,
    "tagging/timeline.py": 800,
    "tagging/tournament.py": 1800,
    "tools/check_solstice.mjs": 1600,
    "tools/gate_repo.py": 2250,
    "tools/run_tests.sh": 400,
}

GROUPS = {
    "core": (("tagging/",), 45500),
    "run instructions": (("AGENTS.md", "README.md", "START-HERE.md", "BRIEF.md"), 11000),
    "kit": (("tagging/", "sports/", "tools/", "BRIEF.md", "history.json"), 79500),
    "guides": (
        ("README.md", "AGENTS.md", "START-HERE.md", "CONTRIBUTING.md", "SECURITY.md", "docs/"),
        16500,
    ),
}


def inventory(root):
    if (root / ".git").exists():
        files = subprocess.check_output(["git", "ls-files", "-z"], cwd=root)
        return set(filter(None, os.fsdecode(files).split("\0")))
    # A ZIP can be unpacked inside a different Git checkout. Ignore its parent.
    names = set()
    for folder, dirs, files in os.walk(root):
        base = Path(folder).relative_to(root)
        for directory in dirs.copy():
            if (root / base / directory).is_symlink():
                names.add(str(base / directory))
                dirs.remove(directory)
            elif directory in {"__pycache__", ".venv", ".ruff_cache", ".pytest_cache"} or (
                base == Path(".") and directory in {"work", "dist"}
            ):
                dirs.remove(directory)
        names.update(str(base / name) for name in files if name != ".DS_Store")
    return names


def check(root, encode, measure=False):
    files = inventory(root)
    allowed = CAPS.keys() | UNCAPPED
    problems = [f"Unlisted file: {name}" for name in sorted(files - allowed)]
    counts = {}
    for name in sorted(allowed):
        path = root / name
        if name not in files or path.is_symlink() or not path.is_file():
            problems.append(f"Expected a regular file: {name}")
        elif name in CAPS:
            counts[name] = len(encode(path.read_text(encoding="utf-8"), disallowed_special=()))

    def compare(name, count, cap):
        if measure:
            print(f"{count:7} {cap:7}  {name}")
        if count > cap:
            problems.append(f"{name} has {count} tokens, limit {cap}.")

    for name, count in counts.items():
        compare(name, count, CAPS[name])
    for group, (prefixes, cap) in GROUPS.items():
        compare(f"[{group}]", sum(n for k, n in counts.items() if k.startswith(prefixes)), cap)
    for problem in problems:
        print(problem)
    print(f"{len(files)} files, {len(counts)} with limits, {sum(counts.values())} tokens counted.")
    return int(bool(problems))


if __name__ == "__main__":
    import tiktoken

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true", help="Show each count and limit.")
    args = parser.parse_args()
    if tiktoken.__version__ != "0.14.0":
        raise SystemExit("Run with uv run --script tools/gate_repo.py for tiktoken 0.14.0.")
    raise SystemExit(check(ROOT, tiktoken.get_encoding("cl100k_base").encode, args.measure))
