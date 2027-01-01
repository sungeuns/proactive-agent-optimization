/* One private ticket per trusted host channel. Never opens a merchant-supplied URL. */
(function (root) {
  "use strict";
  const labels = Object.freeze({
    taken: "지원 확인",
    revoked: "지원 회수",
    withdrawn: "신청 철회",
    used: "사용 완료",
    expired: "기간 종료",
    unknown: "다시 확인",
  });
  const valid = (n) => Number.isSafeInteger(n) && n > 0 && n < 1e13;
  const name = (s) => typeof s === "string" && /^[A-Za-z0-9_-]{1,48}$/.test(s);
  const done = (s) => s !== "taken" && s !== "unknown";
  function read(text) {
    if (typeof text !== "string" || text.length > 512)
      throw Error("Invalid status");
    let data;
    if (text.startsWith("<")) {
      const m =
        /^<output data-ticket="([A-Za-z0-9_-]{1,48})" data-start="([1-9]\d{0,12})" data-end="([1-9]\d{0,12})" data-at="([1-9]\d{0,12})" data-state="([a-z]+)">([^<>]+)<\/output>$/.exec(
          text,
        );
      if (!m || m[0] !== text || labels[m[5]] !== m[6])
        throw Error("Unknown status");
      data = [m[1], Number(m[2]), Number(m[3]), Number(m[4]), m[5]];
    } else {
      data = JSON.parse(text);
      if (JSON.stringify(data) !== text) throw Error("Noncanonical status");
    }
    if (
      !Array.isArray(data) ||
      data.length !== 5 ||
      !name(data[0]) ||
      !data.slice(1, 4).every(valid) ||
      data[1] >= data[2] ||
      typeof data[4] !== "string" ||
      !Object.hasOwn(labels, data[4])
    )
      throw Error("Invalid status fields");
    return data;
  }
  function create({ ticket, start, end, fresh = 500, clock = Date.now }) {
    if (
      !name(ticket) ||
      ![start, end, fresh].every(valid) ||
      start >= end ||
      fresh > 60000 ||
      typeof clock !== "function"
    )
      throw Error("Invalid binding");
    let state = "unknown",
      at = 0,
      last = 0,
      high = 0;
    function poll() {
      const now = clock();
      if (!valid(now) || now < last) {
        if (!done(state)) state = "unknown";
        high = Math.max(last, high);
      } else {
        last = now;
        if (!done(state)) {
          if (now >= end) state = "expired";
          else if (now >= at + fresh) state = "unknown";
        }
      }
      return {
        state,
        until: state === "taken" ? Math.min(end, at + fresh) : null,
      };
    }
    function hide() {
      poll();
      if (!done(state)) state = "unknown";
      high = Math.max(high, last);
      return poll();
    }
    function receive(raw) {
      poll();
      if (done(state)) return poll();
      let fields;
      try {
        fields = read(raw);
      } catch {
        return hide();
      }
      const [id, from, to, stamp, s] = fields;
      if (
        id !== ticket ||
        from !== start ||
        to !== end ||
        stamp > last ||
        stamp < from
      )
        return hide();
      if (done(s)) {
        state = s;
        return poll();
      }
      if (stamp <= high || stamp < at) return poll();
      if (s === "unknown") return hide();
      at = stamp;
      state = s;
      return poll();
    }
    function cancel() {
      state = "withdrawn";
      return poll();
    }
    return { receive, hide, cancel, poll };
  }
  function listen(options, connect, render) {
    const card = create(options);
    let timer = null,
      source = null,
      generation = 0,
      previous = null,
      closed = false;
    function stop() {
      generation++;
      if (source) source.close();
      source = null;
    }
    function paint() {
      clearTimeout(timer);
      const { state, until } = card.poll();
      if (state !== previous) {
        previous = state;
        render(state, labels[state]);
      }
      if (done(state)) {
        dispose();
        return;
      }
      if (!closed)
        timer = setTimeout(
          paint,
          Math.min(30000, Math.max(1, (until || options.end) - Date.now())),
        );
    }
    function pause() {
      stop();
      card.hide();
      paint();
    }
    function resume() {
      if (closed || document.hidden) return;
      stop();
      paint();
      if (closed) return;
      const token = generation;
      source = connect();
      source.onmessage = (e) => {
        if (token !== generation) return;
        card.receive(e.data);
        paint();
      };
      source.onerror = () => {
        if (token !== generation) return;
        card.hide();
        paint();
      };
    }
    function change() {
      if (document.hidden) pause();
      else resume();
    }
    function dispose() {
      if (closed) return;
      closed = true;
      stop();
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", change);
      window.removeEventListener("pagehide", pause);
      window.removeEventListener("pageshow", change);
    }
    document.addEventListener("visibilitychange", change);
    window.addEventListener("pagehide", pause);
    window.addEventListener("pageshow", change);
    change();
    return {
      cancel() {
        card.cancel();
        paint();
        dispose();
      },
      check() {
        paint();
        return card.poll().state;
      },
    };
  }
  const api = Object.freeze({ labels, read, create, listen });
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.OfferWatchRecall = api;
})(globalThis);
