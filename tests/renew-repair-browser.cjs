"use strict";
// Compare visible decisions and each actual browser download to the seller/agent CLI.
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");

const root = path.resolve(__dirname, "..");
const pageFile = process.argv[2]
  ? path.resolve(process.argv[2])
  : path.join(root, "docs", "renew-repair.ko.html");
const python = process.env.RENEW_PYTHON || "python3";
const review = 1767240000000;
const registrations = [
  1767227400000, 1767231000000, 1767234600000, 1767238200000,
];

function invoke(args, input, exit = 0) {
  const child = spawnSync(
    python,
    ["-B", "-m", "tools.offerwatch_renew_repair", ...args],
    { input, cwd: root, timeout: 15000 },
  );
  if (child.error) throw child.error;
  assert.equal(child.status, exit, child.stderr.toString());
  if (exit === 0) assert.equal(child.stderr.length, 0);
  else assert.equal(child.stderr.toString(), "hold\n");
  return child.stdout;
}

async function save(page) {
  const [file] = await Promise.all([
    page.waitForEvent("download"),
    page.locator("#download").click(),
  ]);
  assert.equal(file.suggestedFilename(), "OfferWatch-repair.json");
  const bytes = fs.readFileSync(await file.path());
  await file.delete();
  return bytes;
}

function checkPacket(bytes, cup, pen) {
  const [manifest, frames] = JSON.parse(bytes);
  const [start, scope, slots] = manifest;
  assert.equal(start, 1767225600000);
  assert.deepEqual(scope, ["BAG", "BOX", "CUP", "PEN"]);
  assert.equal(slots.length, 5);
  assert.equal(frames.length, 5);
  assert.deepEqual(bytes, Buffer.from(JSON.stringify([manifest, frames])));
  for (const [i, frame] of frames.entries()) {
    const [left, right, hash] = slots[i];
    assert.deepEqual(frame.slice(0, 2), [left, right]);
    const intact = !(i === 1 && !cup) && !(i === 2 && !pen);
    const sha = createHash("sha256")
      .update(JSON.stringify(frame))
      .digest("hex");
    assert.equal(sha === hash, intact);
  }
  assert.equal(
    frames[1][2].some((row) => row[0] === "CUP"),
    cup,
  );
  assert.equal(frames[2][2].find((row) => row[0] === "PEN")[3], !pen);
  for (const stamp of registrations)
    assert.equal(bytes.includes(String(stamp)), false);
  return manifest;
}

async function displayed(page, id) {
  const text = await page.locator("#" + id).innerText();
  return text === "없음" ? [] : text.split(" · ");
}

(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      offline: true,
      acceptDownloads: true,
      locale: "ko-KR",
    });
    page.setDefaultTimeout(8000);
    const errors = [],
      requests = [];
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("request", (request) => requests.push(request.url()));
    const url = pathToFileURL(pageFile).href;
    await page.goto(url);
    assert.equal(await page.locator("#grid tr").count(), 4);
    assert.deepEqual(await displayed(page, "strict"), ["BAG"]);
    assert.deepEqual(await displayed(page, "witness"), ["BAG", "PEN"]);
    assert.deepEqual(await displayed(page, "uncertain"), ["CUP", "PEN"]);
    for (const width of [320, 390, 768, 1366]) {
      await page.setViewportSize({ width, height: 850 });
      assert.equal(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= window.innerWidth,
        ),
        true,
        "overflow at " + width,
      );
    }
    let original;
    for (const [cup, pen] of [
      [false, false],
      [true, false],
      [false, true],
      [true, true],
    ]) {
      await page.locator("#cup").setChecked(cup);
      await page.locator("#pen").setChecked(pen);
      assert.equal(
        await page.locator("#grid .repaired").count(),
        Number(cup) + Number(pen),
      );
      assert.equal(
        await page.locator("#grid .issue").count(),
        Number(!cup) + Number(!pen),
      );
      let prior;
      for (const since of registrations) {
        await page.locator("#since").selectOption(String(since));
        const bytes = await save(page);
        const manifest = checkPacket(bytes, cup, pen);
        if (original) assert.deepEqual(manifest, original);
        original = manifest;
        if (prior)
          assert.deepEqual(bytes, prior, "registration must remain private");
        prior = bytes;
        const published = invoke(["publish"], bytes);
        for (const mode of ["strict", "witness"]) {
          const expected = JSON.parse(
            invoke([mode, String(since), String(review)], published),
          );
          assert.deepEqual(await displayed(page, mode), expected.check);
          assert.deepEqual(
            await displayed(page, "uncertain"),
            expected.uncertain,
          );
          assert.ok(
            (await page.locator("#commands").textContent()).includes(
              [mode, since, review].join(" "),
            ),
          );
        }
        if (since === registrations[0] && cup && pen)
          assert.deepEqual(await displayed(page, "strict"), [
            "BAG",
            "CUP",
            "PEN",
          ]);
        if (since === registrations[3])
          assert.deepEqual(await displayed(page, "witness"), []);
      }
      const edited = JSON.parse(prior);
      edited[1][0][2][0][2] -= 1;
      assert.equal(invoke(["publish"], JSON.stringify(edited), 2).length, 0);
    }
    assert.deepEqual(
      requests.filter((request) => !request.startsWith("blob:")),
      [url],
    );
    assert.deepEqual(errors, []);
    console.log(
      "PASS Chromium",
      browser.version(),
      "16 offline downloads, 32 private decisions, 4 changed packets held",
    );
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
