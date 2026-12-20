# Add a sport

Start with one decision a coach would change. Describe the plays worth watching, include the times the team declined the option, then decide which parts can be counted.

For example, the server might have had no third-ball attack because a return stayed low. A serve and a return establish two events. A separate reading of the return and the server’s movement answers the tactical question. That reading can be unclear even with both events recorded.

## First ten minutes

Use Python 3.10 or later. From the kit directory, copy the table-tennis example outside the code and try it. Choose a new folder for your copy.

```sh
mkdir -p work
cp -R examples/table-tennis work/my-sport
python3 -m tagging sports work/my-sport --check
python3 -m tagging sports work/my-sport --fields
python3 -m tagging sports work/my-sport
```

The first result has two serves for A and one return for B. The third-ball judgment changes from unclear to denied after a correction. Both serve totals stay the same. These commands use invented observations in a temporary folder. They need no film, model, login or network.

Edit [sport.json](../examples/table-tennis/sport.json) in your copy. Choose a new `id`, an unambiguous unit for the final score and the questions for the observer. Adjust [example.json](../examples/table-tennis/example.json) to use the new events. Run the check after each change. The two files can live anywhere. A single JSON file with a `brief` works without an example for actual film.

When ready, follow [the run guide](../START-HERE.md). Pass the folder or file to `prepare`.

```sh
python3 -m tagging prepare work/first-game "/path/to/recording.mp4" \
  --sport work/my-sport --a "Maple" --b "Birch"
```

Preparation checks the recording locally. Only `run`, `resume` and `revisit` ask a model to watch film. The game stores the exact vocabulary and instructions used. A template edit affects the next game. Keep the code version alongside the game for reproducible calculations.

## What belongs in the definition

| Setting | Meaning |
|---|---|
| `id`, `version` | Use a short lowercase ID starting with a letter. Version 1 is the definition format. |
| `score_unit` | The unit for a confirmed final, such as games, sets or goals. Intermediate boards and tiebreaks can have different units. |
| `brief` | What to follow, what counts once, which views matter, how to treat a replay, and what ambiguity looks like. A sibling `BRIEF.md` can replace the inline text when the file is named `sport.json`. |
| `events` | Each event gets a short code and a readable label. Use `span: true` for an interval and `judgment: true` for an interpretation. |
| `actor`, `roles` | The primary actor belongs to the row’s side. Additional roles take `same`, `other` or `either`. The same role has one meaning across a sport. Add a role to `multiple` if it can credit a list of players. |
| `outcomes` | Codes for mutually exclusive outcomes. If declared, the observer supplies the outcome or null. Each outcome gets its share of known cases. |
| `fields` | Details you might want to filter later. Each takes a list of allowed codes, `number` or `boolean`. Missing values remain unknown. |
| `counts` | Optional shortcuts for useful counts. One named event, optional exact conditions in `where`, an optional credit role and a readable label. |

A count checks all its conditions. A known mismatch rules it out. A missing detail that could change the result stays unresolved. `credit` chooses who gets credit. Include the condition that makes the credit valid, such as a saved shot. An opposing role awards the opposing team even if the player is unidentified. One double block earns one team block and two individual credits. See [volleyball](../sports/volleyball/sport.json).

Choose familiar names for events and use units in numeric field names. Reserve separate fields for estimates and their resolution. Avoid asking the observer to fill an entire lineup when the footage only supports a few substitutions.

## How the observations work

The common [recording guide](../sports/RECORD.md) explains the nine columns. A single row might look like this.

```json
["serve","s1",1,null,"A","a",{"receiver":"b","length":"long","outcome":"ace"},["v1"],"Untouched long serve."]
```

The ID `s1` stays with this play after a correction. The player IDs `a` and `b` need person rows. The view `v1` must come from the actual film tool during a live run. The example checker provides an invented `v1` for its own rows only.

Use `action` for an observation about another play and `phase` for a containing interval. More than one relationship can be recorded in `links`, for example `[{"relation":"rebound_of","id":"s1"}]`. A repeated camera angle is evidence for the same play. A play with two perspectives can keep both source rows. Use explicit links and a sport calculation to reconcile them.

Write notes freely in the private record. Keep identifiers and declared codes suitable for sharing. Only the structured export belongs in a Solstice import. The record, report, study output and notes stay local.

### What to test before spending film usage

* A normal play, a visible failure, an unreadable outcome and an unknown player.
* A real absence under tracked coverage and a gap where absence is unknowable.
* A correction that changes one answer and leaves a neighboring answer alone.
* A disputed or interim board that cannot settle the final.
* A choice that did not lead to a shot, pass or score.

Each example step contains rows and expected results by subject. Use the same row ID to correct it, or `remove` with the old ID and a new ID when reclassifying. A numeric expectation checks the value. An object can also check `counted`, `numerator`, `denominator`, `unknown`, `context` or `exhaustive`. The checker saves and reopens each step, calculates the numbers, builds the local report and checks the portable file. It does not test recognition accuracy.

## Ask new questions later

Use a separate JSON file for an extra count over fields already observed. See [soccer](../examples/soccer-counts.json) and [quadball](../examples/quadball-counts.json). On a prepared soccer game, try the following.

```sh
python3 -m tagging sports soccer --fields
python3 -m tagging study work/match examples/soccer-counts.json
python3 -m tagging explain work/match team.A fromCorners --counts examples/soccer-counts.json
```

Both commands read the private journal and print JSON. They leave the regular export alone. The evidence distinguishes successful plays, denominator opportunities, unknown calls, contextual plays and coverage intervals. A supported zero can point to coverage or to known exclusions. A ratio without a known denominator has no value.

A missing judgment cannot be recovered by counting adjacent events. A new question about an unseen screen, an unrecorded defender or intent may need a focused revisit and additional Codex usage.

## When a sport needs code

Keep ordinary counts in the definition. For sequencing, unusual scoring, role checks or rates, put a small `EventSport` subclass in `sports/<id>/analysis.py`. Register its module and class in the trusted [sports registry](../sports/__init__.py). Only reviewed in-tree code can be registered. External JSON cannot name a module to run.

[Hockey](../sports/hockey/analysis.py) is a complete small example. The two lines below count a shot as on target if saved or scored, restricted to ordinary game attempts. Null outcomes stay in the evidence and outside the fraction.

```python
game = matches({"stage": "game"})
book.share("onTargetShare", "release", outcome("goal", "saved"), where=game)
```

The [measurement helpers](../tagging/stats.py) group by team and player. Use `count`, `share`, `total` or `duration`. Running time uses the union of intervals and the observed clock. Missing clock sections give bounds. A clockless sport can use events and phases directly. For specialized rates use `per_minute` with the actual eligible exposures. A condition returns true, false or unknown.

For a calculation across plays, pass `using` with one source row per opportunity and `context` mapping those row IDs to supporting row IDs. [Ultimate](../sports/ultimate/points.py) resolves a defensive score once, ends a passing sequence at a possession loss and flags interrupted points. The journal keeps the original readings.

The shared core assumes two opposing sides, a recording timeline and stable observation IDs. A multi-entrant race, detailed set tree or new scoring display may need more modeling. The v1 reader currently treats new sport metrics as supplied values. Use the kit for corrections and repeat the export. The [run guide](../START-HERE.md#5-import-to-solstice) covers destinations and limits.
