"""Use an actual HTTPS guest bulletin request to supplement a stalled stream."""

from concurrent.futures import ThreadPoolExecutor
from queue import Empty

from . import catch_renew_proof_live as live

METHODS = ("json", "once", "probe", "poll")
AGE = 240


def monitor(case, base, k, log, screen, inbox, snapshot):
    attempts = log["attempts"] = []
    _, ticket, *_ = log["shown"]
    _, last, _, active = log["reads"][1]
    end = (base + 5) * 1000 - 180
    inflight = False
    cutoff = min(last + live.TTL, end)

    def request(entry):
        snapshot(k, live.api.BULLETIN)
        entry[1] = len(log["reads"]) - 1
        inbox.put(entry)

    with ThreadPoolExecutor(max_workers=1) as pool:
        jobs = []
        while True:
            now = live.ms()
            if now >= cutoff:
                break
            wake = cutoff
            if k != "json" and not inflight and (k != "once" or not attempts):
                if now >= last + AGE:
                    inflight = True
                    entry = [now, None, None]
                    attempts.append(entry)
                    # No answer from either path during the imposed total outage.
                    if case != "silent" or now < base * 1000 + 2560:
                        jobs.append(pool.submit(request, entry))
                    continue
                wake = min(wake, last + AGE)
            try:
                item = inbox.get(timeout=max(0, wake - live.ms()) / 1000)
            except Empty:
                continue
            now = live.ms()
            if now >= cutoff:
                break
            if isinstance(item[2], str):
                item[1] = now
                _, stamp, cuts = live.proof.decode("json", item[2][6:-2])
                assert stamp <= now and dict(cuts).get(10) in (None, 0)
                close = 10 in dict(cuts)
            else:
                item[2] = now
                inflight = False
                stamp, _, _, page = log["reads"][item[1]]
                verdict = live.lab.reader.classify(active, page, now)
                assert verdict in ("keep", "close")
                close = verdict == "close"
            if close:
                cutoff = now
                break
            last = max(last, stamp)
            cutoff = min(last + live.TTL, end)
        log["until"] = cutoff
        if cutoff < end:
            begin = live.ms()
            screen.close(ticket)
            log["closed"] = [begin, live.ms(), ticket]
        for job in jobs:
            job.result()


if __name__ == "__main__":
    live.main(METHODS, monitor)
