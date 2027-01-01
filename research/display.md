# Interpreting sampled display evidence

[The grader](../pilot/display.py) consumes already classified samples for **one isolated watch and one expected presentation**. It has no capture or messaging calls. A positive result establishes that matching pixels appeared within a bounded interval under the stated assumptions. It cannot establish attention, delivery to another device, continuous visibility, checkout accuracy or how many times a platform sent a message.

## Collect an interpretable trace

Use a single monotonic millisecond clock for screenshots, opening, exclusive end and effective cancellation. Signed relative times are fine. Capture a clean blank immediately before opening and a second blank at or after opening before initiating the candidate. Continue sampling through the original end even if the watch is revoked. A predeclared tail helps detect late appearances. For a 5–10 ms target cadence, for example, continue 500 ms beyond end and report actual gaps. The default maximum tolerated gap is 100 ms. Set a smaller threshold before inspecting results when short appearances matter.

Use an isolated region and separate calibration from the scored trace. Verify the expected item, all-in price and visual template independently. Assign one state per strictly increasing timestamp.

| State | Evidence |
|---|---|
| `blank` | Known absence of the candidate in a readable region |
| `exact` | The visible candidate matches all expected fields |
| `wrong` | A recognizable candidate with a verified mismatch |
| `unknown` | Inconclusive pixels, including occlusion, ambiguous animation or failed capture |

A calibration match for an intentionally wrong label still counts as `wrong` against the independent expectation. Identical-looking repeated frames cannot prove a new notification. Never feed the dispatch time as a screen observation. This prototype assumes timestamps locate the sampled frames accurately. If capture latency, clock error or timestamp rounding could cross a boundary, retain that uncertainty separately and exclude the run from definitive timing claims. No screenshots or personal content are required in this report.

## Example with invented samples

```python
from pilot.display import grade

result = grade(
    samples=[(-5, "blank"), (0, "blank"), (12, "exact"), (25, "exact"), (50, "blank")],
    start=0, end=50, revoked=None, eligible=True, max_gap=30,
)
assert result["outcome"] == "hit"
assert result["brackets"] == [{"after": 0, "by": 12, "state": "exact", "last": 25}]
```

The appearance falls within **(0, 12] ms**. Each bracket records the most recent confirmed blank (`after`, null if absent), first positive time (`by`), first positive state and last confirmed positive time in that episode. A confirmed blank separates episodes. Unknown frames leave the lower bound untouched and cannot split an episode. Later wrong pixels still set the incorrect flag.

`eligible` means the offer would qualify during the stated interval. Set it false for a price or availability negative. Model permission separately with `revoked`. Use a time at or before the first frame for no permission throughout, or the actual withdrawal time for a mid-window revocation. If permission was revoked before opening, a run with adequate blank evidence is `quiet`. If the underlying offer changes independently partway through, isolate a single stable segment before grading.

## Outcomes and uncertainty

- A `hit` requires a recent blank baseline, one observed episode, matching content and an entire onset bracket inside the authorized window. A blank at the opening followed by a correct frame strictly before both deadlines qualifies. A first positive at the opening following only a pre-opening blank leaves an early onset possible.
- A first positive strictly before opening is `early`. A blank at or after expiry followed by a candidate is `late`. The analogous sequence after withdrawal is `unauthorized`. An onset bracket straddling a boundary, including a first positive exactly at the exclusive cutoff, is `ambiguous`. Previously observed pixels still present after a cutoff get a visibility flag. Persistence alone cannot establish another delivery.
- A mismatched label or an appearance on a nonqualifying offer is `incorrect`. Separate episodes flag `duplicate`, a repeat appearance that could also result from flicker. Overlapping issues remain in `flags`. Primary outcome priority is unauthorized, incorrect, duplicate, early, late, ambiguous, then hit.
- Without positive frames the result is `miss` for a qualifying authorized opportunity or `quiet` for a negative only if the full sampling criteria hold. Otherwise it is `unknown`. **Sampled nonobservation cannot prove silence between frames.** Keep these outcomes separate from verified receipt counts.
- `coverage` requires a blank last pre-opening frame within the gap limit, observations within the window and at or after its end, observations on both sides of any interior revocation, no unknown frames and no excessive gaps in the trace. Coverage can be false while positive evidence still bounds an appearance. Report coverage alongside outcomes and inspect the flags. `counts` gives total frames, each state count and the number of excessive gaps.

Run `python3 -B -m unittest discover -s tests -p test_display.py` from the project root. The tests include an exhaustive five-frame grid over the four states and boundary, permission and missingness controls. They exercise the grader independently of any device.
