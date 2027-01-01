# When a public price hint is wrong or missing

**A late fallback check recovered many weekly matches and almost no fast ones.** In the combined stress case with two reads per week, reserving one for Saturday gained 2,207 correct alerts and lost 14 compared with filtering by advertised amount alone. It added 39,098 reads and **one** correct alert within 15 minutes. With clean simulated hints, the same reserve cost 36,633 extra reads and gained nothing.

This is a **post hoc** extension of the [recorded price experiment](opening-plan.md#recorded-price-changes). The primary results were already known. The [French archive](https://www.prix-carburants.gouv.fr/rubrique/opendata/) supplies recorded diesel prices and interruptions. Every hint, transport fault, watch, permission and display here is simulated.

## A stronger clock

The [primary loader](../optional/station_history.py) supplies the same 16,382 training station-weeks starting in January 2025 and 50,995 evaluation station-weeks in the three later blocks. Of the latter, 14,448 contain a saving of at least €0.20 on ten litres against the enrollment price. All weeks count toward read costs. A correct display must match the recorded total 15 seconds after the read. A timely one must also appear strictly less than 900 seconds after the first qualifying instant. Each watch stops on its first display.

Using training weeks alone, rank all 672 quarter-hours of the week by timely hits, then by exact hits and earliest time. Use the best two or seven slots. A watch can contribute to only one timely grid slot, and no earlier grid slot could have triggered a display before the first qualifying price. This makes the ranking optimal for training timeliness on that grid. It permits multiple checks per day. The first two slots were Monday 06:15 and Saturday 00:15, station local time.

At seven reads the new clock delivered 1,936 timely alerts, up from 260 for the [primary study’s trained daily hour](../results/station-history.json). Overall correct alerts fell from 14,316 to 13,415. At two reads, timely counts were 121 and 117 respectively. These are different scheduling objectives.

## What a private filter can recover

Every material change generates a public pair of previous and updated amounts, including unavailability. The **any** rule checks on every arrival. **Cut** checks reported decreases and restorations. **Amount** checks only when the reported amount meets the local ceiling. **Reserve** keeps one amount-rule read for Saturday 18:15, the single quarter-hour with the most correct training displays over the whole week. If a watch has already displayed an alert, the timer does no work. A simultaneous timer and hint share one read.

Each event normally arrives after 10 minutes. Three independent draws per event each have a one-in-five probability of dropping it, increasing the delay to 30 minutes, or replacing its updated amount with the previous one. The combined run enables all three faults using the same draws as the isolated runs. A dropped event never arrives. Surviving hints are processed in arrival order. Only the scheduled times and the delivered pair can cause reads. The read obtains the recorded current price. The first qualifying time and future price at display are used only for scoring during evaluation.

| Combined faults | Two reads, correct | Timely | Reads used | Seven reads, correct | Timely | Reads used |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Trained clock | 11,984 | 121 | 101,944 | 13,415 | 1,936 | 313,830 |
| Any | 11,212 | 7,895 | 60,251 | 13,076 | 9,189 | 76,325 |
| Cut | 10,489 | 6,708 | 30,300 | 11,370 | 7,248 | 32,467 |
| Amount | 11,890 | 7,249 | 12,064 | 11,892 | 7,249 | 12,066 |
| Reserve | 14,083 | 7,250 | 51,162 | 14,097 | 7,250 | 51,166 |

All 14 losses at two reads occurred where the plain amount filter made a successful check **before** Saturday 18:15. Reserving the second read displaced that check. The seven-read reserve gained 2,205 weekly matches with zero losses against amount alone, at 39,100 extra reads. Checking on any change until the budget ran out produced the most timely hits in the combined run. Public amounts that falsely indicate an expensive or unavailable product can suppress an otherwise useful check.

| Two reads, isolated fault | Amount correct | Amount timely | Reserve gained | Reserve lost | Extra reads |
| --- | ---: | ---: | ---: | ---: | ---: |
| Clean | 14,434 | 14,425 | 0 | 0 | 36,633 |
| Drop | 13,076 | 11,533 | 1,183 | 0 | 37,976 |
| Delay | 14,434 | 11,531 | 0 | 0 | 36,633 |
| Stale amount | 13,167 | 11,447 | 1,092 | 14 | 37,848 |

## Costs and limits

The clock needs no event feed. Each event rule assumes the same 123,732 generated public hints, with 123,672 arriving within the week on the clean tape and 99,138 under combined faults. These are whole-week feed counts including traffic after a private watch finishes. Reads count on-demand checks, excluding the common enrollment observation. A public broadcast and local comparison keep the ceiling off the wire. A remote seller could still infer interest from the timing of lookups. The synchronized fallback could also concentrate load.

No incorrect displays occurred in these runs. The replay assumes a perfect current read and sparse recorded changes. Only 43 first qualifying windows in the primary panel lasted under an hour. The one seeded fault pattern is a sensitivity check. It cannot estimate actual packet reliability, checkout truth, or results for short promotions.

## Reproduce

The [tests](../tests/test_station_stress.py) use invented weeks and [saved counts](../results/station-stress.json). The [runner](../optional/station_stress.py) requires the same pinned local `artifacts/station-prices/2025.zip` as the primary study. It checks the archive digest and makes no network requests. Replace `--check` with `--save` to regenerate the report.

~~~sh
python3 -B -m unittest discover -s tests -p test_station_stress.py -v
python3 -B -m optional.station_stress --check
~~~
