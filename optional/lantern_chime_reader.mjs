// Observe normalized UTC fields. Resolve only the two local, pinned ESM builds.
import fs from "node:fs";
import node from "../artifacts/lantern-chime-reader/node_modules/node-ical/node-ical.js";
import ICAL from "../artifacts/lantern-chime-reader/node_modules/ical.js/dist/ical.js";

const { inputs, boundary } = JSON.parse(fs.readFileSync(0, "utf8"));
function adjacent(text) {
  const [event] = Object.values(node.sync.parseICS(text)).filter(
    (e) => e.type === "VEVENT",
  );
  const start = event.start.getTime();
  return [
    [-60000, 0],
    [0, 60000],
    [-60000, -1],
    [1, 60000],
  ].map(([a, b]) =>
    node
      .expandRecurringEvent(event, {
        from: new Date(start + a),
        to: new Date(start + b),
      })
      .map((instance) => [
        instance.event.status,
        instance.event.sequence,
        instance.start.toISOString(),
      ]),
  );
}
function parse(text) {
  const indexed = Object.values(node.sync.parseICS(text))
    .filter((e) => e.type === "VEVENT")
    .map((e) => [
      e.uid,
      e.sequence,
      e.dtstamp.toISOString(),
      e.start.toISOString(),
      e.status,
      e.summary,
      e.end.toISOString(),
    ]);
  const list = new ICAL.Component(ICAL.parse(text))
    .getAllSubcomponents("vevent")
    .map((component) => {
      const e = new ICAL.Event(component);
      const prop = (name) => component.getFirstPropertyValue(name);
      return [
        e.uid,
        prop("sequence"),
        prop("dtstamp").toJSDate().toISOString(),
        e.startDate.toJSDate().toISOString(),
        prop("status"),
        e.summary,
        e.endDate.toJSDate().toISOString(),
      ];
    });
  return [indexed, list];
}
process.stdout.write(
  JSON.stringify({
    version: process.version,
    zone: Intl.DateTimeFormat().resolvedOptions().timeZone,
    observed: inputs.map(parse),
    adjacent: boundary.map(adjacent),
  }),
);
