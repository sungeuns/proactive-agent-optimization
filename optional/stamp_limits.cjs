"use strict";
// Exploratory cap sweep after inspecting the original experiment.
require("./stamp.cjs")
  .run(true)
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
