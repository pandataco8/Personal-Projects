#!/usr/bin/env node
// Fetch recent card charges from SimpleFIN, keep the ones from stores on your list, and save
// them to a file the app's "Import bank charges" button reads.
//   node bank-import/fetch.js            # skips if it already ran in the last few hours
//   node bank-import/fetch.js --force    # fetch now
// Runs at login and every 12 hours via the LaunchAgent from install-mac.sh.

const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { execFile } = require("node:child_process");
const lib = require("./lib");

const DIR = __dirname;
const ENV_FILE = path.join(DIR, ".env");
const CONFIG_FILE = path.join(DIR, "config.local.json");
const STATE_FILE = path.join(DIR, "state.json");
const DEFAULT_OUTPUT = path.join(os.homedir(), "Downloads", "money-tracker-bank-charges.json");
const MIN_HOURS_BETWEEN_FETCHES = 6; // SimpleFIN asks for no more than a couple of fetches a day

function readJson(file, fallback) {
  try { return JSON.parse(fs.readFileSync(file, "utf8")); } catch { return fallback; }
}

function readAccessUrl() {
  const text = fs.existsSync(ENV_FILE) ? fs.readFileSync(ENV_FILE, "utf8") : "";
  const line = text.split("\n").find((l) => l.startsWith("SIMPLEFIN_ACCESS_URL="));
  return line ? line.slice("SIMPLEFIN_ACCESS_URL=".length).trim() : "";
}

// A macOS notification, so problems (like a bank needing re-login) aren't missed.
function notify(message) {
  if (process.platform !== "darwin") return;
  const safe = message.replace(/["\\]/g, "'").slice(0, 200);
  execFile("osascript", ["-e", `display notification "${safe}" with title "Money Tracker"`], () => {});
}

async function main() {
  const force = process.argv.includes("--force");
  const config = readJson(CONFIG_FILE, null);
  if (!config || !Array.isArray(config.stores) || !config.stores.length) {
    console.log("No stores listed. Copy config.example.json to config.local.json and add your stores.");
    return;
  }
  if (!config.account) {
    console.log('Set "account" in config.local.json to the card to import from (e.g. its bank name).');
    return;
  }
  const accessUrl = readAccessUrl();
  if (!accessUrl) {
    console.log("No SimpleFIN access yet. Run: node bank-import/claim.js");
    return;
  }

  const state = readJson(STATE_FILE, {});
  const now = new Date();
  const hoursSince = state.lastFetch ? (now - new Date(state.lastFetch)) / 3600000 : Infinity;
  if (!force && hoursSince < MIN_HOURS_BETWEEN_FETCHES) {
    console.log(`Fetched ${hoursSince.toFixed(1)}h ago; skipping (use --force to fetch now).`);
    return;
  }

  const days = Number(config.days) || 30;
  const { base, authorization } = lib.parseAccessUrl(accessUrl);
  const start = Math.floor(now.getTime() / 1000) - days * 86400;
  const res = await fetch(`${base}/accounts?start-date=${start}`, { headers: { Authorization: authorization } });
  if (res.status === 403) {
    notify("SimpleFIN access was revoked or expired. Claim a new Setup Token.");
    throw new Error("SimpleFIN refused access (HTTP 403). Claim a new Setup Token.");
  }
  if (!res.ok) throw new Error(`SimpleFIN request failed (HTTP ${res.status}).`);
  const data = await res.json();
  fs.writeFileSync(STATE_FILE, JSON.stringify({ lastFetch: now.toISOString() }) + "\n", { mode: 0o600 });

  const problems = lib.errorMessages(data);
  for (const p of problems) console.log(`SimpleFIN says: ${p}`);
  if (problems.length) notify(`Bank import: ${problems[0]}`);

  const output = config.outputFile ? config.outputFile.replace(/^~(?=\/)/, os.homedir()) : DEFAULT_OUTPUT;
  const previous = readJson(output, { charges: [] });
  const found = lib.selectCharges(data, config);
  const { charges, added } = lib.mergeCharges(previous.charges, found, now);
  fs.mkdirSync(path.dirname(output), { recursive: true });
  fs.writeFileSync(output, JSON.stringify(lib.buildFile(charges, now), null, 2) + "\n", { mode: 0o600 });

  console.log(`${found.length} matching charge(s) in the last ${days} days, ${added} new. Saved ${charges.length} to ${output}`);
  if (added) notify(`${added} new store charge(s) ready. Open the app and click Import bank charges.`);
}

main().catch((err) => {
  console.error(`Bank import failed: ${err.message}`);
  notify(`Bank import failed: ${err.message}`);
  process.exit(1);
});
