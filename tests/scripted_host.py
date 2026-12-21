"""Scripted analyst for the five-second test. No Codex process, model, key, or network."""

import base64
import io
import json
import sys
import wave
from pathlib import Path


def send(obj):
    print(json.dumps(obj), flush=True)


def tool(name, **args):
    send(
        {
            "method": "item/tool/call",
            "id": 100,
            "params": {
                "threadId": "demo",
                "turnId": "t",
                "callId": "fixture",
                "tool": name,
                "arguments": args,
            },
        }
    )
    response = json.loads(input())["result"]
    assert response["success"], response["contentItems"][0]["text"]
    items = response["contentItems"]
    return json.loads(items[0]["text"]), items[1:]


def example_chapter(text, context, status):
    """Send the sport's invented observations through the three actual tools."""
    name = context["sport"]
    if name != "quadball":
        assert not any(
            word in text.lower() for word in ("quaffle", "bludger", "flag_catch", "quadball")
        )
    path = Path(__file__).resolve().parents[1] / "sports" / name / "example.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    start, end = context["resume_at"], context["chapter_end"]
    revisit = start == end
    view, media = tool(
        "watch_film",
        start=0 if revisit else start,
        end=end,
        fps=2,
        width=128,
        audio=True,
        reason="Check the example correction" if revisit else "",
    )
    assert media and media[0]["type"] == "inputImage" and media[-1]["type"] == "inputAudio"
    view_id = view["id"]
    if revisit:
        first, _ = tool("read_record", kind="story", id="storyA")
        story = first["rows"][0]
        story[-1] = "Synthetic example after replay."
        story[7].append(view_id)
        i = status["revision"] - 1
        step = data["steps"][i] if i < len(data["steps"]) else {"rows": []}
        for row in step["rows"]:
            row[7] = [view_id]
        tool("save_record", edits=json.dumps([story, *step["rows"]]), remove=step.get("remove", []))
        return
    rows = []
    original = data["steps"][0]["rows"]
    for row in original:
        at, stop = row[2:4]
        if at >= end or (at < start and (stop is None or stop <= start)):
            continue
        if stop is not None:
            row[3] = min(stop, end)
        row[7] = ["v1", view_id] if at < start else [view_id]
        rows.append(row)
    if end == data["seconds"]:
        assert context["summary"] == "First half saved."
        actions = [r for r in original if r[0] not in ("clock", "coverage", "person", "shift")]
        for side in "AB":
            target = next((r for r in actions if r[4] == side), actions[0])
            rows.append(
                [
                    "story",
                    "story" + side,
                    target[2],
                    None,
                    side,
                    None,
                    {"topic": "example", "action": target[1]},
                    target[7],
                    "Synthetic tactical example.",
                ]
            )
    tool(
        "save_record",
        edits=json.dumps(rows),
        through=end,
        summary="First half saved." if not start else "Example complete.",
    )


def session(data):
    text = data["input"][0]["text"]
    assert data["serviceTierForTurn"] == "default"
    context = json.loads(text.rsplit("\n\n", 1)[-1])
    start, end = context["through"], context["chapter_end"]
    assert "PRIVATE-FILE-PATH" not in text
    status, _ = tool("read_record", kind="status")
    assert status["through"] == start
    if mode == "example":
        return example_chapter(text, context, status)
    send(
        {
            "method": "thread/tokenUsage/updated",
            "params": {
                "threadId": "demo",
                "tokenUsage": {"total": {"totalTokens": 42, "inputTokens": 36, "outputTokens": 6}},
            },
        }
    )
    if start == end and "Preserve every existing row" in text:
        plays, _ = tool("read_record", kind="stats", subject="team.A", metric="sharedPressure")
        (play,) = plays["rows"]
        assert play["roles"] == ["numerator", "denominator"] and "note" not in play
        assert play["cues"] == {"b_at": 2.8, "reply_at": 2.9, "q_at": 3.2}
        phase, _ = tool("read_record", kind="half", id=play["id"])
        assert phase["source"]["attempt"] == 3
        a, b = play["watch"]
        view, media = tool(
            "watch_film",
            start=a,
            end=b,
            fps=2,
            width=128,
            audio=True,
            reason="Check both defenders",
        )
        assert media
        answer = [
            "read",
            "guard1",
            play["cues"]["q_at"],
            None,
            "B",
            None,
            {"topic": "guard_response", "phase": play["id"], "joint": "yes", "close_any": "no"},
            [view["id"]],
            "PRIVATE defender observation.",
        ]
        tool("save_record", edits=json.dumps([answer]))
        return
    if start == end:
        prior, _ = tool("read_record", kind="story", id="adjustA")
        row = prior["rows"][0]
        row[-1] = "Updated after the short replay."
        metadata, _ = tool(
            "watch_film",
            start=2.6,
            end=3.1,
            fps=4,
            audio=True,
            width=80,
            crop=[40, 16, 80, 40],
            reason="Check receiver",
        )
        row[7].append(metadata["id"])
        tool("save_record", edits=json.dumps([row]), summary="Found the receiver.")
        return
    stop = 1.5 if start == 0.5 else end
    meta, items = tool("watch_film", start=start, end=stop, fps=3, width=128, audio=True)
    assert len(items) == 1 + 3 * (stop - start)
    assert all(
        x["type"] == "inputImage"
        and base64.b64decode(x["imageUrl"].split(",")[1])[:2] == b"\xff\xd8"
        for x in items[:-1]
    )
    with wave.open(io.BytesIO(base64.b64decode(items[-1]["audioUrl"].split(",")[1]))) as wav:
        assert wav.getframerate() == 24000
        assert abs(wav.getnframes() / 24000 - (stop - start)) < 0.01
    view = meta["id"]
    changes = []

    def add(kind, key, t, side, actor, fields, until=None, views=None):
        changes.append(
            [kind, key, t, until, side, actor, fields, views or [view], "PRIVATE evidence."]
        )

    add("clock", "clock" + view, start, None, None, {"state": "running"}, stop)
    add("control", "bl" + view, start, None, None, {"state": "neither"}, stop)
    add("possession", "pq" + view, start, "A", None, {"state": "held"}, stop)
    if start == 0.5:
        add("person", "p", 0.7, "A", None, {"number": "03", "confidence": "medium"})
        add("person", "q", 0.8, "A", None, {"number": "08"})
        add("person", "k", 0.8, "B", None, {"number": None})
        add("shift", "sp", 0.5, "A", "p", {"position": "chaser"}, stop)
        tool("save_record", edits=json.dumps(changes), through=stop, summary="Return clue for #03")
        # Simulate losing the whole transport between two saves in one chapter.
        sys.exit(17)
    assert context["roster"] and context["roster"][0][6]["number"] == "03"
    if start == 1.5:
        assert context["summary"] == "Return clue for #03"
        before, _ = tool("read_record", kind="shift", id="sp")
        assert len(before["rows"]) == 1
        add("shift", "sp", 0.5, "A", "p", {"position": "chaser"}, stop, ["v1", view])
        add(
            "break",
            "b1",
            1.55,
            "A",
            "p",
            {
                "opportunity": "clear",
                "choice": "pass",
                "back": 2,
                "on_back": 1,
                "loaded_back": 1,
                "other_threats": 1,
                "runners": 2,
                "beaters": 1,
                "bring": 1,
                "throw": 0,
            },
        )
        add("break", "b2", 1.62, "A", "p", {"opportunity": "clear", "choice": "decline"})
        add("break", "b3", 1.65, "A", "p", {"opportunity": "clear", "choice": None})
        add(
            "pass",
            "pa",
            1.7,
            "A",
            "p",
            {
                "outcome": "complete",
                "behind": "yes",
                "distance": [3, 5, 7],
                "target": "q",
                "receiver": "q",
            },
        )
        add(
            "reception",
            "rec",
            1.84,
            "A",
            "q",
            {"close": "no", "loaded_threat": "no", "took_space": "no"},
        )
        add(
            "reception",
            "unc",
            1.95,
            "A",
            "q",
            {"close": None, "loaded_threat": "no", "took_space": None},
        )
        add("decision", "dec", 1.7, "A", "p", {"chance": "medium", "risk": "low", "action": "pa"})
    else:
        assert start == 2.5 and stop == 4.5
        add("shift", "sp", 0.5, "A", "p", {"position": "chaser"}, stop, ["v1", "v2", view])
        add("shift", "sq", 0.8, "A", "q", {"position": "keeper"}, stop, ["v1", view])
        add("shift", "sk", 0.8, "B", "k", {"position": "beater"}, stop, ["v1", view])
        add(
            "half",
            "h",
            2.5,
            "A",
            None,
            {
                "pressure_code": "111111",
                "b_at": 2.8,
                "q_at": 3.2,
                "beater_reply": "step",
                "reply_at": 2.9,
                "phase_end": "goal",
                "b_risk": "yes",
                "b_loss": "no",
                "c_risk": "no",
                "c_loss": None,
            },
            stop,
        )
        add(
            "shape",
            "shape1",
            2.6,
            "A",
            None,
            {
                "stage": "setup",
                "phase": "h",
                "near": 2,
                "defense": "stack",
                "offense": "kite",
                "protect": 1,
                "job1": "escort",
                "job2": "carrier",
            },
        )
        add("availability", "free", 2.6, "A", "p", {"state": "off_ball", "phase": "h"}, 3.6)
        add("cut", "cut1", 2.8, "A", "p", {"phase": "h"})
        add("beat", "beat1", 2.9, "B", "k", {"outcome": "miss", "target": "q", "distance": None})
        add(
            "shot",
            "score",
            3.8,
            "A",
            "p",
            {
                "outcome": "goal",
                "distance": [2, 3, 4],
                "assist": "q",
                "defender": "k",
                "confidence": "high",
                "start_bounds": [3.7, 3.8, 4],
            },
        )
        add("scoreboard", "board", 4.1, None, None, {"score": [10, 0], "final": True})
        add(
            "story",
            "adjustA",
            3.8,
            "A",
            None,
            {"topic": "lane", "action": "score", "counter": "pa"},
        )
        add("story", "adjustB", 2.9, "B", None, {"topic": "help", "action": "beat1"})
        for topic in [
            "participation",
            "clock",
            "cut",
            "half",
            "goals",
            "shape",
            "decision",
            "break",
        ]:
            add(
                "coverage",
                "scope_" + topic,
                0.5,
                None,
                None,
                {"topic": topic, "extent": "tracked"},
                stop,
                ["v1", "v2", view],
            )
    tool("save_record", edits=json.dumps(changes), through=stop, summary="Checked the return.")


mode = sys.argv[1]
for line in sys.stdin:
    request = json.loads(line)
    if "id" not in request:
        continue
    method = request["method"]
    data = request["params"]
    reply = {}
    if method == "account/read":
        reply = {"account": {"type": "apiKey" if mode == "api" else "chatgpt"}}
    if method == "account/rateLimits/read":
        reply = {"rateLimits": {"primary": {"usedPercent": 100 if mode == "limit" else 20}}}
    if method == "thread/start":
        assert [s["name"] for s in data["dynamicTools"]] == [
            "watch_film",
            "read_record",
            "save_record",
        ]
        assert data["model"] == "gpt-6.3-astra" and data["allowProviderModelFallback"] is False
        assert data["sandbox"] == "read-only" and data["serviceTier"] == "default"
        reply = {
            "thread": {"id": "demo"},
            "model": data["model"] if mode != "fallback" else "other",
            "modelProvider": "openai",
            "serviceTier": "default" if mode != "tier" else "priority",
        }
    if method == "turn/start":
        assert mode in ("fixture", "example")
        reply = {"turn": {"id": "t"}}
    send({"id": request["id"], "result": reply})
    if method == "turn/start":
        session(data)
        send({"method": "turn/completed", "params": {"turn": {"id": "t", "status": "completed"}}})
