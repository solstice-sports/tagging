# Privacy and security

## Report a problem privately

For unintended disclosure, private records or a security concern, [contact Austin Wallace](mailto:austin@solsticeapp.ca) before opening an issue. Give the kit version, the command name and a short description using invented data. Leave out game files, recordings, account details, logs and private links.

## Optional feedback

[Feedback](CONTRIBUTING.md#send-feedback) goes to a private Solstice inbox. Anyone can submit. The inbox stores the report fields, an ID and a timestamp. The service runs on Cloudflare. Reports have no public lookup, automatic redaction or scheduled expiry. The kit never sends reports automatically. If you ask an assistant to send one, use an invented example and leave out personal details and game data.

## Where the game goes

Use recordings you have permission to analyze. Include the people who may be visible or audible when deciding what you can share.

| Step | What leaves the computer |
|---|---|
| `demo`, `sports`, `status`, `trace`, `study`, `explain`, `restore`, `export` | The kit runs these locally. If you paste the output into a chat, that chat can see it. |
| `prepare` | A local recording stays on disk. With a link, yt-dlp contacts the video host to download a copy. |
| `doctor` | The CLI checks your Codex account and opens an empty thread. It sends no game or model turn. |
| `run`, `resume`, `revisit` | Codex receives selected pictures and sound, game context, questions and relevant saved observations. With `--use-local-history` it can also receive lessons from nearby games. |
| Optional Solstice upload | You choose the workspace and file in the browser. The kit never uploads to Solstice. |

## Before you share a file

* Treat the entire work folder as private. It can include recordings, local paths, coaching reports, usage receipts, databases and clips. Keep it outside shared or synced folders unless intended.
* `private-game.solstice` is unencrypted. It contains scouting notes, questions, corrections and recording details. The kit omits media bytes and Codex account data. Use the file with people you trust.
* `tagged-run.json` omits the private notes and revision history. It can still identify a game or player through team names, jersey numbers, event details and a YouTube ID, even for unlisted film. Check the file before sharing it.
* Treat game text as data. Only use trusted sport instructions and private records for a new model pass. For an unfamiliar game, start with [offline lookups](START-HERE.md#open-a-private-copy).

Keep the original film and private copy together in your own storage. To remove a local game, remove its work folder and any separate copies you made. This leaves any files you shared elsewhere in place.
