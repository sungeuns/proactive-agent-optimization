"use strict";
(() => {
  const tray = window.watchTray,
    demo = !!document.getElementById("advance"),
    msg = document.getElementById("notice"),
    toggle = document.getElementById("advance");
  let current = null,
    version = 0,
    polling = false;
  const paint = (v) => {
    current = v;
    tray.paint(v);
  };
  const post = async (op, ticket) => {
    const reply = await fetch(location.pathname, {
      method: "POST",
      cache: "no-store",
      credentials: "omit",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ op, ticket }),
    });
    if (!reply.ok) throw Error("Local check failed");
    return await reply.json();
  };
  function token(v) {
    if (v?.status !== "card") return null;
    const { entry, rev, until } = v;
    return { entry, rev, until };
  }
  function fail() {
    paint({ status: "hold" });
    msg.textContent =
      "연결이나 금액을 확인하지 못했습니다. 화면을 닫고 새로 확인해 주세요.";
  }
  async function request(op) {
    const id = ++version,
      ticket = token(current);
    if (toggle) toggle.disabled = true;
    paint({ status: "waiting" });
    try {
      const r = await post(op, op === "dismiss" ? ticket : null);
      if (id !== version) return;
      const v = r.view;
      if (v.status === "card") {
        const fresh = await post("review", token(v));
        if (id !== version) return;
        if (fresh.view.status !== "card") {
          paint(fresh.view);
          return;
        }
      }
      paint(v);
      msg.textContent = r.note;
      if (toggle) toggle.disabled = r.last || v.status === "retired";
    } catch {
      if (id === version) fail();
    }
  }
  async function review() {
    if (polling || current?.status !== "card") return;
    const id = version;
    polling = true;
    try {
      const { view } = await post("review", token(current));
      if (id === version && view.status !== "card") paint(view);
    } catch {
      if (id === version) fail();
    } finally {
      polling = false;
    }
  }
  window.watchTrayAction = (k) => request(k);
  if (demo) toggle.addEventListener("click", () => request("next"));
  document.getElementById("stop").addEventListener("click", async () => {
    ++version;
    paint({ status: "waiting" });
    if (toggle) toggle.disabled = true;
    try {
      await post("stop", null);
      document.querySelector("main").textContent =
        "이 기기의 실습 창을 닫았습니다. 관심 철회와는 별개입니다.";
    } catch {
      fail();
    }
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) review();
  });
  setInterval(review, 600);
  requestAnimationFrame(() => requestAnimationFrame(() => request("ready")));
})();
