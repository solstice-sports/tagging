"""Exercise the first-run instructions without package installs, credentials or video."""

import contextlib
import csv
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tagging import ROOT, __version__
from tools import gate_repo


class FirstRun(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name)

    def cli(self, *args, success=True):
        result = subprocess.run(
            [sys.executable, "-B", "-S", "-m", "tagging", *args],
            check=False,
            cwd=ROOT,
            env={"HOME": str(self.home), "PATH": "", "PYTHONUTF8": "1"},
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0 if success else 1, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result.stdout if success else result.stderr

    def test_demo_and_private_followup_with_only_python(self):
        self.assertIn("no film or model used", self.cli("demo"))
        file = self.home / "a new folder" / "hockey.solstice"
        demo = self.cli("demo", "--save", file)
        self.assertIn("2/3 (67%) + 1 unclear", demo)
        self.assertIn("3/3 (100%) + 1 unclear", demo)
        packet = file.read_bytes()
        self.assertNotIn(str(self.home).encode(), packet)
        index = json.loads(self.cli("tournament", file, "--index"))
        self.assertEqual(index["games"]["example"]["players"]["wing"]["number"], "7")
        self.assertEqual(json.loads(self.cli("tournament", "--limit", "1", file))["shirts"], 2)
        self.assertIn("Duplicate game", self.cli("tournament", file, file, success=False))
        self.assertNotIn("Private film", str(index))
        self.assertEqual(packet, file.read_bytes())
        calls = json.loads(self.cli("trace", file, "b"))
        self.assertEqual(
            [c["row"]["fields"]["outcome"] for c in calls["history"]], ["blocked", "saved"]
        )
        replays = json.loads(self.cli("explain", file, "team.A", "onTargetShare", "--replays"))
        self.assertEqual(replays["recordVersion"], calls["recordVersion"])
        evidence = {play["id"]: play for play in replays["evidence"]}
        self.assertEqual(set(evidence), {"a", "b", "c", "d"})
        self.assertEqual(evidence["b"]["at"], 2)
        self.assertEqual(evidence["d"]["roles"], ["unknown"])
        self.assertIn("File exists", self.cli("demo", "--save", file, success=False))
        self.assertEqual(file.read_bytes(), packet)
        self.assertIn(".solstice", self.cli("demo", "--save", self.home / "game", success=False))
        self.assertFalse((self.home / "game").exists())

    def test_coach_and_contributor_get_the_same_release(self):
        self.assertEqual(self.cli("--version").strip(), f"Solstice Tagging {__version__}")
        for name in ("CITATION.cff", "pyproject.toml"):
            self.assertIn(f'"{__version__}"', (ROOT / name).read_text(encoding="utf-8"))
        source = "https://github.com/solstice-sports/tagging"
        citation = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
        self.assertIn(f"repository-code: {source}\n", citation)
        for name in ("README.md", "docs/coach-prompts.md"):
            guide = (ROOT / name).read_text(encoding="utf-8")
            self.assertIn(f"--branch v{__version__} {source}.git", guide)
            self.assertIn(
                f"{source}/releases/download/v{__version__}/solstice-tagging-{__version__}.zip",
                guide,
            )

    def test_local_guide_links(self):
        for name in gate_repo.CAPS.keys() | gate_repo.UNCAPPED:
            if not name.endswith(".md"):
                continue
            guide = ROOT / name
            for link in re.findall(r"\]\(([^ )]+)\)", guide.read_text(encoding="utf-8")):
                if link.startswith(("https://", "mailto:")):
                    continue
                path, _, anchor = link.partition("#")
                dest = (guide.parent / path).resolve() if path else guide
                self.assertTrue(dest.is_relative_to(ROOT) and dest.is_file(), f"{name} -> {link}")
                if anchor:
                    headings = re.findall(
                        r"^#+ (.+)$", dest.read_text(encoding="utf-8"), re.MULTILINE
                    )
                    anchors = [
                        re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in headings
                    ]
                    self.assertIn(anchor, anchors, f"{name} -> {link}")


class TournamentSchedule(unittest.TestCase):
    def test_winter_classic_pairs_each_game_with_one_broadcast_and_a_unique_folder(self):
        with (ROOT / "examples/usq-winter-classic-2026.csv").open(encoding="utf-8") as f:
            reader = csv.DictReader(f)
            self.assertEqual(
                reader.fieldnames,
                [
                    "game_id",
                    "date",
                    "round",
                    "pitch",
                    "youtube_id",
                    "chapter_start",
                    "chapter_end",
                    "start",
                    "end",
                    "team_a_id",
                    "team_a",
                    "team_b_id",
                    "team_b",
                    "frames",
                ],
            )
            rows = list(reader)
        self.assertEqual(len(rows), 21)
        self.assertEqual(
            [r["round"] for r in rows], ["Opening round"] * 18 + ["Semifinal"] * 2 + ["Final"]
        )
        broadcasts = {"1": ("DEhOgM7cAYI", 42851), "2": ("qay_r0zA2t8", 37803)}
        last = {"1": 0, "2": 0}
        teams = {}
        duration = 0
        for index, row in enumerate(rows, 1):
            self.assertNotIn(None, row)
            self.assertEqual(row["game_id"], f"usq-wc26-g{index:02d}")
            self.assertEqual(row["date"], "2026-12-05")
            pitch = row["pitch"]
            video, stop = broadcasts[pitch]
            self.assertEqual(row["youtube_id"], video)
            a, b = int(row["chapter_start"]), int(row["chapter_end"])
            self.assertTrue(last[pitch] <= a < b <= stop)
            last[pitch] = b
            self.assertEqual(int(row["start"]), a - 12)
            self.assertEqual(int(row["end"]), min(b + 12, stop))
            duration += b - a
            self.assertGreater(int(row["frames"]), 0)
            self.assertNotEqual(row["team_a_id"], row["team_b_id"])
            for key in ("team_a", "team_b"):
                team = row[key + "_id"]
                self.assertRegex(team, r"^usq-wc26-[a-z-]+$")
                self.assertTrue(row[key].strip())
                self.assertEqual(teams.setdefault(team, row[key]), row[key])
        self.assertEqual(duration, 50727)
        self.assertEqual(len(teams), 9)
        self.assertEqual(len(set(teams.values())), 9)
        self.assertEqual(last, {pitch: end for pitch, (_, end) in broadcasts.items()})


class ReleaseInventory(unittest.TestCase):
    def test_zip_check_is_local_and_rejects_extra_missing_and_oversized_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "kit"
            root.mkdir()
            (root.parent / ".git").mkdir()
            (root / "work").mkdir()
            (root / "work" / "game.sqlite3").touch()
            (root / "guide.md").write_text("ab")
            (root / "LICENSE").touch()

            def measure():
                output = io.StringIO()
                with (
                    contextlib.redirect_stdout(output),
                    patch.object(gate_repo, "UNCAPPED", {"LICENSE"}),
                    patch.object(gate_repo, "CAPS", {"guide.md": 3}),
                    patch.object(gate_repo, "GROUPS", {"guides": (("guide",), 2)}),
                ):
                    status = gate_repo.check(root, lambda text, **_: list(text))
                return status, output.getvalue()

            self.assertEqual(measure()[0], 0)
            (root / "LICENSE").unlink()
            (root / "guide.md").write_text("abcd")
            (root / "record.json").write_text("private")
            status, message = measure()
            self.assertEqual(status, 1)
            self.assertIn("Unlisted file: record.json", message)
            self.assertIn("Expected a regular file: LICENSE", message)
            self.assertIn("guide.md has 4 tokens, limit 3", message)
            self.assertIn("[guides] has 4 tokens, limit 2", message)
