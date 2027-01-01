"use strict";
// Render the committed Pages tree under its project prefix, entirely offline.
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { readFileSync, statSync } = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");

const docs = path.resolve(__dirname, "../docs");
const base = "https://pages.example/proactive-agent-optimization/";
const profile = "spec/0.2/index.html";
const cases = JSON.parse(readFileSync(path.join(docs, "spec/0.2/cases.json")));
const example = (id) => cases.find((row) => row.id === id);
const widths = [320, 390, 768, 1024, 1440];

async function layout(page, width, lang) {
  await page.setViewportSize({ width, height: 880 });
  assert.equal(await page.locator("html").getAttribute("lang"), lang);
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - innerWidth,
  );
  assert.equal(overflow, 0, lang + " " + width + " " + page.url());
}

async function verdict(page, { decision, reason }) {
  assert.equal((await page.innerText("#decision")).trim(), decision);
  assert.equal((await page.innerText("#reason")).trim(), reason);
}

async function selected(page, { id, packet, expected }) {
  assert.equal(await page.inputValue("#case"), id);
  assert.deepEqual(JSON.parse(await page.inputValue("#packet")), packet, id);
  await verdict(page, expected);
}

function siteFile(url) {
  const rel = url.slice(base.length).split(/[?#]/)[0] || "index.html";
  const file = path.resolve(docs, rel);
  if (
    file.startsWith(docs + path.sep) &&
    statSync(file, { throwIfNoEntry: false })?.isFile()
  )
    return file;
}

async function links(page) {
  const hrefs = await page
    .locator("a[href], link[href]")
    .evaluateAll((links) => links.map((a) => a.href));
  for (const href of hrefs) {
    const url = new URL(href);
    assert.equal(url.protocol, "https:", href);
    if (url.origin !== new URL(base).origin) continue;
    assert.ok(href.startsWith(base) && siteFile(href), href);
    if (url.hash && url.pathname === new URL(page.url()).pathname) {
      const id = decodeURIComponent(url.hash.slice(1));
      assert.ok(
        await page.evaluate((id) => !!document.getElementById(id), id),
        href,
      );
    }
  }
}

async function home(page, lang) {
  await page.goto(base + "?lang=" + lang);
  await links(page);
  for (const anchor of ["merchant", "agent", "contract", "check"]) {
    const link = page.locator('[data-guide="' + anchor + '"]').first();
    assert.equal(
      await link.getAttribute("href"),
      profile + "?lang=" + lang + "#" + anchor,
    );
  }
  for (const width of widths) {
    await layout(page, width, lang);
    for (const id of ["eligible", "over-budget", "behind", "revoked"]) {
      const button = page.locator('[data-case="' + id + '"]');
      await button.press("Enter");
      assert.equal(
        await page
          .locator('[data-case][aria-pressed="true"]')
          .getAttribute("data-case"),
        id,
      );
      const { packet, expected } = example(id);
      assert.equal(
        await page.innerText("#sampleHint"),
        packet.hint.data.sku + " · v" + packet.hint.data.version,
      );
      assert.ok(
        (await page.innerText("#sampleRead")).startsWith(
          "v" + packet.quote.version + " · ",
        ),
      );
      const result = page.locator("#sampleResult");
      assert.equal(
        await result.getAttribute("data-outcome"),
        expected.decision,
      );
      assert.equal(
        await result.getAttribute("href"),
        profile + "?lang=" + lang + "&case=" + id + "#check",
      );
      await layout(page, width, lang);
    }
  }
  // Follow the actual keyboard path to the matching case.
  await page.locator("#sampleResult").press("Enter");
  await page.waitForURL(
    base + profile + "?lang=" + lang + "&case=revoked#check",
  );
  await selected(page, example("revoked"));
}

async function quickstart(page, lang) {
  const cwd = path.join(docs, "spec/0.2");
  await page.goto(base + "?lang=" + lang + "#quickstart");
  await page.locator(".quick-live summary").press("Enter");
  assert.equal(await page.locator(".quick-live h3:visible").count(), 3);
  await page.evaluate(() => {
    Object.defineProperty(navigator, "clipboard", {
      value: {
        async writeText(value) {
          window.lastCopy = value;
        },
      },
    });
  });
  assert.equal(
    await page.getAttribute('[data-step="packet"]', "aria-pressed"),
    "true",
  );
  await page.locator(".quick-source summary").press("Enter");
  for (const runtime of ["python", "node"]) {
    const py = runtime === "python";
    await page.locator('[data-runtime="' + runtime + '"]').press("Enter");
    for (const step of ["packet", "hint", "quote"]) {
      await page.locator('[data-step="' + step + '"]').press("Enter");
      const full = step === "packet";
      const file = (full ? "example" : step) + ".json";
      const command = py
        ? ["python3", "-B", "-S", "offerwatch.py"]
        : ["node", "offerwatch.js"];
      if (!full) command.push("--" + step);
      const expected = full
        ? example("eligible").expected
        : { decision: "valid", reason: step };
      assert.equal(
        await page.getAttribute("#quickInput", "href"),
        "spec/0.2/" + file,
      );
      assert.equal(
        await page.textContent("#quickCommand"),
        command.join(" ") + " < " + file,
      );
      assert.deepEqual(
        JSON.parse(await page.textContent("#quickOutput")),
        expected,
      );
      for (const id of ["quickCommand", "quickSource"]) {
        await page.locator('[data-clip="' + id + '"]').press("Enter");
        assert.equal(
          await page.evaluate(() => window.lastCopy),
          await page.textContent("#" + id),
        );
      }
      // Only the offline checkout is loaded by this test. Never invoke a shell.
      const output = execFileSync(command[0], command.slice(1), {
        cwd,
        input: readFileSync(path.join(cwd, file)),
      });
      assert.deepEqual(JSON.parse(output), expected);
      const code = await page.textContent("#quickSource");
      const embedded = execFileSync(
        command[0],
        py ? ["-B", "-S", "-c", code] : ["--input-type=commonjs", "-e", code],
        { cwd },
      );
      assert.deepEqual(JSON.parse(embedded), expected);
      await layout(page, step === "hint" ? 320 : 940, lang);
    }
  }
  await page.locator('[data-case="over-budget"]').press("Enter");
  const other = lang === "ko" ? "en" : "ko";
  await page.locator("#language").press("Enter");
  await page.reload();
  assert.equal(new URL(page.url()).hash, "#quickstart");
  assert.equal(await page.getAttribute("html", "lang"), other);
  for (const [key, value] of [
    ["case", "over-budget"],
    ["runtime", "node"],
    ["step", "quote"],
  ]) {
    assert.equal(
      await page.getAttribute(
        "[data-" + key + "][aria-pressed=true]",
        "data-" + key,
      ),
      value,
    );
  }
  await page.locator("#tryLimit").click();
  await page.waitForURL(
    base + profile + "?lang=" + other + "&case=over-budget#check",
  );
  await selected(page, example("over-budget"));
  await page.goto(base + "?step=other&runtime=other&case=other#quickstart");
  assert.equal(
    await page.textContent("#quickCommand"),
    "python3 -B -S offerwatch.py < example.json",
  );
  assert.equal(
    await page.getAttribute("#sampleResult", "data-outcome"),
    "candidate",
  );
}

async function guide(page, lang) {
  await links(page);
  for (const id of ["merchant", "agent", "contract", "check"]) {
    const section = page.locator("#" + id);
    assert.equal(await section.count(), 1, id);
    assert.ok(await section.isVisible(), id);
  }
  assert.equal(await page.locator("#case option").count(), cases.length);
  for (const width of widths) {
    await layout(page, width, lang);
    for (const row of cases) {
      await page.selectOption("#case", row.id);
      await selected(page, row);
      assert.equal(
        await page.evaluate(() => document.documentElement.scrollWidth),
        width,
        lang + " " + width + " " + row.id,
      );
    }
  }
  await page.selectOption("#case", "eligible");
  const editor = page.locator("#packet");
  const data = JSON.stringify(example("eligible").packet);
  await editor.fill(data.slice(1));
  await verdict(page, { decision: "reject", reason: "json" });
  // If the UI reparses and serializes before checking, the duplicate disappears.
  await editor.fill(data.replace('"sku":', '"s\\u006bu":"other","sku":'));
  await verdict(page, { decision: "reject", reason: "json" });
  const mark = "<b id='offerwatch-test-marker'>synthetic</b>";
  await editor.fill(data.replace("evt_01", mark));
  await verdict(page, { decision: "reject", reason: "hint" });
  assert.equal(await page.locator("#offerwatch-test-marker").count(), 0);
  const edited = data.replace('"ceiling":700000', '"ceiling":699999');
  await editor.fill(edited);
  const silent = { decision: "silent", reason: "over-budget" };
  await verdict(page, silent);
  for (const locale of [lang === "en" ? "ko" : "en", lang]) {
    await page.locator("#language").press("Enter");
    assert.equal(await page.locator("html").getAttribute("lang"), locale);
    assert.equal(await editor.inputValue(), edited);
    assert.deepEqual(Object.fromEntries(new URL(page.url()).searchParams), {
      lang: locale,
      case: "eligible",
    });
    await verdict(page, silent);
  }
  const mode = (name) =>
    page.locator('[data-view="' + name + '"]').press("Enter");
  await mode("hint");
  await verdict(page, { decision: "valid", reason: "hint" });
  const badHint = (await editor.inputValue()).replace("{", '{"id":1,"id":2,');
  await editor.fill(badHint);
  await verdict(page, { decision: "reject", reason: "json" });
  await mode("quote");
  await verdict(page, { decision: "valid", reason: "quote" });
  await mode("hint");
  assert.equal(await editor.inputValue(), badHint);
  await page.locator("#restore").press("Space");
  await verdict(page, { decision: "valid", reason: "hint" });
  await mode("packet");
  assert.equal(await editor.inputValue(), edited);
  await verdict(page, silent);
  // Capture the copy operation in this document without touching the system clipboard.
  await page.evaluate(() => {
    Object.defineProperty(navigator, "clipboard", {
      value: {
        async writeText(text) {
          window.copiedText = text;
        },
      },
    });
  });
  for (const key of ["hint", "quote"]) {
    await page.locator('[data-copy="' + key + 'Body"]').press("Enter");
    const copied = await page.evaluate(() => window.copiedText);
    assert.deepEqual(JSON.parse(copied), example("eligible").packet[key]);
  }
  await page.locator("#restore").press("Space");
  await selected(page, example("eligible"));
  // Corrupt a single reason in this page only, then restore the frozen fixture.
  for (const reason of ["different", example("eligible").expected.reason]) {
    await page.evaluate((reason) => {
      window.OfferWatchCases.find((c) => c.id === "eligible").expected.reason =
        reason;
    }, reason);
    await page.locator("#runSuite").press("Enter");
    const expected = reason === "different" ? "29/30" : "30/30";
    await page.waitForFunction(
      (count) =>
        document
          .getElementById("tally")
          .textContent.replace(/\s/g, "")
          .includes(count),
      expected,
    );
  }
  for (const width of widths) await layout(page, width, lang);
}

async function main() {
  assert.equal(cases.length, 30);
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const context = await browser.newContext({
      serviceWorkers: "block",
      reducedMotion: "reduce",
    });
    const errors = [];
    const local = pathToFileURL(docs + path.sep).href;
    await context.route("**/*", async (route) => {
      const req = route.request();
      const url = req.url();
      if (req.method() === "GET" && url.startsWith(local))
        return route.continue();
      if (
        req.method() === "GET" &&
        url.startsWith(base) &&
        ["document", "stylesheet", "image", "script"].includes(
          req.resourceType(),
        )
      ) {
        const target = siteFile(url);
        if (target) return route.fulfill({ path: target });
      }
      errors.push(url);
      return route.abort();
    });
    const page = await context.newPage();
    page.setDefaultTimeout(6500);
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    for (const lang of ["ko", "en"]) {
      await home(page, lang);
      await guide(page, lang);
      await quickstart(page, lang);
    }
    await page.goto(local + profile + "?lang=en&case=behind#check");
    await selected(page, example("behind"));
    assert.deepEqual(errors, []);
    console.log(
      "OfferWatch profile: both locales, 300 case views, command and library examples, deep links, keyboard, edits, resets, local suite and offline guide passed.",
    );
  } finally {
    await browser.close();
  }
}
main().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
