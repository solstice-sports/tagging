"""The examples double as runnable references for new authors."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tagging import ROOT
from tagging.examples import example_file, run_example
from tagging.sport import available


class Examples(unittest.TestCase):
    def test_a_standalone_definition_needs_no_other_sports_or_python(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for f in [
                *ROOT.glob("tagging/*.py"),
                ROOT / "sports/RECORD.md",
                ROOT / "sports/__init__.py",
                *ROOT.glob("sports/volleyball/*.json"),
                ROOT / "sports/volleyball/BRIEF.md",
            ]:
                dest = folder / f.relative_to(ROOT)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, dest)
            (folder / "sports/volleyball/analysis.py").write_text(
                'raise AssertionError("unregistered code ran")'
            )
            command = [
                sys.executable,
                "-I",
                "-B",
                "-c",
                'import sys;sys.path.insert(0,".");from tagging.__main__ import main;main()',
                "sports",
            ]

            def cli(*options):
                return subprocess.check_output([*command, *options], cwd=folder, text=True)

            self.assertEqual("volleyball", cli().strip())
            self.assertEqual(
                "other", json.loads(cli("volleyball", "--fields"))["attack"]["roles"]["blocker"]
            )
            (check,) = json.loads(cli("--check"))
            self.assertEqual(1, check["steps"][0]["values"]["team.B"]["blocks"])

    def test_builtin_examples(self):
        shipped = {"quadball", "soccer", "ultimate", "hockey", "volleyball"}
        self.assertLessEqual(shipped, set(available()))
        for name in available():
            if name in shipped or example_file(name).exists():
                with self.subTest(sport=name):
                    result = run_example(name)
                    self.assertTrue(result["synthetic"])
                    self.assertTrue(all(step["checked"] for step in result["steps"]))

    def test_external_example_keeps_the_same_serves_after_a_changed_judgment(self):
        before, after = run_example(str(ROOT / "examples/table-tennis"))["steps"]
        self.assertIsNone(before["values"]["team.A"]["initiative.denied"])
        self.assertEqual(1, after["values"]["team.A"]["initiative.denied"])
        self.assertEqual(before["values"]["team.A"]["serve"], after["values"]["team.A"]["serve"])
