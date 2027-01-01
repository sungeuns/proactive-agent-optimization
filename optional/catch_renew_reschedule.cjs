"use strict";
// Pure decision only. Look up the grant in private storage, never in seller data.
function recoveryTime(job, grant, now, checkAt) {
  const { id, scheduled, next } = job ?? {};
  const { until, approved, grantedAt } = grant ?? {};
  if (
    typeof id !== "string" ||
    !id ||
    grant?.id !== id ||
    approved !== true ||
    ![scheduled, next, grantedAt, until, now, checkAt].every(
      (v) => Number.isSafeInteger(v) && v >= 0,
    ) ||
    checkAt > 8640000000000000 ||
    grantedAt > scheduled ||
    scheduled >= now ||
    now >= checkAt ||
    checkAt > until - 5000 ||
    next < until
  )
    return null;
  return { schedule: { kind: "at", at: new Date(checkAt).toISOString() } };
}
module.exports = { recoveryTime };
