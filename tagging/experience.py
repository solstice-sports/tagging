"""A dated local notebook for related games. Never feed prior tags or scores to a new observer."""

import json
from collections import Counter
from pathlib import Path

from sports import default_sport

from .record import now
from .rows import require
from .sport import DEFAULT


def __getattr__(name):
    # Older callers read this attribute directly. Loading another sport should
    # never import quadball code or require its historical files.
    if name == "HISTORY":
        return default_sport().history
    raise AttributeError(name)


def snapshot(game):
    topics = Counter()
    lessons = []
    for r in game.rows.values():
        if r.kind == "read" and r.fields.get("topic") == "lesson":
            topic = r.fields.get("trigger", "film")
            topics[topic] += 1
            lessons.append(
                {
                    "date": game.changed[:10],
                    "topic": topic,
                    "source": game.config["version"],
                    "status": "model_hypothesis",
                    "result": r.fields.get("outcome"),
                    "lesson": r.note[:480],
                }
            )
    return {
        "sport": game.sport.id,
        "sport_hash": game.config.get("sport_hash"),
        "version": game.config["version"],
        "at": game.changed,
        "model": game.config["model"],
        "through": game.through,
        "done": game.done,
        "rows": len(game.rows),
        "usage": game.usage(),
        "attempts": [a["status"] for a in game.attempts],
        "replays": sum(bool(v.get("reason")) for v in game.views.values()),
        "checks": {k: len(v) for k, v in game.checks().items()},
        "lessons": lessons,
        "topics": dict(topics),
        "operator": [
            json.loads(text)
            for (text,) in game.db.execute(
                "SELECT data FROM journal WHERE event='lesson' ORDER BY rowid"
            )
        ],
    }


def learn(game, topic, text, date=None):
    require(topic.strip() and text.strip() and len(text) <= 600, "Use a topic and a short lesson.")
    game.write(
        "lesson",
        {
            "date": date or now()[:10],
            "source": game.config["version"],
            "topic": topic,
            "status": "operator_note",
            "lesson": text,
        },
    )


def library(root, current=None):
    items = []
    for file in Path(root).glob("*/results/experience.json"):
        if current and file.parents[1] == current:
            continue
        if file.is_symlink() or file.resolve().parent.parent.parent != Path(root).resolve():
            continue
        try:
            item = json.loads(file.read_text(encoding="utf-8"))
            if isinstance(item, dict) and str(item.get("version", "")).startswith("astra."):
                items.append(item)
        except (ValueError, OSError):
            continue
    return sorted(items, key=lambda x: x["at"], reverse=True)


def lessons(game):
    prior = snapshot(game)["operator"]
    if game.config.get("share_lessons"):
        for saved in library(game.folder.parent, game.folder):
            if saved.get("sport", DEFAULT) != game.sport.id:
                continue
            if saved.get("sport_hash") != game.config.get("sport_hash"):
                continue
            # Only deliberately written general lessons cross the game boundary.
            # The model's raw notes may still name players, opponents or a score.
            prior.extend(saved.get("operator", []))
    built_in = game.sport.history["experience"] if game.sport.history else []
    return built_in + sorted(prior, key=lambda x: x["date"], reverse=True)
