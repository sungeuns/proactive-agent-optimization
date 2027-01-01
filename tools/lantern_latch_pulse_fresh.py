"""Reconcile old private candidates without acknowledging a newer crossing."""

from . import lantern_latch_pulse_relay as relay

p, live, need = relay.p, relay.live, relay.need


def reconcile(data, state, fresh):
    """An unreceived entry must remain discoverable after a crash or lost hint."""
    if not data["pending"]:
        return
    live_state = data | {"pending": {k: v.copy() for k, v in data["pending"].items()}}
    if data["head"][0] < state["head"][0]:
        live._advance(live_state, state)
    now = p.f.now()
    for key, old in list(data["pending"].items()):
        entry = live_state["pending"].get(key)
        end = state["terms"][key][2]
        if (
            not entry
            or entry["origin"] != old["origin"]
            or (end is not None and end <= now)
        ):
            del data["pending"][key]
    # No unreceived work is being consumed. Reprice any remaining candidates
    # on their true revision instead of attaching a new price to an old head.
    if not fresh and data["pending"] and data["head"][0] < state["head"][0]:
        live._advance(data, state)
        data["pending"] = {
            k: v
            for k, v in data["pending"].items()
            if state["terms"][k][2] is None or state["terms"][k][2] > now
        }
        data["continuous"] = live._binding(state)


class FreshRelay(relay.Relay):
    """Prune superseded candidates in an already open private transaction."""

    def _preview(self, i, state):
        path = self.devices[i]
        need(self.ids[i] == relay._identity(path))
        with p.locked(path, "agent") as data:
            if data.get("closed"):
                return {}, {}
            if (
                data["continuous"]["seen"] <= state["seen"]
                and data["head"][0] <= state["head"][0]
            ):
                fresh = relay._candidates(data, state)
                live.local._fresh(state, self.series, self.age_ms)
                reconcile(data, state, fresh)
                return data["caps"], fresh
        # The agent advanced between reading the source and the slot. The
        # parent validates the receipt against a newer merchant snapshot.
        return super()._preview(i, state)
