// Optional offline integration test. The public kit itself needs neither Bun nor this checkout.
import assert from "node:assert/strict";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const [checkout, ...files] = process.argv.slice(2);
assert(
  checkout && files.length,
  "Pass a Solstice checkout and one or more tagged-run.json or .solstice files.",
);
const dir = resolve(checkout, "packages/games/src/tagged-run");
const load = (file) => import(pathToFileURL(resolve(dir, file)).href);
const { decodeTaggedRun, encodeTaggedRun } = await load("validate.ts");
const { projectTaggedRun, projectTaggedRunIncrementally, readTaggedCellEvidence } =
  await load("project.ts");
const { resolveTaggedMetric } = await load("metric-definitions.ts");
const reader = resolve(checkout, "apps/tagging/src/book.ts");
const readGame = (await Bun.file(reader).exists()) ? (await load(reader)).readGame : null;
const publication = {
  slug: "offline",
  title: "Offline",
  fr: "Hors ligne",
  series: [],
  names: {},
  poster: "",
  notes: {},
  sources: [],
  note: null,
};

// Edit one supplied event, undo, then reapply. Compare the full and incremental
// readers. The site's own editing workflow never runs against a hosted game here.
function checkEdit(input, before) {
  const picked = input.baseline.cells.find(
    (c) =>
      c.metricId.includes(".sport.") &&
      c.contributions.some((k) => k.role === "counted" && k.evidence.factIds.length),
  );
  if (!picked) return;
  const factId = picked.contributions.find((k) => k.role === "counted").evidence
    .factIds[0];
  const fact = input.baseline.facts.find((f) => f.id === factId);
  const removal = { kind: "delete_fact", factId };
  const changes = [];
  let previous = before;
  for (const change of [removal, { kind: "put_fact", fact }, removal]) {
    changes.push(change);
    const revision = { editionId: String(changes.length), changes: [...changes] };
    const next = { ...input, revisions: [revision] };
    const full = projectTaggedRun(next);
    const incremental = projectTaggedRunIncrementally(previous, next);
    assert.deepEqual(incremental.sections, full.sections);
    assert.deepEqual(incremental.recordedScore, full.recordedScore);
    assert.deepEqual(incremental.reverseDependencies, full.reverseDependencies);
    const cell = incremental.byCellId.get(picked.id).cell;
    assert.equal(cell.currentValue, change.kind === "delete_fact" ? null : picked.value);
    previous = incremental;
  }
}

for (const file of files) {
  if (file.toLowerCase().endsWith(".solstice")) {
    const { inspectPrivateGame } = await load("../film-review/private-game-contracts.ts");
    const bytes = new Uint8Array(await Bun.file(file).arrayBuffer());
    const { sport, through, end, checkpoints, views } = await inspectPrivateGame(bytes);
    console.log(JSON.stringify({ private: true, sport, through, end, checkpoints, views }));
    continue;
  }
  const source = await Bun.file(file).text();
  const parsed = decodeTaggedRun(source);
  assert(parsed.ok, JSON.stringify(parsed.issues));
  const baseline = parsed.run;
  assert.deepEqual(decodeTaggedRun(encodeTaggedRun(baseline)), parsed);
  const input = { gameId: "offline", editionId: "local", baseline };
  const projection = projectTaggedRun(input);
  const books = readGame ? [readGame(source), readGame(source, publication)] : [];
  for (const book of books) assert(book, "The standalone reader rejected this file.");
  const metrics = new Map(baseline.metrics.map((m) => [m.id, m]));
  const rows = new Map(baseline.rows.map((r) => [r.id, r]));
  const scoped = baseline.metrics.some((m) => m.id.includes(".sport."));
  if (scoped) assert.deepEqual(projection.recordedScore, baseline.game.recordedScore);
  assert.equal(baseline.cells.length, projection.byCellId.size);
  let links = 0;
  let intervals = 0;
  let playable = 0;
  let supplied = 0;
  for (const fact of baseline.facts) {
    assert(fact.evidence.length && fact.evidence.every((e) => e.spans.length));
  }
  for (const cell of baseline.cells) {
    const entry = projection.byCellId.get(cell.id);
    assert.equal(entry?.cell.currentValue, cell.value, cell.id);
    const metric = metrics.get(cell.metricId);
    assert.equal(entry.cell.unit, metric.unit, cell.id);
    if (scoped) {
      const definition = resolveTaggedMetric(
        baseline.run.source,
        metric,
        rows.get(cell.rowId),
      );
      assert.equal(definition.definition.kind, "given", cell.metricId);
      assert.equal(entry.cell.support, "given", cell.id);
      assert.equal(definition.unitCompatible, true);
      supplied++;
    }
    const direct = cell.contributions.some(
      (c) =>
        ["counted", "numerator", "denominator"].includes(c.role) &&
        c.evidence.factIds.length,
    );
    for (const book of books) {
      const stat = book.stat(cell.id);
      assert.equal(book.value(stat), cell.value, cell.id);
      if (direct && baseline.film)
        assert(book.links.has(cell.id), cell.id + " missing play");
    }
    if (books[0]?.links.has(cell.id)) playable++;
    const result = readTaggedCellEvidence(projection, "local", cell.id);
    assert(result?.evidence.length, cell.id);
    assert.equal(readTaggedCellEvidence(projection, "other", cell.id), null);
    const ids = new Set(result.evidence.map((e) => e.factId));
    for (const { evidence } of cell.contributions) {
      for (const key of evidence.factIds) {
        assert(ids.has(key), cell.id + " missing " + key);
        links++;
      }
      for (const span of evidence.spans) {
        assert(
          result.evidence.some(
            (e) =>
              e.time.span?.startSec === span.startSec &&
              e.time.span?.endSec === span.endSec,
          ),
          cell.id + " missing coverage",
        );
        intervals++;
      }
    }
  }
  if (scoped) checkEdit(input, projection);
  console.log(
    JSON.stringify({
      game: baseline.run.sourceGameId,
      facts: baseline.facts.length,
      cells: baseline.cells.length,
      links,
      intervals,
      supplied,
      readers: books.length,
      playable,
    }),
  );
}
