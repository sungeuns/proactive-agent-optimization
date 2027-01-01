"use strict";

// Optional offline interoperability check, using the seller's actual PHP renderer.
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const path = require("node:path");
const { chromium } = require("playwright");

const root = path.resolve(__dirname, "..");
const templates = [
  ...require("../examples/lantern/bulletins.json"),
  ...require("../examples/lantern/bulletin-extra.json"),
];
const offer = {
  sku: "BEAM-17",
  code: "TEST6532",
  end: "2028-02-29 21:30:00 KST",
};
const decoy = "FAKE3198";
const widths = [360, 1280];
const formats = ["plain", "marker", "json"];

function render() {
  assert.equal(templates.length, 34);
  assert.equal(new Set(templates.map((t) => t.id)).size, 34);
  const php = String.raw`
require 'examples/lantern/bulletin.php';
$input = json_decode(stream_get_contents(STDIN), true, 16, JSON_THROW_ON_ERROR);
$rows = [];
foreach ($input['templates'] as $t) {
    $other = str_contains($t['html'], '{other}') ? $input['decoy'] : null;
    $rows[] = \OfferWatch\Bulletin\render(
        $t['html'], $input['sku'], $input['code'], $input['expires'], $other, true
    );
}
echo json_encode($rows, JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE);
`;
  const python = `
import subprocess, sys
from optional.woo.runtime import ROOT, binaries, cli_env
base, _, php = binaries()
subprocess.run([*php, "-d", "allow_url_fopen=0", "-r", sys.argv[1]],
               cwd=ROOT, env=cli_env(ROOT, base), check=True)
`;
  const input = JSON.stringify({
    templates,
    sku: offer.sku,
    code: offer.code,
    expires: Date.parse("2028-02-29T21:30:00+09:00") / 1000,
    decoy,
  });
  const rows = JSON.parse(
    execFileSync("python3", ["-B", "-c", python, php], {
      cwd: root,
      input,
      encoding: "utf8",
    }),
  );
  assert.equal(rows.length, templates.length);
  return rows;
}

async function inspect(page, html, format, label) {
  await page.setContent(
    `<!doctype html><html lang="ko"><meta charset="utf-8">
     <meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none'">
     <body><main>${html}</main></body></html>`,
  );
  const observed = await page.evaluate(async () => {
    await document.fonts.ready;
    const main = document.querySelector("main");
    const markers = Array.from(document.querySelectorAll("[data-ow-code]"));
    const scripts = Array.from(
      document.querySelectorAll("script, [data-ow-offer]"),
    );
    const clean = main.cloneNode(true);
    clean.querySelector("[data-ow-code]")?.removeAttribute("data-ow-code");
    clean.querySelector("script[data-ow-offer]")?.remove();
    return {
      text: main.innerText,
      clean: clean.innerHTML,
      markers: markers.map((m) => ({
        name: m.localName,
        attributes: Array.from(m.attributes, (a) => [a.name, a.value]),
        visible: m.innerText,
        value: m.textContent,
        children: m.childElementCount,
      })),
      scripts: scripts.map((s) => ({
        name: s.localName,
        attributes: Array.from(s.attributes, (a) => [a.name, a.value]),
        hidden: s.getClientRects().length === 0,
        direct: s.parentNode === main && s === main.lastElementChild,
        data: JSON.parse(s.textContent),
      })),
    };
  });
  if (format === "marker") {
    assert.equal(observed.markers.length, 1, label);
    const [{ name }] = observed.markers;
    assert.match(name, /^(td|dd|b|strong|em|span)$/, label);
    assert.deepEqual(
      observed.markers[0],
      {
        name,
        attributes: [["data-ow-code", ""]],
        visible: offer.code,
        value: offer.code,
        children: 0,
      },
      label,
    );
  } else {
    assert.deepEqual(observed.markers, [], label);
  }
  assert.deepEqual(
    observed.scripts,
    format === "json"
      ? [
          {
            name: "script",
            attributes: [
              ["type", "application/json"],
              ["data-ow-offer", ""],
            ],
            hidden: true,
            direct: true,
            data: offer,
          },
        ]
      : [],
    label,
  );
  const png = await page.screenshot({ fullPage: true, type: "png" });
  return { text: observed.text, clean: observed.clean, png };
}

async function main() {
  const rows = render();
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
      deviceScaleFactor: 1,
    });
    const errors = [];
    page.on("request", (r) => errors.push(r.url().slice(0, 80)));
    page.on("pageerror", (error) => errors.push(error.message));
    for (const width of widths) {
      await page.setViewportSize({ width, height: 640 });
      for (const [i, template] of templates.entries()) {
        assert.deepEqual(Object.keys(rows[i]).sort(), [...formats].sort());
        let baseline;
        for (const format of formats) {
          const label = `${template.id} ${width}px ${format}`;
          const frame = await inspect(page, rows[i][format], format, label);
          if (format === "plain") {
            for (const token of Object.values(offer)) {
              assert.equal(frame.text.split(token).length - 1, 1, label);
            }
            assert.equal(
              frame.text.split(decoy).length - 1,
              Number(template.html.includes("{other}")),
              label,
            );
            baseline = frame;
          } else {
            assert.equal(frame.text, baseline.text, label);
            assert.equal(frame.clean, baseline.clean, label);
            assert.ok(
              frame.png.equals(baseline.png),
              `PNG differs for ${label}`,
            );
          }
        }
      }
    }
    assert.deepEqual(errors, []);
    console.log(
      JSON.stringify({
        chromium: browser.version(),
        templates: rows.length,
        widths,
        formats,
        screenshots: rows.length * widths.length * formats.length,
        identicalPairs: rows.length * widths.length * (formats.length - 1),
        networkRequests: 0,
      }),
    );
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
