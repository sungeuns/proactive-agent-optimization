"use strict";
importScripts("proof.js");
const site = proof.host(
  chrome.runtime.getManifest().host_permissions[0].slice(0, -2),
);
const TICK = 15 * 60 * 1000,
  DAY = 24 * 60 * 60 * 1000;
const alarm = "pin",
  notice = "drop";
const read = async () => (await chrome.storage.local.get("plan")).plan;
const write = (plan) => chrome.storage.local.set({ plan });
let queue = Promise.resolve(),
  checking,
  activeToken,
  generation = 0;
function serial(task) {
  const result = queue.then(task, task);
  queue = result.catch(() => {});
  return result;
}
function cancel() {
  ++generation;
  checking?.abort();
}
async function erase() {
  activeToken = undefined;
  await chrome.storage.local.clear();
  await chrome.storage.session.clear();
  await chrome.alarms.clearAll();
  await chrome.notifications.clear(notice);
  await chrome.action.setBadgeText({ text: "" });
}
async function current() {
  const plan = await read();
  activeToken = plan?.token;
  if (
    plan &&
    (plan.site !== site || Date.now() < plan.start || Date.now() >= plan.end)
  ) {
    await erase();
    return;
  }
  return plan;
}
async function restore() {
  const plan = await current();
  if (!plan) {
    return;
  }
  const tick = await chrome.alarms.get(alarm);
  if (plan.rows.some((r) => r.left) && !tick) {
    await chrome.alarms.create(alarm, {
      when: Math.max(plan.next, Date.now() + 1000),
      periodInMinutes: plan.interval / 60000,
    });
  } else if (!plan.rows.some((r) => r.left) && tick)
    await chrome.alarms.clear(alarm);
  if (!(await chrome.alarms.get("expire")))
    await chrome.alarms.create("expire", { when: plan.end });
}
const challenge = (delivered) =>
  delivered ? crypto.randomUUID().replaceAll("-", "") : null;
async function resolve(
  raw,
  signal,
  delivered = false,
  board = false,
  pulse = false,
) {
  proof.insist(
    typeof delivered === "boolean" &&
      typeof board === "boolean" &&
      (!board || delivered) &&
      typeof pulse === "boolean" &&
      (!pulse || board),
  );
  const wanted = proof.addresses(site, raw),
    plain = wanted[0].plain;
  const lookup = (block) =>
    proof.endpoint(site, plain, "wp/v2/product") +
    "per_page=100&_fields=id,link&slug=" +
    block.map((t) => encodeURIComponent(t.slug)).join(",");
  const ids = new Map();
  for (const block of proof.chunks(wanted, lookup)) {
    const rows = await proof.get(lookup(block), signal);
    proof.insist(Array.isArray(rows) && rows.length === block.length);
    for (const p of rows) {
      const url = proof.product(site, p.link).url;
      proof.insist(
        proof.id(p.id) && block.some((t) => t.url === url) && !ids.has(url),
      );
      ids.set(url, p.id);
    }
  }
  proof.insist(new Set(ids.values()).size === wanted.length);
  const check = challenge(delivered);
  const page = await proof.get(
    proof.query(site, plain, "include", [...ids.values()], false, check),
    signal,
  );
  const rows = proof.bind(site, wanted, page, check);
  proof.insist(rows.every((r) => ids.get(r.url) === r.id));
  return {
    rows,
    plain,
    delivered,
    board,
    pulse,
    token: crypto.randomUUID(),
    at: Date.now(),
  };
}
async function start(m) {
  const { preview } = await chrome.storage.session.get("preview");
  proof.insist(
    !(await current()) &&
      preview &&
      preview.token === m.token &&
      Date.now() >= preview.at &&
      Date.now() - preview.at < 120000 &&
      proof.id(m.limit) &&
      preview.rows.every((r) =>
        preview.delivered
          ? proof.timely(r) && r.total > m.limit
          : r.price > m.limit,
      ) &&
      [1, 3].includes(m.count),
  );
  proof.insist(m.minutes === undefined || [1, 15, 360].includes(m.minutes));
  const interval = m.minutes === undefined ? TICK : m.minutes * 60000;
  const at = Date.now();
  const plan = {
    site,
    token: m.token,
    limit: m.limit,
    start: at,
    interval,
    end:
      at + (m.minutes === 360 ? 30 * DAY : interval === TICK ? DAY : DAY / 24),
    next: at + interval,
    plain: preview.plain,
    delivered: preview.delivered,
    board: preview.board === true,
    pulse: preview.pulse === true,
    count: m.count,
    rows: preview.rows.map((r) => ({ ...r, left: m.count, ready: true })),
    events: [],
    runs: 0,
  };
  await chrome.storage.session.clear();
  try {
    await write(plan);
    await restore();
  } catch (err) {
    await erase();
    throw err;
  }
  return plan;
}
async function inspect(plan, signal, manual, memo) {
  const active = plan.rows.filter((r) => r.left);
  if (plan.delivered && plan.board && !manual) {
    try {
      const short = AbortSignal.any([signal, AbortSignal.timeout(1500)]);
      let pulse = null;
      if (plan.pulse) {
        pulse = await proof.get(site + "/offerwatch-pulse.json", short, true);
        proof.alive(pulse, site);
        proof.insist(
          !short.aborted &&
            (!memo || (pulse.read >= memo.read && pulse.at >= memo.at)),
        );
        if (memo?.tag === pulse.tag && proof.timely(memo)) {
          return {
            hits: [],
            unknown: 0,
            screened: true,
            reused: true,
            memo: { ...memo, read: pulse.read, at: pulse.at },
          };
        }
        if (
          pulse.format === "ow-trail-1" &&
          memo &&
          (pulse.from === memo.tag || pulse.via === memo.tag) &&
          proof.timely(memo)
        ) {
          const next = proof.advance(pulse, site, memo, active, plan.limit);
          return {
            hits: [],
            unknown: 0,
            screened: true,
            applied: true,
            memo: next,
          };
        }
      }
      const snapshot = await proof.get(
        site + "/offerwatch-board.json",
        short,
        true,
      );
      if (
        !short.aborted &&
        proof.quiet(snapshot, site, active, plan.limit, Date.now(), pulse)
      ) {
        if (pulse) {
          const ids = new Set(active.map((r) => r.id));
          const until = Math.min(
            ...snapshot.rows
              .filter((row) => ids.has(row[0]))
              .map((row) => row[4]),
          );
          return {
            hits: [],
            unknown: 0,
            screened: true,
            memo: { tag: pulse.tag, read: pulse.read, at: pulse.at, until },
          };
        }
        return { hits: [], unknown: 0, screened: true };
      }
    } catch {
      // A missing, slow or invalid file cannot stand in for the shop.
    }
    proof.insist(!signal.aborted);
  }
  const prices = async (rows, second) => {
    const ids = rows.map((r) => r.id).sort((a, b) => a - b);
    const check = challenge(plan.delivered);
    const page = await proof.get(
      proof.query(site, plan.plain, "include", ids, second, check),
      signal,
    );
    return proof.compare(site, rows, page, plan.limit, check);
  };
  const first = await prices(active, false);
  // A false high observation must not rearm a previous delivery alert.
  const candidates = plan.delivered
    ? active.filter(
        (r) =>
          first.prices.has(r.id) &&
          first.prices.get(r.id) <= plan.limit === r.ready,
      )
    : first.low.filter((r) => r.ready);
  const second = candidates.length ? await prices(candidates, true) : null;
  const hits = [];
  let unknown = active.length - first.prices.size;
  for (const r of active) {
    const p = first.prices.get(r.id);
    if (p === undefined) continue;
    if (
      plan.delivered &&
      p <= plan.limit === r.ready &&
      !proof.agrees(first.quotes.get(r.id), second?.quotes.get(r.id))
    ) {
      ++unknown;
      continue;
    }
    if (p > plan.limit) r.ready = true;
    else if (r.ready) {
      if (second.prices.get(r.id) !== p) {
        ++unknown;
        continue;
      }
      hits.push(
        plan.delivered ? second.quotes.get(r.id) : { id: r.id, price: p },
      );
      --r.left;
      r.ready = false;
    }
  }
  return { hits, unknown };
}
async function bell(n, delivered = false) {
  const c = new OffscreenCanvas(64, 64),
    g = c.getContext("2d");
  g.fillStyle = "#0b574f";
  g.fillRect(0, 0, 64, 64);
  g.strokeStyle = "#c6ffe8";
  g.lineWidth = 6;
  g.lineJoin = "round";
  g.beginPath();
  g.moveTo(13, 24);
  g.lineTo(32, 43);
  g.lineTo(51, 24);
  g.stroke();
  const buf = await (await c.convertToBlob()).arrayBuffer();
  const iconUrl =
    "data:image/png;base64," +
    btoa(String.fromCharCode(...new Uint8Array(buf)));
  return {
    type: "basic",
    iconUrl,
    title: delivered
      ? "OfferWatch · 배송 포함 예상액"
      : "OfferWatch · 상품가 변동",
    message: delivered
      ? "관심 상품 " + n + "개가 목표가 이내입니다. 결제 전 총액을 확인하세요."
      : "관심 상품 " +
        n +
        "개가 목표가에 도달했습니다. 배송비와 현재가를 확인하세요.",
  };
}
async function poll(manual) {
  const turn = generation;
  const plan = await current();
  if (!plan || !plan.rows.some((r) => r.left)) return plan;
  const now = Date.now();
  if (!manual && now < plan.next - 500) return plan;
  if (manual && plan.last && now - plan.last < 60000) throw Error("wait");
  plan.runs++;
  plan.last = now;
  if (!manual)
    plan.next +=
      plan.interval *
      Math.max(1, Math.floor((now - plan.next) / plan.interval) + 1);
  const memo = plan.memo;
  delete plan.memo;
  plan.failed = true;
  // Persist the attempt before I/O. A restart may lose this check, never replay delivery.
  await write(plan);
  if (turn !== generation) return;
  checking = new AbortController();
  const signal = AbortSignal.any([checking.signal, AbortSignal.timeout(18000)]);
  let result;
  try {
    result = await inspect(plan, signal, manual, memo);
  } catch {
    return current();
  } finally {
    checking = undefined;
  }
  if (
    turn !== generation ||
    signal.aborted ||
    Date.now() < now ||
    Date.now() >= plan.end
  )
    return current();
  plan.failed = false;
  if (plan.board) plan.screened = result.screened === true;
  if (plan.pulse) {
    plan.reused = result.reused === true;
    plan.applied = result.applied === true;
  }
  if (result.memo) plan.memo = result.memo;
  plan.unknown = result.unknown;
  const event = { at: Date.now(), hits: result.hits, receipt: "pending" };
  if (event.hits.length) plan.events.unshift(event);
  await write(plan);
  if (event.hits.length && turn === generation) {
    while (event.hits.length) {
      const payload = await bell(event.hits.length, plan.delivered).catch(
        () => null,
      );
      if (turn !== generation || Date.now() >= plan.end) return current();
      if (!payload) plan.failed = true;
      const expired = !payload || Date.now() - now > 20000 || Date.now() < now;
      const keep = expired
        ? []
        : plan.delivered
          ? event.hits.filter(proof.timely)
          : event.hits;
      if (keep.length !== event.hits.length) {
        // No browser request has been attempted yet. Only release the
        // reservations that cannot be sent, then rebuild the smaller notice.
        const ids = new Set(
          event.hits.filter((h) => !keep.includes(h)).map((h) => h.id),
        );
        for (const row of plan.rows) {
          if (!ids.has(row.id)) continue;
          row.ready = true;
          row.left++;
        }
        plan.unknown += ids.size;
        event.hits = keep;
        if (!keep.length) plan.events.shift();
        await write(plan);
        if (!keep.length || turn !== generation) return current();
        continue;
      }
      try {
        await chrome.notifications.create(notice, payload);
        event.receipt = "accepted";
      } catch {
        event.receipt = "failed";
      }
      break;
    }
    await write(plan);
    await chrome.action.setBadgeText({ text: String(plan.events.length) });
    await restore();
  }
  return current();
}
chrome.alarms.onAlarm.addListener((a) => {
  if (a.name === "sample")
    void serial(async () => {
      const { preview } = await chrome.storage.session.get("preview");
      if (preview && Date.now() >= preview.at + 120000)
        await chrome.storage.session.clear();
    });
  if (a.name === alarm) {
    const turn = generation;
    void serial(() => turn === generation && poll(false));
  } else if (a.name === "expire") void serial(restore);
});
chrome.notifications.onClicked?.addListener((id) => {
  if (id === notice)
    void serial(async () => {
      const plan = await current();
      if (plan?.events.length)
        await chrome.tabs.create({ url: chrome.runtime.getURL("popup.html") });
    });
});
chrome.runtime.onStartup.addListener(() => void serial(restore));
chrome.runtime.onMessage.addListener((m, from, reply) => {
  if (
    from.id !== chrome.runtime.id ||
    from.url !== chrome.runtime.getURL("popup.html")
  )
    return false;
  if (m.action === "stop" && (m.token === undefined || activeToken === m.token))
    cancel();
  const turn = generation;
  serial(async () => {
    proof.insist(turn === generation);
    if (m.action === "back") {
      const { preview } = await chrome.storage.session.get("preview");
      if (preview && preview.token === m.token)
        await chrome.storage.session.clear();
      return { plan: await current() };
    }
    if (["stop", "now"].includes(m.action) && m.token !== undefined) {
      const active = await current();
      if (!active || active.token !== m.token) return { plan: active };
    }
    if (m.action === "stop") {
      await erase();
      return {};
    }
    if (m.action === "status") return { plan: await current() };
    if (m.action === "read") {
      proof.insist(!(await current()));
      await chrome.storage.session.clear();
      checking = new AbortController();
      try {
        const sample = await resolve(
          m.raw,
          AbortSignal.any([checking.signal, AbortSignal.timeout(18000)]),
          m.delivered,
          m.board,
          m.pulse,
        );
        proof.insist(turn === generation);
        await chrome.storage.session.set({ preview: sample });
        await chrome.alarms.create("sample", { when: sample.at + 120000 });
        return { preview: sample };
      } finally {
        checking = undefined;
      }
    }
    if (m.action === "start") return { plan: await start(m) };
    if (m.action === "now") return { plan: await poll(true) };
    throw Error("invalid");
  }).then(
    (data) => reply({ ok: true, ...data }),
    (e) => reply({ ok: false, wait: e.message === "wait" }),
  );
  return true;
});
void serial(restore);
