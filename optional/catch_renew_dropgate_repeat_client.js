"use strict";
function listenForGate({
  api,
  states,
  track,
  load,
  now,
  timers,
  heads,
  events,
  errors,
  publish,
}) {
  const echoes = [];
  window.gateEchoes = echoes;
  async function current(s, kind) {
    const at = now();
    const v = await load("/current");
    heads.push({
      mode: s.policy,
      kind,
      at,
      read: now(),
      version: v.version,
      pending: v.pending,
    });
    publish(s, v, "head");
  }
  function stamp(s, version, pending) {
    if (pending) api.pause(s, version);
    else if (version > s.version || (version === s.version && s.waiting))
      track(current(s, "stamp"));
  }
  const stream = new EventSource("/live");
  stream.onmessage = (event) => {
    try {
      const v = JSON.parse(event.data);
      const extra = v.op === "repeat" || v.op === "ping";
      (extra ? echoes : events).push({
        at: now(),
        version: v.version,
        op: v.op,
        ...(extra ? { pending: v.pending } : {}),
      });
      if (v.op === "start") return;
      for (const s of states) {
        const m = s.policy;
        if (!extra) {
          if ((v.omit || v.blind) && m !== "clean") continue;
          if (v.op === "pending") api.pause(s, v.version);
          else publish(s, v, "commit");
          continue;
        }
        if (v.op === "repeat") {
          if (m === "stamp") stamp(s, v.version, v.pending);
          else if (
            m === "copy" ||
            (!v.lost && ["outage", "late", "long", "fallback"].includes(m))
          )
            publish(s, v, "commit");
        } else if (
          m === "late" ||
          (!v.lost && ["long", "fallback"].includes(m))
        )
          stamp(s, v.version, false);
      }
    } catch (e) {
      errors.push(String(e));
    }
  };
  for (const s of states)
    if (["poll", "fallback"].includes(s.policy))
      timers.push(setInterval(() => track(current(s, "periodic")), 200));
  return stream;
}
