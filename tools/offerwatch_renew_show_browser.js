"use strict";
// The host owns this page. A sample describes a DOM state at a rendering callback.
// It cannot establish that a user saw the pixels or that the device is unlocked.
const OfferDisplay = (() => {
  function text(h) {
    const m = h?.message;
    if (
      h?.status !== "claimed" ||
      m?.status !== "ready" ||
      m.currency !== "KRW" ||
      ![m.total, m.revision, m.until, h.lease_until].every(
        (x) => Number.isSafeInteger(x) && x > 0,
      ) ||
      h.lease_until > m.until ||
      typeof m.sku !== "string" ||
      !/^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$/.test(m.sku)
    )
      throw new TypeError("invalid handle");
    return (
      m.sku +
      " · " +
      m.revision +
      "판 · 배송 포함 " +
      m.total.toLocaleString("ko-KR") +
      "원"
    );
  }
  function shown(card, label) {
    if (
      document.visibilityState !== "visible" ||
      window !== window.top ||
      !card.isConnected ||
      card.childElementCount ||
      card.textContent !== label ||
      card.innerText !== label
    )
      return false;
    const style = getComputedStyle(card);
    if (
      parseFloat(style.fontSize) < 12 ||
      /^rgba\(.+, 0\)$/.test(style.color) ||
      style.color === style.backgroundColor
    )
      return false;
    const r = card.getBoundingClientRect();
    if (
      r.top < 0 ||
      r.left < 0 ||
      r.bottom > innerHeight ||
      r.right > innerWidth ||
      r.width < 80 ||
      r.height < 18 ||
      card.scrollHeight > card.clientHeight + 1 ||
      card.scrollWidth > card.clientWidth + 1
    )
      return false;
    for (let el = card; el; el = el.parentElement) {
      const css = getComputedStyle(el);
      if (
        css.visibility !== "visible" ||
        css.opacity !== "1" ||
        css.filter !== "none" ||
        css.clipPath !== "none"
      )
        return false;
    }
    for (const x of [0.12, 0.5, 0.88])
      for (const y of [0.25, 0.5, 0.75])
        if (
          document.elementFromPoint(
            r.left + x * r.width,
            r.top + y * r.height,
          ) !== card
        )
          return false;
    return true;
  }
  function observe(card, handle, signal) {
    const label = text(handle),
      deadline = handle.lease_until;
    return new Promise((resolve) => {
      let times = [],
        origin,
        tick,
        frame,
        timeout,
        settled = false;
      const clear = () => {
        times = [];
      };
      function close(samples) {
        if (settled) return;
        settled = true;
        clearTimeout(timeout);
        cancelAnimationFrame(frame);
        document.removeEventListener("visibilitychange", clear);
        window.removeEventListener("pagehide", cancel);
        signal?.removeEventListener("abort", cancel);
        resolve(samples);
      }
      function cancel() {
        close([]);
      }
      function read() {
        const now = Date.now(),
          mono = performance.now();
        if (now >= deadline || signal?.aborted) return cancel();
        if (!shown(card, label)) clear();
        else {
          if (
            times.length &&
            (now <= times.at(-1) ||
              now - times.at(-1) > 150 ||
              mono - tick > 150 ||
              mono <= tick)
          )
            clear();
          if (!times.length) origin = mono;
          tick = mono;
          times.push(now);
          if (now - times[0] >= 1010 && mono - origin >= 1000)
            return close(times);
        }
        frame = requestAnimationFrame(read);
      }
      if (signal?.aborted || deadline - Date.now() <= 1000) return cancel();
      signal?.addEventListener("abort", cancel, { once: true });
      document.addEventListener("visibilitychange", clear);
      window.addEventListener("pagehide", cancel, { once: true });
      timeout = setTimeout(cancel, Math.min(30000, deadline - Date.now()));
      frame = requestAnimationFrame(read);
    });
  }
  return Object.freeze({ text, observe });
})();
