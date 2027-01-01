"use strict";
// Retry only an unresolved notice, never renew the old price on a timeout.
(function recovery(host) {
  const strategies = [
    "clean",
    "gap",
    "repair",
    "fast",
    "fixed",
    "hint",
    "silent",
    "backup",
  ];
  function delay(name, retry, attempt) {
    if (
      !strategies.includes(name) ||
      !Number.isSafeInteger(attempt) ||
      attempt < 0 ||
      !Number.isSafeInteger(retry) ||
      retry < 1 ||
      retry > 1000
    )
      throw Error("hold");
    if (["clean", "gap", "repair"].includes(name) || attempt > 3) return null;
    if (attempt > 0) return [0, 20, 40, 80][attempt];
    if (name === "fixed") return 120;
    if (name === "fast") return 40;
    return retry;
  }
  function schedule(
    { name, state, version, retry, run, later, active },
    attempt = 0,
  ) {
    const ms = delay(name, retry, attempt);
    if (ms === null) return;
    const relevant = () =>
      active() && state.version === version && state.waiting && !state.revoked;
    if (!relevant()) return;
    later(ms, async () => {
      if (!relevant()) return;
      await run(attempt);
      schedule(
        { name, state, version, retry, run, later, active },
        attempt + 1,
      );
    });
  }
  const api = { strategies, delay, schedule };
  if (typeof module === "object" && module.exports) module.exports = api;
  else host.OfferRecovery = api;
})(globalThis);
