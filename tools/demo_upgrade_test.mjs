// Priority 5: a real v0.1.1 browser database upgrading to the current demo.
//
// The browser demo keeps the whole SQLite file in IndexedDB. This script serves the real v0.1.1
// files (git 681e568), creates a goal in headless Chrome so v0.1.1 writes its database, then swaps
// the same origin over to the current docs and reloads with the same Chrome profile. Nothing about
// the old database is hand-built: it is the file v0.1.1 itself wrote.
//
// Run it from a directory that has puppeteer-core installed (for example /tmp/pup):
//   cp tools/demo_upgrade_test.mjs /tmp/pup/ && cd /tmp/pup && node demo_upgrade_test.mjs
import puppeteer from "puppeteer-core";
import { execFileSync, spawn } from "child_process";
import crypto from "crypto";
import fs from "fs";
import path from "path";

const REPO = "/downloads/eon";
const OLD = "681e568"; // v0.1.1, the release the live demo ran before v0.1.2
const DIR = "/tmp/eon-upgrade-docs";
const PORT = 8765;
const URL = `http://localhost:${PORT}/index.html`;
const PROFILE = "/tmp/chrome-upgrade";
const FILES = ["index.html", "worker.js", "eon_bundle.json"];
const say = (...a) => console.log(...a);

function serveOld() {
  fs.mkdirSync(DIR, { recursive: true });
  for (const f of FILES) {
    fs.writeFileSync(path.join(DIR, f), execFileSync("git", ["show", `${OLD}:docs/${f}`], { cwd: REPO, maxBuffer: 1 << 28 }));
  }
  say(`# served ${OLD}:docs/{${FILES.join(",")}} in ${DIR}`);
}

function serveNew() {
  for (const f of FILES) fs.copyFileSync(path.join(REPO, "docs", f), path.join(DIR, f));
  say(`# served the current docs/{${FILES.join(",")}} on the same origin`);
}

serveOld();
const server = spawn("python3", ["-m", "http.server", String(PORT), "--directory", DIR], { stdio: "ignore" });
await new Promise((r) => setTimeout(r, 800));

async function openPage() {
  const browser = await puppeteer.launch({
    executablePath: "/usr/bin/google-chrome", headless: "new", userDataDir: PROFILE,
    args: ["--no-sandbox", "--disable-gpu"],
  });
  const page = await browser.newPage();
  await page.setViewport({ width: 800, height: 1300 });
  const errors = [];
  page.on("console", (m) => { if (m.type() === "error") errors.push("console: " + m.text()); });
  page.on("pageerror", (e) => errors.push("pageerror: " + e.message));
  await page.goto(URL, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => !document.getElementById("start").disabled, { timeout: 240000 });
  return { browser, page, errors };
}

// Run a command through a worker of whatever bundle this page serves (used for v0.1.1, which has no
// console hook). Same protocol the page itself uses.
async function workerStatus(page) {
  return page.evaluate(() => new Promise((res, rej) => {
    const w = new Worker("worker.js", { type: "module" });
    const out = {};
    w.onmessage = (e) => {
      const d = e.data;
      if (!d.ok) { w.terminate(); rej(new Error(d.error)); return; }
      if (d.info) { out.info = d.info; w.postMessage({ id: 2, cmd: "run", argv: ["--json", "status"] }); return; }
      if (d.res) { out.res = d.res; w.terminate(); res(out); }
    };
    w.onerror = (e) => { w.terminate(); rej(new Error(String(e.message))); };
    w.postMessage({ id: 1, cmd: "init" });
  }));
}

async function storedBytes(page) {
  return page.evaluate(() => new Promise((res, rej) => {
    const r = indexedDB.open("eon-demo", 1);
    r.onupgradeneeded = () => r.result.createObjectStore("kv");
    r.onsuccess = () => {
      const q = r.result.transaction("kv").objectStore("kv").get("eon.db");
      q.onsuccess = () => res(q.result ? Array.from(new Uint8Array(q.result)) : null);
      q.onerror = () => rej(q.error);
    };
    r.onerror = () => rej(r.error);
  }));
}

let failed = 0;
function check(label, ok, detail) {
  say(`${ok ? "PASS" : "FAIL"}  ${label}${detail === undefined ? "" : "  -> " + detail}`);
  if (!ok) failed += 1;
}

try {
  // ---- phase 1: the real v0.1.1 page writes a real v0.1.1 database
  fs.rmSync(PROFILE, { recursive: true, force: true });
  let { browser, page, errors } = await openPage();
  say(`\n# PHASE 1 (v0.1.1 page)\nstatus line: ${await page.$eval("#status", (e) => e.textContent)}`);
  const oldStatus = JSON.parse((await workerStatus(page)).res.out);
  say(`v0.1.1 status: version ${oldStatus.version}, schema_version ${oldStatus.schema_version}`);
  check("the page is the demo as published at " + OLD, oldStatus.version === "0.1.0", "its bundle self-reports " + oldStatus.version)
  check("its database is schema version 1", oldStatus.schema_version === 1, oldStatus.schema_version);
  await page.click("#start");
  await page.waitForFunction(() => document.getElementById("firstReport").textContent.includes("Needs you"), { timeout: 120000 });
  const oldReport = await page.$eval("#firstReport", (e) => e.innerText);
  say(`v0.1.1 first report:\n${oldReport}`);
  const bytes1 = await storedBytes(page);
  const h1 = crypto.createHash("sha256").update(Buffer.from(bytes1)).digest("hex");
  say(`stored database from v0.1.1: ${bytes1.length} bytes, sha256 ${h1}`);
  await page.screenshot({ path: "/downloads/eon-upgrade-1-v011.png", fullPage: true });
  check("v0.1.1 errors", errors.length === 0, JSON.stringify(errors));
  await browser.close();

  // ---- phase 2: same origin, same profile, current code
  serveNew();
  ({ browser, page, errors } = await openPage());
  say(`\n# PHASE 2 (current page, same profile)\nstatus line: ${await page.$eval("#status", (e) => e.textContent)}`);
  const status = JSON.parse((await page.evaluate(async () => (await window.eon("--json", "status")).out)));
  say(`status: ${JSON.stringify(status)}`);
  check("the page is the current version", status.version === "0.1.4", status.version);
  check("the database migrated to schema version 5", status.schema_version === 5, status.schema_version);
  check("the chain still verifies after the upgrade", status.audit_chain_ok === true, status.audit_chain_ok);
  check("the page says it restored the saved goals", (await page.$eval("#status", (e) => e.textContent)).includes("Restored your saved goals"));

  const goals = JSON.parse((await page.evaluate(async () => (await window.eon("--json", "goal", "list")).out)));
  say(`goals after upgrade: ${JSON.stringify(goals.map((g) => ({ id: g.id, state: g.state, text: g.text })))}`);
  check("the v0.1.1 goal survived the upgrade", goals.length === 1 && goals[0].text.includes("Watch Hacker News"));
  const gid = goals[0].id;
  const reps = JSON.parse((await page.evaluate(async (gid) => (await window.eon("--json", "report", gid)).out, gid)));
  say(`reports after upgrade: ${reps.length}`);
  check("its v0.1.1 report survived", reps.length === 1 && reps[0].found.includes("First look"));

  const tick = JSON.parse((await page.evaluate(async (gid) => (await window.eon("--json", "tick", "--goal", gid, "--force")).out, gid)));
  say(`a forced tick on the upgraded database:\n${tick.reports[0].did}\n${tick.reports[0].found}`);
  check("a tick runs on the upgraded database", !!tick.reports[0].did);
  const res = JSON.parse((await page.evaluate(async (gid) => (await window.eon("--json", "resume", gid)).out, gid)));
  say(`resume on the upgraded database: ${JSON.stringify({ ok: res.ok, finding: res.finding, folder: res.folder })}`);
  check("the goal folder agrees with the ledger after the upgrade", res.ok === true, res.finding);
  const ev = JSON.parse((await page.evaluate(async () => (await window.eon("--json", "evidence", "stats")).out)));
  say(`evidence in the browser: ${JSON.stringify(ev)}`);
  check("the post-upgrade tick keeps its own evidence", ev.count >= 1, ev.count);
  await page.screenshot({ path: "/downloads/eon-upgrade-2-current.png", fullPage: true });
  check("current-page errors", errors.length === 0, JSON.stringify(errors));
  await browser.close();
} finally {
  server.kill();
}
say(`\n${failed === 0 ? "ALL CHECKS PASSED" : failed + " CHECK(S) FAILED"}`);
process.exit(failed === 0 ? 0 : 1);
