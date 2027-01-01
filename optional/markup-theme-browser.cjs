// Match the same store and deadlines across two isolated, installed reading tools.
"use strict";
const assert = require("node:assert/strict");
const { gateway, runStore, shopSession } = require("./markup-live-browser.cjs");
const { withReader, phase } = require("./markup-channel-browser.cjs");
const { variants } = require("./markup-shape-browser.cjs");

const themes = [
  "ipsum",
  "twentytwentythree",
  "twentytwentyfour",
  "twentytwentyfive",
];
const plans = {
  "short-sale": "HHP",
  "long-sale": "HHP",
  "brief-sale": "HPH",
  "long-postage": "HHL",
  "brief-postage": "HLH",
  never: "HHH",
  revoke: "HHP",
  expiry: "HHP",
  stale: "HHL",
};
const arms = ["A", "B", "F", "D"];
const methods = ["markdown", "hermes"].flatMap((mode) =>
  arms.map((k) => mode + k),
);
const reads = arms.length * (Object.keys(plans).length * 3 - 1);

function publish(theme, listing, name, step) {
  // PHP also checks wp_get_theme() in the process that actually renders this document.
  const classes = listing.pages.B.match(
    /<body\b[^>]*\bclass="([^"]*)"/,
  )?.[1]?.split(/\s+/);
  assert(classes?.includes("wp-theme-" + theme), "Unexpected theme class");
  const { pages, sentence, notice } = variants(
    listing,
    name,
    step,
    name === "short-sale" ? 1 : 37,
  );
  return {
    pages: Object.fromEntries(arms.map((k) => [k, pages[k]])),
    sentence,
    notice,
  };
}

async function experiment(theme, run) {
  assert(themes.includes(theme) && ["first", "repeat"].includes(run));
  const study = { methods, themed: true, publish: publish.bind(null, theme) };
  return withReader(
    (openclaw) =>
      withReader(
        (hermes) => {
          const extract = (command) =>
            command.mode === "hermes" ? hermes(command) : openclaw(command);
          return shopSession(
            (ask) =>
              gateway((home, observe) =>
                runStore(run, ask, home, observe, {
                  plans,
                  methods,
                  key: "channel",
                  extras: { theme },
                  planPath: "research/markup-theme-plan.ko.md",
                  observePhase: (...args) => phase(extract, ...args, study),
                }),
              ),
            theme,
          );
        },
        reads,
        "hermes",
      ),
    reads,
  );
}
if (require.main === module) {
  assert.equal(process.argv.length, 4);
  experiment(...process.argv.slice(2))
    .then((data) => console.log(JSON.stringify(data)))
    .catch((err) => {
      console.error(err);
      process.exitCode = 1;
    });
}
module.exports = { publish, plans, themes, methods };
