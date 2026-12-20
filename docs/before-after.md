# One analyst for both teams

**The first Astra pass used about one seventh of the earlier Codex work.** On two familiar broadcasts it also returned coaching observations, while matching every graded goal and every player total within two minutes. The old workflow still found two more shifts and five more non-scoring attempts.

## What changed

The old approach worked because short clips let an AI session concentrate on a handful of players. We could use different models for their different strengths. We also ran many separate sessions of a single model, giving each one team in one clip. Comparing their notes caught missed substitutions and kept the lineups consistent.

GPT-6.3 Astra can follow movement and listen to the original sound while working on the same play. The kit gives it timed pictures, audio and tools to zoom or go back. It can follow a pass, wait for the ruling and revisit a jersey in the same investigation.

| Before | With Astra |
|---|---|
| Split the recording into short clips. Combine the separate reports for each team and resolve disagreements. | Give one analyst the recording, sound and an editable record for both teams. Each new session picks up that record. |
| Decide in advance which passes, images and roles each stage needs. | Let the analyst decide when motion, a crop, an earlier possession or the next angle would change the call. |
| Carry team decisions through multiple merges. | Keep stable people, events and evidence in one place. Calculate time and rates from those records. |

**Codex work across both broadcasts** · Standard credit equivalents, including interrupted attempts

```text
Earlier workflow  ████████████████████████████████████  18,771
Astra first pass  █████                                  2,603
With extra pass   ███████                                3,424
```

| Per broadcast | Earlier workflow | Astra first pass | Including extra pass |
|---|---:|---:|---:|
| Estimated share of one measured Codex week | 14.2–15.6% | 1.9–2.2% | 2.5–2.9% |
| Observed running time | 25–30 h | 5 h 47–55 min | 6 h 17–27 min |
| Additional AGY sessions | 8–10 | 0 | 0 |

The historical December jobs also included coordination outside the measured sessions. Their elapsed time was 80–85 hours, including roughly 55 hours in long holds. Running time counts simultaneous sessions once. Astra time includes waits. All six experimental readings experienced interruptions. These figures use different clock conventions and cannot guarantee delivery time.

## Where the comparison holds

We used the strongest completed December workflow we could compare on the **same two films and intervals**, including its full follow-ups. We kept the first Astra run that combined stats and tactics for each game. The last column adds a separate model pass on those same drafts. No selection by best Astra score.

| Matched to hand tags | Earlier workflow | Astra first pass | Including extra pass |
|---|---:|---:|---:|
| Player totals within two minutes | 71/71 | 71/71 | 71/71 |
| Graded goals | 43/43 | 43/43 | 43/43 |
| Named scorers | 42/42 | 42/42 | 42/42 |
| Named assists | 13/13 | 13/13 | 13/13 |
| Additional assist claims | 3 | 16 | 16 |
| Shifts | 169/169 | 167/169 | 167/169 |
| Substitution boundaries | 109/238 | 117/238 | 117/238 |
| On-pitch disagreement in player-seconds | 911 | 830 | 835 |
| Turnovers | 17/26 | 22/26 | 22/26 |
| Additional turnover claims | 9 | 13 | 12 |
| Non-scoring attempts | 27/33 | 22/33 | 25/33 |
| Bludger control at graded instants | 10/27 | 12/27 | 12/27 |

The extra pass recovered three non-scoring matches and left substitution matches unchanged. Astra also left 15–19% of live time without a single possession team, often because it tracked a loose ball explicitly. The earlier figure was below 1%. Team possession time depends on that convention.

**One play shows the limits of a perfect count.** The final’s grading window ended at 38:05 with the score tied. The winning shot came less than a second later. Astra recorded it. A subsequent graphic credited the earlier carrier. Whether the play happened, whether it was graded and who scored are three separate questions.

A reference match measures agreement. The hand record can omit credits, differ on substitutions and classify a denied attempt as another kind of play. In one selected excerpt prior rulings expanded the set of non-scoring attempts from five to eight. An extra claim needs evidence either way. These two development broadcasts cannot establish accuracy on a new league, camera or ruleset.

## The portable kit on a new game

On a separate 42-minute, 32-second sideline recording, revision `65c6ab01` used 11,277 pictures in five chapters. The external spending monitor interrupted the first attempt 15 seconds into the recording. The analyst resumed from the last save and reached the final ruling. The six attempts took 3 hours 13 minutes of analyst time and an estimated 2.47% of one Pro Max week, including the interruption. This excludes setup, later questions and analysis outside the kit.

The first export counted five flag pulls as awards even though the notes described four resets and one award. It also mixed missed flag reaches with denied scoring attempts, included a bludger loss among quaffle turnovers and put hoop counts in the final points field. Recalculating the same record fixed those totals. The local Solstice reader retained the revised values and their evidence. No independent hand record was used on this game. We have yet to measure a fresh full game with all the revised instructions.

### Which questions justified another look?

Two short replays on that game took a further 19 minutes and an estimated 0.34% of the week together. One checked 36 scouting leads. Two tackles at the same time involved different balls, and one observation pointed to the wrong tackle. The other followed teammates on all 25 fast breaks identified across both teams. Eight runner counts changed. We can inspect those plays individually. We have no independent count to say how many revisions were correct.

On another recording, two fresh reads of the same 12 minutes found the same six goals. They credited two of them to different numbers on the same keeper. They agreed about beater pressure in eight of ten matched settled phases, chaser pressure in nine, and coordination in three. Four disagreements came down to whether the attack tried to use an opening before cover returned. That is why the brief now asks when the second unit committed and when cover arrived.

### What did the defense actually face?

In 24 attacks from a different game, two independent readings saw the same pictures. They agreed on whether both units threatened in 19 attacks. They agreed on shared pressure in 16. In ten both saw pressure on the same matchup at the same time, in six both ruled it out, in two they differed and in six at least one couldn't tell. In eight of the ten positive cases, they placed both actions within two seconds of each other.

The stricter question was harder. Did one unit remove cover and the other try to use the opening in time? The step-by-step readings agreed in only nine attacks, compared with 13 when asked directly. Only one of those nine agreements was a yes. Keep the shared threat, the change in cover and the decision separate. A defense can hold up under coordinated pressure. These are repeat readings of selected attacks. We have no independent tactical labels to measure accuracy.

## The Bitter Lesson here

The expensive part was repeatedly reconstructing the same game from fragments. A single analyst can notice that the player returning now resolves a question from ten minutes ago, or that two simultaneous throws opened unrelated lanes. That lets the sport-specific workflow shrink. Keep the recording, evidence, corrections and arithmetic dependable. Let a stronger model decide which detail deserves the next look.

This is evidence for that design choice. The experiment changed the model and the workflow together, so it cannot isolate how much each contributed.

## Reading the numbers

* [Six paired measurements](paired.csv) use film seconds 315.8–1842.84 and 1971.3–2440 in the semifinal, 125.1–1677 and 1810.6–2285 in the final. The denominator excludes ungraded time. Hand tagging by Quadball Reference.
* A different November showcase already delivered 35/35 player totals and 87/87 shifts in about eight hours on 36 minutes under its own grading. Its participants, scope and usage meter differed. The December time comparison adds no claim of a fivefold speedup over that run.
* The December 12, 2026 study weighted one million fresh, cached and output tokens at 200, 10 and 1,000 Standard equivalents for Astra, and 50, 2.5 and 250 for the earlier Codex work. Reasoning was included in output. These weights describe the historical experiment. Approximate weekly percentages use 630 equivalents per point from one shared Pro Max meter. No other provider’s weekly share could be isolated. No dollar cost is implied.
* [Historical measures and dated lessons](../history.json) distinguish what was measured from what an analyst should investigate.
