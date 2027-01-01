# Would a private price filter save fresh reads?

A week often gives a shopper plenty of time to find a cheaper fuel price. On historical update clocks, 14,316 of 14,448 qualifying station-weeks yielded an exact simulated receipt with one trained daily check. A public total compared locally to the user's private limit got 14,434. The latter was faster and needed **14,455 fresh reads versus 308,231**. It also assumed a stream of 123,732 public changes. The 21.3× difference counts fresh reads alone.

[Plan before scoring](opening-plan.md) · [Aggregate results](../results/station-history.json) · [Stronger clock and imperfect signals](station-stress.md)

## Common clock and state

The [French government price portal](https://www.prix-carburants.gouv.fr/rubrique/opendata/) publishes an annual XML archive under the [Open Licence](https://www.etalab.gouv.fr/licence-ouverte-open-licence/). Source credit goes to the French Ministry of Economy's Prix Carburants service, **2025 archive**, file dated January 5, 2026. We transformed updates, interruptions and closures into simulated watches. The recorded timestamps describe updates. They do not establish the moment a public API delivered an event or an independent price paid at a pump.

- Of 14,420 stations, 5,958 carried the 24-hour self-service marker. The 5,281 with diesel prices supplied 812,250 distinct timestamped updates including repeats. A static marker may misrepresent historical hours. No coordinates, station IDs or names are published here.
- Use the source's local wall labels. The selected weeks avoid daylight-saving transitions. Apply every recorded price change and mask the union of diesel interruptions and station closures, from start inclusive to end exclusive. An absent end keeps the mask active. Empty tags have no interval. Carry the most recent posted price forward until a new update, including across the end of a closure. This persistence convention can be wrong. A zero amount is unusable.
- Enroll at Monday midnight with a known available price updated in the prior seven days or at enrollment. One fixed ten-litre purchase converts thousandths of a euro per litre to whole euro cents without rounding. A qualifying price saves at least €0.20 on ten litres relative to enrollment. Ignore loyalty benefits, travel, queues and unrelated fees. Each station-week has one simulated grant.
- Use four consecutive weeks from each of January 6, April 7, July 7 and November 3. Select the best of 24 daily hours by exact hits in January's 16,382 station-weeks. The winning hour was 11:00. Evaluate on 50,995 station-weeks across the other three blocks, which can reuse the same stations. The unit is a station-week, with no claim of independent shoppers. Only **43** first qualifying intervals ended within an hour. A week boundary can truncate an interval. This population offers little evidence about flash sales.

## Equal cap on current-price lookups

Simulate a standing public channel for every actual change in the projected total or availability. Each arm receives the same material changes after ten minutes. **Any** wakes on every change, **cut** only on a lower price or a return to availability, and **amount** only on a current qualifying public total. The threshold stays local. **Clock** and **noon** need no channel. They read each day with seven checks, Tuesday and Friday with two. Reuse the same selected hour for both budgets. All arms exclude one common enrollment read.

Every wake incurs one fresh read. No agent sees future values or alerts on the event alone. At the first qualifying read, display 15 seconds later if the grant is still active, then stop. Compare against the recorded state at display, including any intervening withdrawal. Timely means strictly under 900 seconds from the first opportunity. Gains and losses compare exact hits per watch against the trained daily hour with that cap.

| Cap | Policy | Exact | Timely | Wrong | Reads | Gains / losses |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 7 | Clock | 14,316 | 260 | 0 | 308,231 | 0 / 0 |
| 7 | Noon | 14,300 | 186 | 3 | 307,478 | 11 / 27 |
| 7 | Any | 14,426 | 14,417 | 0 | 92,337 | 118 / 8 |
| 7 | Cut | 14,431 | 14,422 | 0 | 46,887 | 118 / 3 |
| 7 | Amount | 14,434 | 14,425 | 0 | 14,455 | 118 / 0 |
| 2 | Clock | 12,273 | 117 | 4 | 97,774 | 0 / 0 |
| 2 | Noon | 12,467 | 83 | 4 | 97,594 | 228 / 34 |
| 2 | Any | 11,712 | 11,712 | 0 | 67,159 | 1,600 / 2,161 |
| 2 | Cut | 12,269 | 12,263 | 0 | 40,942 | 1,756 / 1,760 |
| 2 | Amount | 14,434 | 14,425 | 0 | 14,455 | 2,161 / 0 |

Against the **same event stream** at seven checks, using a public total gained eight exact hits on balance and cut fresh reads by 6.39× versus a change reference alone. Under the two-read cap a reference can exhaust the budget before a later bargain. A public total can also hide a bargain if stale. With an ideal channel the amount rule gives 14,425 timely hits versus 1,936 for a [stronger clock selected specifically for timeliness](station-stress.md), a 7.45× difference. Simulated loss, additional delay and stale signals can reverse which event rule leads on timeliness.

At zero transport lag, amount filtering produced 14,448 correct displays. At 60 seconds it produced 14,444 and two wrong displays. At 30 minutes the weekly count was still 14,428, with **zero** timely hits by definition. All results assume the recorded state is available at read time. No actual subscriptions, display devices, pump availability, purchases or conversion effects were measured. A channel has setup, data, wake, privacy and maintenance costs beyond these counts.

## Reproduce

The optional runner verifies the compressed file digest before streaming the XML. Only counts and the digest are included in this repository. Use Python 3.11+ and retrieve the annual file once.

~~~sh
mkdir -p artifacts/station-prices
curl -fsS --max-filesize 48000000 -o artifacts/station-prices/2025.zip https://donnees.roulez-eco.fr/opendata/annee/2025
python3 -B -m optional.station_history --check
python3 -B -m optional.station_stress --check
python3 -B -m unittest discover -s tests -p 'test_station*.py'
~~~

[Source](../optional/station_history.py) · [Offline controls](../tests/test_station_history.py)
