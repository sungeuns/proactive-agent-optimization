"use strict";
// Private offline fixture. None of these methods uses a browser network API.
const shelfShop = {
  async plan(config) {
    if (
      !["first", "brief", "plain"].includes(config.style) ||
      ![1, 3, 5].includes(config.limit)
    )
      throw Error("option");
    return {
      times: [Date.now() + 40000],
      source: "history",
      style: config.style,
      limit: config.limit,
    };
  },
  async read(job, phase) {
    const ready = job.times[phase];
    return Array.from({ length: 8 }, (_, i) => [
      "WX-" + (101 + i),
      95000 - 100 * i,
      ready + 30000,
      i < 5 ? ready - 15000 : 0,
      i < 5 ? 120000 : 0,
    ]);
  },
  async quote(job, phase, request) {
    const unit = 95000 - 100 * (Number(request[1].slice(3)) - 101);
    return [
      "q1",
      request[1],
      "KRW",
      unit,
      4000,
      unit + 4000,
      true,
      Date.now(),
      request[5],
    ];
  },
  async record() {},
};
