"""Resolve a sport once at preparation. A saved game carries its own definitions."""

import hashlib
import json
from pathlib import Path

from sports import DEFAULT, PROFILES, custom_analysis, default_sport

from . import JOURNAL_VERSION, ROOT
from .definitions import SLUG
from .events import EventSport
from .rows import encode, require

SPORTS = ROOT / "sports"


def available():
    return [
        *([DEFAULT] if (ROOT / "BRIEF.md").is_file() else []),
        *sorted(
            p.parent.name
            for p in SPORTS.glob("*/sport.json")
            if SLUG.fullmatch(p.parent.name) and p.parent.name != DEFAULT
        ),
    ]


def unique(items):
    result = {}
    for key, value in items:
        require(key not in result, f"Duplicate sport definition key {key}.")
        result[key] = value
    return result


def fingerprint(definition, brief, adapter):
    return hashlib.sha256(encode([definition, brief, adapter]).encode()).hexdigest()


def select(name):
    """Read data only. Nothing from a profile is imported or executed."""
    if name == DEFAULT:
        definition = default_sport().definition
        adapter = DEFAULT
        brief = (ROOT / "BRIEF.md").read_text(encoding="utf-8")
    else:
        builtin = name in available()
        path = SPORTS / name if builtin else Path(name).expanduser()
        if path.is_dir():
            path /= "sport.json"
        require(
            path.suffix == ".json" and path.is_file(),
            "Unknown sport. Choose " + ", ".join(available()) + " or a sport JSON file.",
        )
        definition = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
        require(isinstance(definition, dict), "Use a JSON object for the sport.")
        if "brief" not in definition and path.name == "sport.json":
            definition["brief"] = (path.parent / "BRIEF.md").read_text(encoding="utf-8")
        key = definition.get("id")
        require(isinstance(key, str) and SLUG.fullmatch(key), "Invalid sport id.")
        if builtin:
            require(key == name, "The sport file must match its id.")
        elif key in available():
            require(
                path.resolve() == (SPORTS / key / "sport.json").resolve() and key != DEFAULT,
                "Give a custom sport its own id.",
            )
        require(key != DEFAULT, "Give a custom sport its own id.")
        adapter = key if key in PROFILES and key in available() else None
        sport = from_definition(definition, adapter)
        brief = sport.brief()
    return {
        "journal_version": JOURNAL_VERSION,
        "sport": definition,
        "sport_adapter": adapter,
        "brief": brief,
        "sport_hash": fingerprint(definition, brief, adapter),
    }


def from_definition(definition, adapter):
    require(isinstance(definition, dict), "Invalid sport definition.")
    if adapter is None:
        return EventSport(definition)
    require(
        isinstance(adapter, str) and definition.get("id") == adapter,
        "Incorrect saved sport adapter.",
    )
    if adapter == DEFAULT:
        require(definition == default_sport().definition, "Use the original quadball kit version.")
        return default_sport()
    require(adapter in PROFILES, "This game needs its original sport calculations.")
    return custom_analysis(adapter, definition)


def restore(config):
    require(
        "experiment" not in config,
        "Research journal format. Translate the saved observations first.",
    )
    version = config.get("journal_version", 1)
    require(
        type(version) is int and version in (1, JOURNAL_VERSION),
        "Unsupported journal version. Use the kit that wrote this game.",
    )
    # Journals produced before multiple sports had no sport field.
    if "sport" not in config:
        require(version == 1 and "sport_hash" not in config, "Missing saved sport definition.")
        return default_sport()
    require(
        fingerprint(config["sport"], config.get("brief"), config.get("sport_adapter"))
        == config.get("sport_hash"),
        "Saved sport definition or instructions changed.",
    )
    return from_definition(config["sport"], config.get("sport_adapter"))
