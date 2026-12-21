"""Local sports film analysis with Astra in Codex."""

import sys
from pathlib import Path

if sys.version_info < (3, 10):  # noqa: UP036 - a source ZIP bypasses installer checks
    raise SystemExit("Solstice Tagging needs Python 3.10 or newer. Check python3 --version.")

# The source release is independent of the saved game and calculation versions.
__version__ = "1.0.0rc6"

LEGACY_VERSION = "astra.2"
VERSION = "astra.3"
JOURNAL_VERSION = 2
CALCULATIONS = "astra.sports.1"
MODEL = "gpt-6.3-astra"
ROOT = Path(__file__).resolve().parent.parent
