"""Build a complete, ordered withdrawal advisory from validated public rules."""

if __package__:
    from . import lantern_route as route
else:
    import lantern_route as route


def advisory(state, seq):
    route.check(route.number(seq))
    rows = []
    prices = route.prices(state)
    for lo, hi, z in route.partition(state):
        if rows and rows[-1][2] == prices[z]:
            rows[-1][1] = f"{hi:05d}"
        else:
            rows.append([f"{lo:05d}", f"{hi:05d}", prices[z]])
    packet = {
        "item": state["id"],
        "series": state["series"],
        "sku": state["sku"],
        "seq": seq,
        "totals": rows,
    }
    route.check(len(route.encode(packet)) <= 65536)
    return packet
