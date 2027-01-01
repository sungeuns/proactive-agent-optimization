"use strict";
window.prepareLease = (modes) => {
  const nodes = modes.map((m) => {
    const el = document.createElement("section");
    el.textContent = m;
    const out = document.createElement("output");
    el.append(out);
    document.querySelector("main").append(el);
    return out;
  });
  const samples = [],
    updates = [],
    errors = [];
  let phase = "start",
    proof = null,
    swap,
    parsed,
    active = true;
  window.updateLease = ({ kind, offer, control, html }) => {
    phase = kind;
    proof = offer;
    swap = control;
    parsed = null;
    if (offer) {
      const doc = new DOMParser().parseFromString(html, "text/html");
      const dates = doc.querySelectorAll("time[data-ow-total-until]");
      if (dates.length !== 1) throw Error("missing total");
      parsed = Date.parse(dates[0].dateTime);
      if (!Number.isSafeInteger(parsed)) throw Error("invalid guarantee");
    }
    const at = Date.now();
    updates.push({ at, kind, version: proof?.version ?? null, parsed });
    return at;
  };
  function price(m, at) {
    if (
      !proof ||
      proof.amount === null ||
      proof.amount > 110000 ||
      at >= proof.closed ||
      at < proof.end
    )
      return null;
    if (phase === "first" || phase === "fresh") return proof.amount;
    const until = {
      quiet: 0,
      html: proof.closed,
      t250: proof.end + 250,
      t600: proof.end + 600,
      t1000: proof.end + 1000,
      swap: proof.end + swap,
      lease: proof.until,
      guard: proof.until - 50,
      markup: parsed,
    }[m];
    return at < until ? proof.amount : null;
  }
  function tick() {
    if (!active) return;
    try {
      const at = Date.now(),
        values = [];
      if (document.visibilityState !== "visible") throw Error("background");
      for (const [i, el] of nodes.entries()) {
        const amount = price(modes[i], at);
        const show =
          amount === null ? "—" : amount.toLocaleString("ko-KR") + "원";
        if (el.textContent !== show) el.textContent = show;
        const rect = el.getBoundingClientRect();
        if (
          !el.checkVisibility() ||
          el.innerText !== show ||
          rect.width <= 0 ||
          rect.height <= 0 ||
          rect.left < 0 ||
          rect.top < 0 ||
          rect.right > innerWidth ||
          rect.bottom > innerHeight
        )
          throw Error("not visible");
        values.push(
          el.innerText === "—"
            ? null
            : Number(el.innerText.replaceAll(",", "").slice(0, -1)),
        );
      }
      samples.push({ at, values, phase });
      requestAnimationFrame(tick);
    } catch (e) {
      errors.push(String(e));
    }
  }
  tick();
  window.finishLease = () => {
    active = false;
    return { samples, updates, errors, stop: Date.now() };
  };
};
