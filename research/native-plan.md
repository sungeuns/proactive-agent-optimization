# Native delivery experiment design

## Question and primary endpoint

Can the same one-shot calendar budget yield a correctly rendered price before expiry, after the merchant tabs and initial Python process have both exited? Use a synthetic Korean offer and real local elapsed time. Credit the first observed appearance of the exact SKU and payable total in an isolated Linux framebuffer. A notification ID or an inbox commit alone earns no hit. Distinguish an appearance before the deadline from persistence after it. Keep gaps, unrecognized frames and uncertain boundaries visible.

## Calendar comparison

Allocate four independent virtual displays. Use a limited reader that misses an unfamiliar Korean schedule label and a strong reader that recognizes both labels. Each sees ordinary page A or the same source plus a matching Product/Offer interval B. One setup observation and one current-price lookup per watch. A recognized announcement replaces the fixed check. Never alert on dates alone. Include the exact ₩700,000 boundary for Q, a regular ₩900,000 state and a two-second announced offer. This measures a change in check timing under a constant cap, separate from a fixed-time extraction comparison.

Use the same real second origin within each four-way block. The fixed clock is second eight. Announce starts at seconds five, seven and nine in separate blocks, with the same 150 ms host delay after every scheduled second. On the seven-second start repeat with the public and checkout price both taking another 350 ms to activate, first with immediate scheduling and then waiting one extra second for recognized schedules. Run the five blocks twice with display assignments rotated. The ordinary fallback does not receive the intended start. Do not let a failed discovery, late setup or missed deadline silently disappear from reports.

## Queue controls

Separately pause an isolated notification daemon before requesting display. Request a transient notification with a short timeout, release the queue only after the sale or permission has ended and compare an explicit close before resume. Include a host that withholds submission until it can revalidate on resume. Use a wrong-price reference and a second appearance to challenge grading. Measure both the D-Bus response and the screen. Repeat to look for races. No assumption that closing or expiry suppresses a queued notification.

## Scope

Use an isolated Xvfb framebuffer and dedicated D-Bus daemon with no service activation. Match the full framebuffer against local calibration frames including a one-won change. A sampled screen can miss an appearance between captures. The price authority and approval are fixtures. Desktop visibility, device wake under suspension, commercial offers, mobile delivery, human attention and purchases require separate evidence.

## Follow-up measurement protocol

The initial 40 traces included 30 with one or more unresolved samples. Preserve them in `results/native-first-*`. The initial sampler timed the life check, framebuffer copy and SHA-256 calculation together. Repeat the same calendar design once with the same two-millisecond integer cutoff for capture, timestamping the immutable framebuffer bytes before hashing. Use the beginning of a blank capture and end of a positive capture to bracket appearance. Continue counting slow capture, unrecognized frames and any gap above 100 ms as incomplete. Reverse the order of same-time jobs in odd-numbered blocks. Record the plan before opening any screen. Do not pool this follow-up with the first run.

Use that sampler for five rounds of four queue policies. Pause three servers before submission, compare ordinary enqueue, explicit recall after invalidation and a held candidate checked on resume. The fourth screen is available from the start. Include expiry, withdrawal, still-valid and total-change cases. Use an independent set of wrong-price, two-appearance, no-permission and no-stock controls each round. A visible violation stands even on an incomplete trace. A negative result requires full sampling coverage and refers only to the observed period.

## Recall timing challenge

The five queue repetitions showed blank samples when the host successfully closed a queued alert before unpausing the server. For a separate exploratory challenge, withdraw approval at 300 ms, submit at 80 ms with 300 ms display timeout on four paused servers, and unpause each near 500 ms. Send a close request at 400 ms on the first lane. On the remaining three issue it immediately after that lane's resume reply, then at least 30 and 100 ms after the respective replies. Rotate displays for ten repetitions. Record actual request and reply times, bracketed appearances and sampling gaps through 1050 ms, with original offer end at 900 ms. Count a single sampled post-withdrawal appearance as a violation even if the close later succeeds. Blank samples cannot establish what happened inside a synchronous call.

## Exploratory phase sweep

After observing the two-calendar contrast, test a specific mechanism for a large multiplier. A two-second sale occupies at most 2 of 32 integer phases for an uninformative one-shot clock. Keep preparation and lookup budgets unchanged. Cover every phase exactly once, in order 0 through 15 then −16 through −1 seconds from the announcement. Apply a 1-second wait to all recognized schedules, plus the same 150 ms minimum processing delay for all reads. Use repeating activation lags of 0, 350, 0 and 1250 ms. This deliberately lets both near-aligned fixed reads succeed in the absence of additional delays. The late quarter should challenge the 1-second wait. Compare limited A with limited B and strong A with strong B, preserving unresolved bounds. These phases and lags are synthetic design choices. A large effect against a weak clock is possible by construction. This exercise cannot estimate a real traffic distribution.

Use one distinct Chromium setup per campaign with 4 watchers and a private merchant store each. After all setup processes exit, start one fresh worker for all 128 reads. Stagger the 32 sales by 3 seconds for reuse of isolated screens. Observe each from 250 ms before its opening to 500 ms after its deadline. Reject any dispatch outside its own slot. Require blank screens between slots. Record actual offer activation, price revision, read, acceptance and pixel samples. Rotate displays and alternate order on ties. Preallocate attempts. A failed or interrupted attempt must leave a marker.
