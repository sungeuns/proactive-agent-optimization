"use strict";
window.runDropLine = async function ({ cap, period }) {
  const modes = ["poll", "pollHistory", "html", "notice", "loss", "repair"];
  const ids = new Map(),
    last = new Map(),
    busy = new Set(),
    tasks = new Set();
  const api = window.DropLine,
    need = api.requireValue;
  const checks = [],
    timer = [],
    events = [],
    errors = [];
  const started = Date.now();
  const main = document.querySelector("main");
  for (const mode of modes) {
    const article = document.createElement("article"),
      label = document.createElement("h2"),
      text = document.createElement("output");
    label.textContent = mode;
    text.id = mode;
    text.textContent = "확인 전";
    article.append(label, text);
    main.append(article);
    ids.set(mode, 0);
  }
  const load = async (url) => {
    const r = await fetch(url, { cache: "no-store", credentials: "omit" });
    need(r.ok);
    return r.json();
  };
  const htmlPrice = (s) => {
    const d = new DOMParser().parseFromString(s, "text/html");
    const all = d.querySelectorAll(".woocommerce-Price-amount");
    need(all.length === 1 && /^₩\d{1,3}(,\d{3})*$/.test(all[0].textContent));
    return api.natural(Number(all[0].textContent.slice(1).replaceAll(",", "")));
  };
  async function show(mode, cause, rev, amount, entry) {
    const key = mode + "-" + entry;
    if (!entry || ids.get(mode) >= entry || busy.has(key)) return;
    busy.add(key);
    const at = Date.now();
    try {
      const q = await load("/quote/" + rev);
      const done = Date.now();
      const record = {
        mode,
        cause,
        rev,
        entry,
        at,
        done,
        id: q.id,
        amount: q.amount,
        paint: null,
        reason: "stale",
      };
      checks.push(record);
      const proof = await load("/head");
      record.gate = Date.now();
      record.latest = proof.rev;
      const verdict = api.check(q, record.gate, proof.rev, { rev, amount });
      if (verdict !== "ready") {
        record.reason = verdict;
        return;
      }
      if (ids.get(mode) >= entry) return;
      if (document.visibilityState !== "visible") {
        record.reason = "hidden";
        return;
      }
      const t = document.getElementById(mode);
      const intended = "OW-D · " + amount.toLocaleString("ko-KR") + "원";
      t.textContent = intended;
      t.dataset.ticket = key;
      ids.set(mode, entry);
      await new Promise((r) =>
        requestAnimationFrame(() => requestAnimationFrame(r)),
      );
      const rect = t.getBoundingClientRect();
      if (t.dataset.ticket !== key) {
        record.reason = "superseded";
        return;
      }
      need(
        t.innerText === intended &&
          t.checkVisibility() &&
          document.visibilityState === "visible",
      );
      need(
        rect.left >= 0 &&
          rect.top >= 0 &&
          rect.right <= innerWidth &&
          rect.bottom <= innerHeight &&
          rect.height > 0 &&
          rect.width > 0,
      );
      record.text = t.innerText;
      record.paint = Date.now();
      record.reason = "shown";
      t.textContent = "확인 완료";
    } finally {
      busy.delete(key);
    }
  }
  function track(task) {
    tasks.add(task);
    task.catch((e) => errors.push(String(e))).finally(() => tasks.delete(task));
  }
  function useHtml(mode, cause, rev, fragment) {
    const amount = htmlPrice(fragment);
    const before = last.get(mode);
    if (before && before.rev >= rev) return;
    last.set(mode, { rev, amount });
    if (before && amount <= cap && before.amount > cap)
      track(show(mode, cause, rev, amount, rev));
  }
  const base = await load("/current");
  need(base.head.rev === 0);
  for (const mode of ["poll", "html"]) useHtml(mode, "timer", 0, base.html);
  const stream = new EventSource("/live");
  stream.onmessage = (e) => {
    try {
      const frame = JSON.parse(e.data);
      const { rev, note, html, skip } = frame;
      events.push({ rev, at: Date.now() });
      useHtml("html", "stream", rev, html);
      if (note) {
        const entry = api.drop({ rev, amount: note.amount }, note.before, cap);
        for (const mode of skip ? ["notice"] : ["notice", "loss", "repair"])
          track(show(mode, "stream", rev, note.amount, entry));
      }
    } catch (e) {
      errors.push(String(e));
    }
  };
  await new Promise((ok, no) => {
    stream.onopen = ok;
    stream.onerror = () => no(Error("subscribe"));
  });
  stream.onerror = () => errors.push("lost connection");
  async function tick() {
    const at = Date.now();
    const { head, html } = await load("/current");
    timer.push({ at, rev: head.rev, read: Date.now() });
    useHtml("poll", "timer", head.rev, html);
    for (const mode of ["pollHistory", "repair"])
      track(show(mode, "timer", head.rev, head.amount, api.current(head, cap)));
  }
  const clock = Date.now();
  const handle = setInterval(() => track(tick()), period);
  window.finishDropLine = async () => {
    clearInterval(handle);
    stream.close();
    while (tasks.size) await Promise.all([...tasks]);
    return { clock, started, checks, timer, events, errors };
  };
  return clock;
};
