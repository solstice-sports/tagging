# Contribute to Solstice Tagging

Start with a coaching question or a play the kit counted incorrectly. Use invented evidence that someone else can run. Read the [licence and team permission](LICENSE) before you copy or change the kit.

## Run the checks

Work in the top folder of a clone or extracted ZIP. Use Python 3.10 or newer on macOS or Linux. There is no Python package to install. With only Python you can try the [invented examples](docs/add-a-sport.md).

```sh
python3 -m tagging demo
python3 -m tagging sports --check
python3 -m tagging sports examples/table-tennis --check
```

Install FFmpeg with ffprobe to run the offline suite. It uses generated recordings and a scripted analyst. You need no Codex login, API key, game data or Solstice checkout.

```sh
sh tools/run_tests.sh --no-gate
```

Set `PY` to select a Python interpreter. The complete check also needs [uv](https://docs.astral.sh/uv/) to run the size check. The first run downloads the tokenizer and its encoding. Use the same tools as CI.

```sh
sh tools/run_tests.sh
uvx ruff@0.17.6 check .
uvx ruff@0.17.6 format --check .
```

To check film preparation, restart, corrections, clips, export and restoration for all five built-in sports, choose a new folder.

```sh
python3 -B tests/walk_sports.py work/first-walk
```

The walkthrough uses generated video. Never submit its results as real stats.

## Make one change

* For a [new sport](docs/add-a-sport.md), start in `work/` with a definition and example. Test an unclear play, a correction and a choice the player declined. Add Python only if the common event counts cannot answer the question.
* For a calculation, save the observations that reproduce the problem. Test the plays that count, the eligible plays and the unknowns. A new formula should work without another film pass.
* For a journal or export change, check the private and shared files separately. Confirm that restoring the private game reproduces the same stats. Keep the existing meanings of saved fields or version the change.

## Send the change

Describe the question, what changed and how to reproduce it. Include the checks you ran. Say whether you used invented plays, recalculated previous observations or watched new film. Use only invented examples in the pull request. Follow [the privacy guide](SECURITY.md) for sensitive reports.

The maintainer approves the exact file list and limits in `tools/gate_repo.py`. Run `uv run --script tools/gate_repo.py --measure` to see the token counts. If you propose a new file, name it in your pull request and use `--no-gate` for the offline suite while the maintainer reviews it. Simplify oversized code in place. Keep sample games, keys, recordings and credentials out of Git.
