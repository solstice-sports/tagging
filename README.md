# Solstice Tagging

Turn a game recording into a coaching report, clips and stats you can trace back to the play. One Astra analyst in Codex watches both teams. Save the game and ask a different question next week. Only observations missing from the record need another look at the film.

**[Give a game to Codex](docs/coach-prompts.md)** · [Tag a tournament](docs/tournaments.md) · [Commands](START-HERE.md) · [Add a sport](docs/add-a-sport.md) · [How we measured accuracy](docs/before-after.md)

## Test it for yourself

Use Python 3.10 or newer on macOS or Linux. [Download the source ZIP](https://github.com/solstice-sports/tagging/releases/download/v1.0.0rc5/solstice-tagging-1.0.0rc5.zip) and open the extracted folder, or clone the same release.

```sh
git clone --depth 1 --branch v1.0.0rc5 https://github.com/solstice-sports/tagging.git
cd tagging
```

Run this from the folder that contains `START-HERE.md`. This example needs only Python. Each save needs a new file name.

```sh
python3 -m tagging demo --save work/hockey.solstice
```

At 0:02 the defender appeared to block the shot. A correction credits the goalie with a save. The kit recalculates both sides from the same play.

| Invented hockey game | First call | Corrected |
|---|---:|---:|
| Team A attempts on target | 2 of 3 | 3 of 3 |
| Team B saves | 1 | 2 |
| Unclear attempts | 1 | 1 |

See both calls for shot `b`. Then find the plays behind the percentage, including the unclear shot `d`.

```sh
python3 -m tagging trace work/hockey.solstice b
python3 -m tagging explain work/hockey.solstice team.A onTargetShare --replays
```

## Analyze your own game

Use a recording you have permission to analyze. Film analysis needs FFmpeg with ffprobe and the Codex CLI signed into ChatGPT with Astra access. Supported links also need yt-dlp. The kit sends selected pictures, sound and context to Codex. It uses your subscription. It has no API fallback. [See what stays private](SECURITY.md).

1. Copy the [coach prompt](docs/coach-prompts.md) and fill in the recording, teams and sport.
2. Check the time and usage estimate. Save progress in a separate folder for each game.
3. Open `results/coaching.md`. Keep `private-game.solstice` for follow-up questions and the original film for replays. [Import stats](START-HERE.md#5-import-to-solstice) with `tagged-run.json` only if you have a matching destination in Solstice. Uploads are optional and manual.

| Sport | What you can ask | Evidence so far |
|---|---|---|
| [Quadball](BRIEF.md) | Did the attack use the space the beaters opened? | Historical reference matches for selected stats |
| [Soccer](sports/soccer/BRIEF.md) | Which shots forced a save? | Recalculated saved observations |
| [Ultimate](sports/ultimate/BRIEF.md) | Which turnovers led to breaks? | Recalculated saved observations |
| [Hockey](sports/hockey/BRIEF.md) | How often was the goalie screened? | Invented example |
| [Volleyball](sports/volleyball/BRIEF.md) | Who shared the block? | Invented example |

Results are model generated. [Historical comparisons](history.json) apply to the named stats and samples. Recalculating a game tests the software. It cannot establish how accurately the analyst saw that game.

## Feedback

Ask Astra to [send a bug or suggestion](docs/coach-prompts.md#send-feedback) to the maintainer. No account or public issue needed. Nothing is sent automatically.

## Source and licence

This kit is source-available under [PolyForm Noncommercial 1.0.0 with an additional permission](LICENSE). Teams, clubs, leagues and tournament organizers can analyze games they play in or run without charging for analysis or access to the results. Paid analysis or offering a service requires a [commercial licence](https://solsticeapp.ca/tagging/).

[Contribute](CONTRIBUTING.md) · [Cite the project](CITATION.cff) · Hand tagging by Quadball Reference
