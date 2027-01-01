"use strict";
const { DatabaseSync } = require("node:sqlite");
const { mkdirSync, lstatSync, existsSync } = require("node:fs");
const { isAbsolute, join } = require("node:path");

const now = () => Math.floor(Date.now() / 1000);
function requireValue(ok) {
  if (!ok) throw new Error("Invalid configuration or observation");
}
function token(s) {
  requireValue(
    typeof s === "string" &&
      /^[A-Za-z0-9_.-]{1,64}$/.test(s) &&
      s !== "." &&
      s !== "..",
  );
  return s;
}
function number(value, min = 1, max = Number.MAX_SAFE_INTEGER) {
  const n = Number(value);
  requireValue(
    typeof value === "string" &&
      String(n) === value &&
      Number.isSafeInteger(n) &&
      n >= min &&
      n <= max,
  );
  return n;
}
function scope(env) {
  return {
    merchant: token(env.OW_MERCHANT),
    sku: token(env.OW_SKU),
    fee: number(env.OW_DELIVERY_KRW, 0),
  };
}
function atomic(db, task) {
  db.exec("BEGIN IMMEDIATE");
  try {
    const value = task();
    db.exec("COMMIT");
    return value;
  } catch (err) {
    db.exec("ROLLBACK");
    throw err;
  }
}
function openState(directory) {
  requireValue(isAbsolute(directory));
  mkdirSync(directory, { recursive: true, mode: 0o700 });
  function owner(path, dir) {
    const st = lstatSync(path);
    requireValue(
      (dir ? st.isDirectory() : st.isFile()) &&
        (st.mode & 0o077) === 0 &&
        st.uid === process.getuid(),
    );
  }
  owner(directory, true);
  const file = join(directory, "watch.sqlite");
  if (existsSync(file)) owner(file, false);
  const mask = process.umask(0o077);
  let db;
  try {
    db = new DatabaseSync(file);
  } finally {
    process.umask(mask);
  }
  db.exec(`
    PRAGMA busy_timeout=4000;
    CREATE TABLE IF NOT EXISTS feed(id INTEGER PRIMARY KEY CHECK(id=1), binding TEXT NOT NULL, rev INTEGER NOT NULL, priced INTEGER NOT NULL, total INTEGER, stock INTEGER, minimum INTEGER NOT NULL DEFAULT 0, upstream INTEGER, status TEXT);
    CREATE TABLE IF NOT EXISTS deliveries(key TEXT PRIMARY KEY, digest TEXT NOT NULL, until INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS grants(id TEXT PRIMARY KEY, merchant TEXT, sku TEXT, ceiling INTEGER, expires INTEGER, seen INTEGER, announced INTEGER, status TEXT, rule TEXT, target TEXT);
    CREATE TABLE IF NOT EXISTS inbox(id TEXT PRIMARY KEY, version INTEGER, total INTEGER, checked INTEGER, payload TEXT);
  `);
  return db;
}
const feed = (db) => db.prepare("SELECT * FROM feed WHERE id=1").get();
module.exports = {
  now,
  requireValue,
  token,
  number,
  scope,
  atomic,
  openState,
  feed,
};
