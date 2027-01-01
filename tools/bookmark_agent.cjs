"use strict";
// Run once for a plan. A second invocation can check the saved items against
// the observed response. The process has no HTTP client or persistent state.
const B = require("./bookmark.cjs");
function run(input) {
  const obj = B.parse(input);
  if (
    !obj ||
    !Array.isArray(obj.items) ||
    Object.keys(obj).some((k) => !["items", "reply"].includes(k))
  )
    throw Error();
  const url = B.plan(obj.items);
  if (!url) throw Error();
  if (!Object.hasOwn(obj, "reply")) return { method: "GET", url };
  const review = B.review(obj.items, obj.reply);
  if (!review) throw Error();
  return { review };
}
module.exports = { run };
if (require.main === module) {
  (async () => {
    const chunks = [];
    let size = 0;
    for await (const c of process.stdin) {
      if ((size += c.length) > 2000000) throw Error();
      chunks.push(c);
    }
    const text = new TextDecoder("utf-8", { fatal: true }).decode(
      Buffer.concat(chunks),
    );
    console.log(JSON.stringify(run(text)));
  })().catch(() => {
    console.error(
      "입력 형식 또는 응답을 확인하세요. 저장하거나 전송한 정보가 없습니다.",
    );
    process.exitCode = 1;
  });
}
