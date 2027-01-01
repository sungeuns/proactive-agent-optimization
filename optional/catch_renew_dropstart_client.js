"use strict";
window.startTrial = (modes) => {
  const nodes = modes.map((mode) => {
    const section = document.createElement("section");
    section.textContent = mode;
    const output = document.createElement("output");
    section.append(output);
    document.querySelector("main").append(section);
    return output;
  });
  let active = true;
  const records = {},
    samples = [],
    updates = [],
    errors = [];
  window.presentFirst = (result) => {
    if (result.status !== "evaluated") throw Error("unexpected response");
    for (const [mode, row] of Object.entries(result.added)) {
      if (records[mode]) throw Error("duplicate alert");
      records[mode] = row.amount;
    }
    const at = Date.now();
    updates.push({ at, modes: Object.keys(result.added) });
    return at;
  };
  function tick() {
    if (!active) return;
    try {
      if (document.visibilityState !== "visible") throw Error("background");
      const values = [];
      for (const [i, mode] of modes.entries()) {
        const node = nodes[i],
          amount = records[mode] ?? null;
        const label =
          amount === null ? "—" : amount.toLocaleString("ko-KR") + "원";
        if (node.textContent !== label) node.textContent = label;
        const b = node.getBoundingClientRect();
        if (
          !node.checkVisibility() ||
          node.innerText !== label ||
          b.left < 0 ||
          b.top < 0 ||
          b.right > innerWidth ||
          b.bottom > innerHeight ||
          b.width <= 0 ||
          b.height <= 0
        )
          throw Error("hidden");
        values.push(
          node.innerText === "—"
            ? null
            : Number(node.innerText.replaceAll(",", "").slice(0, -1)),
        );
      }
      samples.push({ at: Date.now(), values });
      requestAnimationFrame(tick);
    } catch (e) {
      errors.push(String(e));
    }
  }
  tick();
  window.endTrial = () => {
    active = false;
    return { stop: Date.now(), samples, updates, errors };
  };
};
