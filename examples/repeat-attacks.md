## How early was the defense ready again?

Ask each question separately on the same saved game. Keep the notes and local recording. Use `revisit work/match --new-reads` for new observations and `explain` to find earlier ones.

### Find distinct attacks

Watch every settled setup, including those originally marked no or unclear. Use the full start and end of the phase. Check the other attacks for a settled defense before or after those boundaries. Include failures. A beater and a quaffle player must pose live threats to the same lane, hoop or defender. Another throw during an uninterrupted threat is still one exchange. A fresh threat after a break in pressure, a reset or a change of target can start a second exchange.

Save a `read` with topic `guard_response` on the defending side for each credible exchange. Anchor to the first instant both threats are live. Link the original setup with `phase` or the enclosing attack with `parent` if the setup was missing. Leave unsupported links absent. Record `joint` as yes or null, the lane, what each defender did and what the camera hid. Record the first two seconds on either side, separating movement from throws. Cite the new views.

For each interval checked, save a separate `read` with topic `guard_scope` and `sweep` complete, partial or unclear, including intervals with no exchange. Use the attacking side and link the interval. Keep changes of possession distinct. Disclose gaps, transitions and any parts of the game left outside the search.

### Follow the next attack

Use `read_record` with `kind=read` and topic `guard_response`, paging through both teams. Group confirmed exchanges by setup and sort by film time. Inspect the interval between each consecutive pair in that setup. Check the initial call that there were two separate threats. If so, did both defending beaters regain stable cover facing play for one second before the next attack? Look for a counterexample where the defense recovered and was still beaten.

Add a `read` with topic `second_wave` on the defending side at the second threat. Keep both IDs, the first in `parent` and the next in `action`, plus `phase` for the setup. Record `distinct` and `reset` as yes, no or null, and `reset_at` in film seconds when visible. If the pair is actually one attack leave reset null. Give a short observation and cite the new views. Separate disagreement about how many attacks occurred from uncertainty about the recovery.

To count pairs later, save this JSON and use it with `study`. For another analyst's repeat of the same question, select the desired attempt before counting. For three attacks in one setup there are two consecutive pairs.

```json
{
  "resetBeforeNext": {
    "label": "Both defending beaters set before the next attack",
    "event": "read.second_wave",
    "where": {"distinct": "yes"},
    "share": {"reset": "yes"}
  }
}
```
