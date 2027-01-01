"use strict";
// Install the extra strategies on the same instrumented display as the primary trial.
function listenForGate({
  api,
  states,
  track,
  load,
  now,
  delays,
  timers,
  heads,
  events,
  errors,
  publish,
  active,
}) {
  const api2 = window.OfferRecovery;
  const later = (ms, callback) => {
    const id = setTimeout(() => {
      delays.delete(id);
      track(callback());
    }, ms);
    delays.add(id);
  };
  async function refresh(s, kind, attempt = null) {
    const at = now(),
      wanted = s.version;
    const v = await load("/current");
    heads.push({
      at,
      read: now(),
      pending: v.pending,
      version: v.version,
      mode: s.policy,
      kind,
      wanted,
      attempt,
    });
    publish(s, v, "head");
  }
  const stream = new EventSource("/live");
  stream.onmessage = (e) => {
    try {
      const v = JSON.parse(e.data);
      events.push({ at: now(), version: v.version, op: v.op });
      if (v.op === "start") return;
      for (const s of states) {
        if (v.op === "pending") {
          if (v.blind && ["silent", "backup"].includes(s.policy)) continue;
          api.pause(s, v.version);
          api2.schedule({
            name: s.policy,
            state: s,
            version: v.version,
            retry: v.retry,
            later,
            active,
            run: (attempt) => refresh(s, "pending", attempt),
          });
        } else if (!v.omit || s.policy === "clean") publish(s, v, "commit");
      }
    } catch (e) {
      errors.push(String(e));
    }
  };
  for (const s of states) {
    if (["repair", "backup"].includes(s.policy))
      timers.push(setInterval(() => track(refresh(s, "periodic")), 200));
  }
  return stream;
}
