# Reading a future sale in Chromium

Run from the repository root with Python 3, Node, Playwright and its Chromium
browser already installed. If Playwright is outside Node's module search path,
set `NODE_PATH` to the directory containing the `playwright` package.

```sh
OFFERWATCH_NATIVE_BROWSER=1 python3 -B -m unittest discover -s tests -p test_native_merchant.py -v
```

The two actual browser tests require the opt-in flag. The other three exercise
the Python boundary by default. The host can call
`optional.native_merchant.discover(start, end, observed=None)` directly.
Supply integer Unix seconds. Setup defaults to 60 seconds before opening.
For openings less than 60 seconds after the Unix epoch, pass an explicit
nonnegative observation time. The setup clock is injected and never sleeps.

The Node child renders the same synthetic Q/KRW page twice using
[`opening.js`](../docs/opening.js). It checks that removing the sole JSON-LD
script from B restores the exact bytes of A and that both rendered bodies have
the same text. Chromium runs offline. Both readers inspect each DOM. The limited
reader knows **행사 기간**, the strong reader also knows the displayed **할인 시간**.
Both use [`OfferWindow.get`](../docs/window.js) when a script is present.

For a future opening, the limited reader misses A and reads B. The strong reader
reads both. At opening, all four return null times. The tabs and browser close
before results return. This controlled example measures discovery only.
Permission, price verification and delivery require separate host checks.
