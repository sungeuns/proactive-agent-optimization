"use strict";
window.openGate = async ({ base, cap }) => {
  const api = window.OfferGate;
  const modes = api.modes;
  const states = modes.map((k) => api.initial(k, cap, base));
  const main = document.querySelector("main");
  const nodes = modes.map((k) => {
    const group = document.createElement("section"),
      title = document.createElement("h2"),
      node = document.createElement("output");
    title.textContent = k;
    node.textContent = "—";
    group.append(title, node);
    main.append(group);
    return node;
  });
  const now = Date.now;
  const samples = [],
    checks = [],
    events = [],
    heads = [],
    errors = [],
    work = new Set(),
    timers = [],
    delays = new Set();
  let active = true;
  function track(p) {
    work.add(p);
    p.catch((e) => errors.push(String(e))).finally(() => work.delete(p));
  }
  async function load(path) {
    const res = await fetch(path, { cache: "no-store", credentials: "omit" });
    api.need(res.ok);
    return res.json();
  }
  function verify(s, reason) {
    const t = api.begin(s);
    if (!t) return;
    const c = { mode: s.mode, reason, at: now(), ...t };
    checks.push(c);
    track(
      load("/cart").then((q) => {
        c.done = now();
        c.id = q.id;
        c.result = api.settle(s, t, q, c.done);
      }),
    );
  }
  function parse(html) {
    const doc = new DOMParser().parseFromString(html, "text/html");
    const nodes = doc.querySelectorAll(".woocommerce-Price-amount");
    api.need(
      nodes.length === 1 && /^₩\d{1,3}(,\d{3})*$/.test(nodes[0].textContent),
    );
    return Number(nodes[0].textContent.slice(1).replaceAll(",", ""));
  }
  function publish(s, v, reason) {
    if (v.pending) {
      api.pause(s, v.version);
      return;
    }
    if (
      api.commit(s, {
        price: parse(v.html),
        stock: v.stock,
        version: v.version,
      })
    )
      verify(s, reason);
  }
  function apply(s, v) {
    if (v.op === "start") {
      if (s.mode === "early") api.pause(s, v.version);
      return;
    }
    if (v.op === "pending") {
      if (["pause", "gap", "repair", "lag"].includes(s.mode))
        api.pause(s, v.version);
      return;
    }
    if (v.omit && ["loss", "gap", "repair"].includes(s.mode)) return;
    publish(s, v, "commit");
  }
  const stream = new EventSource("/live");
  stream.onmessage = (e) => {
    try {
      const v = JSON.parse(e.data),
        record = { at: now(), version: v.version, op: v.op };
      events.push(record);
      for (const s of states) {
        if (s.mode === "lag" && v.op !== "start") {
          const id = setTimeout(() => {
            delays.delete(id);
            record.deferred = now();
            apply(s, v);
          }, 75);
          delays.add(id);
        } else apply(s, v);
      }
    } catch (e) {
      errors.push(String(e));
    }
  };
  await new Promise((ok, no) => {
    stream.onopen = ok;
    stream.onerror = () => no(Error("connect"));
  });
  stream.onerror = () => errors.push("lost event stream");
  const tick = () => {
    if (!active) return;
    const at = now(),
      values = [];
    for (let i = 0; i < states.length; i++) {
      const n = nodes[i],
        v = api.view(states[i], at);
      const target = v === null ? "—" : v.toLocaleString("ko-KR") + "원";
      if (n.textContent !== target) n.textContent = target;
      const rect = n.getBoundingClientRect();
      api.need(
        n.checkVisibility() &&
          n.innerText === target &&
          rect.left >= 0 &&
          rect.top >= 0 &&
          rect.right <= innerWidth &&
          rect.bottom <= innerHeight &&
          rect.height > 0 &&
          rect.width > 0 &&
          document.visibilityState === "visible",
      );
      values.push(
        n.innerText === "—"
          ? null
          : Number(n.innerText.replaceAll(",", "").slice(0, -1)),
      );
    }
    samples.push({ at: now(), values });
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
  for (const s of states)
    timers.push(
      setInterval(() => verify(s, "timer"), s.mode === "fast" ? 100 : 1000),
    );
  const repair = states[modes.indexOf("repair")];
  timers.push(
    setInterval(() => {
      const at = now();
      track(
        load("/current").then((v) => {
          heads.push({
            at,
            read: now(),
            pending: v.pending,
            version: v.version,
          });
          publish(repair, v, "head");
        }),
      );
    }, 200),
  );
  window.finishGate = async () => {
    const stop = now();
    active = false;
    stream.close();
    timers.forEach(clearInterval);
    delays.forEach(clearTimeout);
    while (work.size) await Promise.all([...work]);
    return { modes, cap, stop, checks, samples, events, heads, errors };
  };
  return now();
};
