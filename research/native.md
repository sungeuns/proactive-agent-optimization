# When did the price reach the screen?

[Open the Korean offline viewer](../docs/native.ko.html) · [Study design and amendments](native-plan.md) · [Frame grading](display.md) · [Independent receipt protocol](native-evidence.md)

**Check the sale clock and the delivery queue separately.** Buyers can miss an offer even when the merchant publishes the right dates. An alert accepted on time can also appear for the first time after consent ends. This was a synthetic experiment on isolated Linux displays. There was no physical device, customer, commercial offer or external send.

## A seller change under a constant read cap

An [offline Chromium session](native-pages.md) read the same Korean notice twice. The B page included a matching JSON-LD interval. The runner checked the remaining bytes and the visible text for equality. One reader recognized the displayed label and the other missed it. Each of the four watches got one setup observation and one opportunity to read a live fixture. The personal limit was ₩700,000 for Q delivered. The price changed from ₩900,000 to exactly that amount and back.

A separate interpreter [saved approved checks](../optional/native_worker.py) and exited after the browser closed. A new process loaded SQLite state, waited for the selected second and read the merchant at least 150 ms later. The agent had to commit a valid receipt. The host then submitted the matching Korean template to a private notification server. We observed four independent Xvfb displays in real elapsed time. A hit required one bracketed appearance of the calibrated price inside the actual sale with complete sampling. The price opening used the observed completion of the database update. The exclusive end used the published cutoff even when the restoration transaction ran slightly later.

### Five timing conditions, repeated twice

| Opening | Simulated price delay | Extra wait for recognized dates | Limited A | Limited B | Strong A | Strong B |
|---|---|---|---|---|---|---|
| 5 s | 0 | 0 | 0/2 | 2/2 | 2/2 | 2/2 |
| 7 s | 0 | 0 | 2/2 | 2/2 | 2/2 | 2/2 |
| 9 s | 0 | 0 | 0/2 | 2/2 | 2/2 | 2/2 |
| 7 s | 350 ms | 0 | 2/2 | 0/2 | 0/2 | 0/2 |
| 7 s | 350 ms | 1 s | 2/2 | 2/2 | 2/2 | 2/2 |
| **Total** | | | **6/10** | **8/10** | **8/10** | **8/10** |

The fallback was second eight. All offers ended two seconds after the announced opening. Moving a check gave four gains and two losses for the limited reader. The extra wait rescued the delayed examples but longer waits can [lose short offers](opening-stress.md). The strong reader saw no gain. The examples are equally weighted by design. Different timing and reader populations change the comparison. The treatment includes the agent moving its read in response to information. For the separate fixed-time question, see [markup extraction](markup.md).

The repeated run had 13,376 classified samples with a median 9 ms gap and maximum 25 ms gap. Thirty accepted alerts yielded an exact image, with the first positive sample 5–10 ms after the D-Bus reply and 11–23 ms after the read began. Neither interval establishes the instant of onset. The true onset falls between the last blank and first positive frame. Display order rotated. The follow-up reversed tied jobs in odd blocks. A was always read first during setup.

**Measurement failure retained.** In the [first pass](../results/native-first-calendar.json), 74 samples among 14,096 were unresolved across 30 of 40 watches. One unknown invalidates the primary single-appearance endpoint for that watch unless a known violation already rules it out. B minus A was bounded by −70 to +90 percentage points for the limited reader and −70 to +70 for the strong reader. The timer included hashing. The follow-up timestamped the immutable copy before hashing, retained the two-millisecond integer capture limit, used the early timestamp for blank and late timestamp for visible and repeated all blocks. No unknowns remained. The change in sampling and ordering precludes attributing the difference to one cause. The two runs remain separate. These bounds express missingness, with no population confidence interpretation.

## A 12× effect with a narrow audience

In a separate exploratory run we swept all 32 integer offsets for a single periodic price check around a two-second sale. This deliberately weak baseline can catch at most two phases at the configured processing delay. The on-page schedule was still visible in A. Each reader that recognized the announcement waited one second before spending the same check. Delays of 0, 350, 0 and 1,250 ms repeated eight times. Both fixed checks that could fall in the sale had favorable lags. These are designed examples with no random sampling. The [phase runner](../optional/native_phases.py) closed 32 independent Chromium sessions before one new process read the 128 saved watches. Each group had an independent merchant and four watches.

| Reader | A, visible dates | B, same dates in JSON-LD | B only | A only | Both missed |
|---|---:|---:|---:|---:|---:|
| Misses the label | 2/32 | 24/32 | 22 | 0 | 8 |
| Understands the label | 24/32 | 24/32 | 0 | 0 | 8 |

Every scheduled watch missed the eight latest activations. All 74 alerts had one exact observed appearance. All 128 traces had complete coverage under the rule, with 35,760 samples, a median gap of 9 ms and a maximum gap of 28 ms. Actual reads started 150–160 ms after their due seconds. The first positive sample followed server acceptance by 5–15 ms. The assigned timing pairs were replayed once. They share rendering software, fixture semantics and one machine. The screens were reused in nonoverlapping capture slots from 250 ms before announcement through 500 ms after expiry. Reads outside the slot are logged, and out-of-slot submissions abort the run. Visibility outside the sampled intervals is unknown.

**A deployment needs its own baseline.** At 2/32, even a perfect treatment could give at most 16×. In this specific mixture, if a fraction p of agents can already read the announcement, the expected hit ratio is 24 / (2 + 22p). Reaching 10× requires p at most 1/55, about 1.82%. An even split gives 1.85×. The [offline viewer](../docs/native.ko.html) lets an operator vary this assumption. It is a sensitivity calculation. No agent market shares were measured. The stronger reader is an especially relevant alternative because recognizing a second label is cheap for this single template.

Inspect the [phase summary](../results/native-phase-calendar.json), [limited traces](../results/native-phase-limited.json) and [strong traces](../results/native-phase-strong.json). Compare these with the earlier [modeled 205.68× extreme](opening-stress.md). Both concentrate on windows much shorter than the periodic interval. Neither establishes a general multiplier on real campaigns.

## What the queue changed

The [Freedesktop protocol](https://specifications.freedesktop.org/notification/latest/protocol.html) starts the supplied timeout at display. [Dunst documents](https://dunst-project.org/documentation/dunstctl/) that paused notifications wait for resumption. The [queue trial](../optional/native_queue.py) sent at around 80 ms, requested a 200 ms timeout on paused lanes and observed until 1,250 ms. Each condition ran five times. The table counts any sampled display.

| State on release | Enqueue immediately | Explicit close before release if invalid | Hold and recheck on release | Available from start |
|---|---:|---:|---:|---:|
| End at 500 ms, resume at 680 ms | 5 | 0 | 0 | 5 |
| Withdraw at 300 ms, resume at 500 ms | 5 | 0 | 0 | 5 |
| Increase by ₩1 at 300 ms, resume at 500 ms | 5 | 0 | 0 | 5 |
| Still valid at 500 ms | 5 | 5 | 5 | 5 |

The invalidated cases still had a legitimate initial opportunity. A blank after holding or recalling preserves silence but earns no timely hit. The always-available control requested a shorter 130 ms timeout. For the price change, the old amount became invalid at 300 ms. The host recheck used fixture values for price, consent and stock. It did not make a network call. Five wrong-price and five duplicate appearances were detected. No appearance was sampled on five no-consent or five no-stock controls. These 100 traces contain 13,984 samples.

### Can the host close a request after resumption?

In [40 additional traces](../results/native-recall.json), all requests were accepted before consent ended. A close issued 97–107 ms before the resume reply and a close issued in the same recorded millisecond as that reply each had 0/10 sampled appearances. Issuing the close 30–35 ms or 101–106 ms after the reply gave 10/10 appearances in each group. All 20 were already visible in at least one sample before the close request started. The test used a 300 ms timeout and 7,804 samples. Synchronous calls and inter-frame gaps can conceal short flashes. No safe grace period follows from these observations.

**Adoption decision.** Give a merchant a failing fixture with the declared opening, actual checkout interval and final price. Give the agent team the eligibility, last controllable instant and sampled onset bounds for that same case. If the host cannot delay submission or independently verify queue behavior, keep the path in a test inbox. Re-checking just before submission cannot prevent later OS suspension. A single post-withdrawal appearance warrants stopping that route in an approved pilot. Require repeat use by a store operator and independent reproduction by a second agent team before claiming adoption.

## Reproduce or audit

The [first limited](../results/native-first-limited.json), [first strong](../results/native-first-strong.json), [repeated limited](../results/native-limited.json) and [repeated strong](../results/native-strong.json) files contain relative millisecond times and full classifications. The [calendar](../results/native-calendar.json) includes decisions and SHA-256 hashes for both paired exports. [Queue data](../results/native-queue.json) include individual request times and samples. These are replayable classifications. Pixel templates alone cannot independently reconstruct an image. Frame matches assume stable fonts and rendering. Blanks between observations remain unobserved.

Run these offline with standard Python from the project root. The tests recompute displayed outcomes, undercoverage, deadlines, acceptance and pairing from the stored traces.

```sh
python3 -B -m pilot.display_cli results/native-limited.json
python3 -B -m pilot.display_cli results/native-strong.json
python3 -B -m pilot.display_cli results/native-phase-limited.json
python3 -B -m pilot.display_cli results/native-phase-strong.json
python3 -B -m unittest discover -s tests -p 'test_native*.py'
python3 -B tools/native_report.py --check
```

A new native run is optional and machine-dependent. Use a disposable Linux environment with Xvfb, xauth, Dunst, dbus-daemon, system Python with python3-dbus, Noto CJK, Node and [Playwright Chromium](bindings.md#optional-native-chromium-test). Make Playwright resolvable from Node. The recorded host used Ubuntu 26.04, Python 3.14.4, Node 24.19.0, Playwright 1.62.1, Xvfb 21.1.22 and Dunst 1.12.2. The optional calibration screenshot requires ffmpeg. The host first looks for extracted distribution executables at `artifacts/native-tools/tool/usr/bin`, then in `/usr/bin`. Use only trusted local binaries. The server processes use private temporary directories, X authentication, no TCP listener and a separate D-Bus session without service activation. This harness has no switch to target the logged-in desktop.

```sh
OFFERWATCH_NATIVE_BROWSER=1 /usr/bin/python3 -B -m unittest discover -s tests -p test_native_merchant.py
/usr/bin/python3 -B -m optional.native_trials calendar --rounds 2 --capture
/usr/bin/python3 -B -m optional.native_trials queue --rounds 5
/usr/bin/python3 -B -m optional.native_trials recall --rounds 10
/usr/bin/python3 -B -m optional.native_phases
node tests/native-report-browser.cjs
```

Results go under `artifacts/native/`. Keep one run per output name at a time. Review pending or aborted markers before reading any outputs. The camera is an XWD framebuffer sampled from memory. It compares the whole pixel area against blank, exact, one-won error and a repeated exact calibration. A capture over two integer milliseconds or a missing template match is unknown. A gap over 100 ms makes coverage incomplete. The host checks elapsed wall time against monotonic time at the end of the run. Clock jumps between checks, full system sleep, other notification servers, paid products and physical screen receipt remain outside the experiment.
