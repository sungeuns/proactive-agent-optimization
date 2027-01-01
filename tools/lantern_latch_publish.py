"""Price continuity across a complete trusted local Route journal. No watch input."""

from bisect import bisect_right

if __package__:
    from . import lantern_flash_publish as seller
    from . import lantern_latch as agent
else:
    import lantern_flash_publish as seller
    import lantern_latch as agent

route, f, need = seller.route, seller.flash, seller.need


def prepare(packets, stamp):
    """First packet precedes entry. Include all subsequent commits, even increases."""
    need(type(packets) is list and 2 <= len(packets) <= 34)
    first, entry, *tail = packets
    notice = seller.compact(first, entry, stamp)
    need(notice is not None)
    prev = entry
    for packet in tail:
        seller.compact(prev, packet, stamp)
        prev = packet
    # Partition once on every historical edge. Preserve original drop boundaries
    # even when two adjacent pieces later have identical totals.
    tables = []
    cuts = {100000}
    for p in packets[1:]:
        runs = route.partition(p["state"])
        starts = [a for a, _, _ in runs]
        cuts.update(starts)
        tables.append((starts, runs, route.prices(p["state"])))
    cuts = sorted(cuts)
    chosen = {}
    prices = []
    for lo, hi, _, old_total in notice["drops"]:
        a = int(lo)
        stop = int(hi) + 1
        rows = []
        while a < stop:
            next_edge = min(stop, cuts[bisect_right(cuts, a)])
            totals = []
            for starts, runs, amount in tables:
                zone = runs[bisect_right(starts, a) - 1][2]
                totals.append(amount[zone])
            need(totals[0] == old_total)
            sample = f"{a:05d}"
            chosen.setdefault(zone, sample)
            pair = [max(totals), totals[-1]]
            if rows and rows[-1][2:] == pair:
                rows[-1][1] = f"{next_edge - 1:05d}"
            else:
                rows.append([sample, f"{next_edge - 1:05d}", *pair])
            a = next_edge
        prices.extend(rows)
        need(len(prices) <= 3000)
    return notice, prices, chosen


def authorize(packets, proofs, stamp):
    """Use only after independently re-reading the latest store revision."""
    msg, prices, chosen = prepare(packets, stamp)
    current = packets[-1]
    state = current["state"]
    need(type(proofs) is list and len(proofs) == len(chosen))
    zones = {z["id"]: z for z in state["zones"]}
    end = current["at"]
    for row, (zone, code) in zip(proofs, chosen.items(), strict=True):
        route.fields(row, "cart at end queries sizes adds series zone sample")
        need(
            route.number(row["zone"]) and row["zone"] == zone and row["sample"] == code
        )
        need(
            row["series"] == state["series"]
            and type(row["at"]) is int
            and type(row["end"]) is int
            and end <= row["at"] <= row["end"] <= stamp
        )
        end = row["end"]
        cart = row["cart"]
        receipt = route.tap.peak.core.cart.receipt(cart)
        need(
            cart["id"] == state["id"]
            and receipt["sku"] == state["sku"]
            and receipt["unit"] == state["unit"]
            and receipt["shipping"] == zones[zone]["fee"]
            and cart["packages"][0]["rates"][0]["rate_id"] == zones[zone]["method"]
        )
    head = seller.head(current)
    proof = head | {
        "profile": agent.PROFILE,
        "origin": msg["seq"],
        "prices": prices,
        "checked": proofs[0]["at"],
        "expires": min(p["expires"] for p in packets[1:]),
    }
    agent.validate(msg, proof, head, stamp)
    need(len(f.encode(proof)) < f.MAX - 1024)
    return proof
