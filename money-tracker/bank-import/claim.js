#!/usr/bin/env node
// One-time setup: exchange a SimpleFIN Setup Token for an Access URL and save it to bank-import/.env.
//   node bank-import/claim.js
// The token is read from a prompt (not the command line), so it doesn't land in your shell history.
// The Access URL is a credential: it's written owner-only, git-ignored, and never printed.

const fs = require("node:fs");
const path = require("node:path");
const readline = require("node:readline/promises");
const { decodeSetupToken } = require("./lib");

const ENV_FILE = path.join(__dirname, ".env");

async function main() {
  if (fs.existsSync(ENV_FILE)) {
    console.log("bank-import/.env already exists. Delete it first if you want to claim a new token.");
    process.exit(1);
  }
  const rl = readline.createInterface({ input: process.stdin, output: process.stdout });
  const token = (await rl.question("Paste your SimpleFIN Setup Token, then press Enter: ")).trim();
  rl.close();
  const claimUrl = decodeSetupToken(token);

  const res = await fetch(claimUrl, { method: "POST", headers: { "Content-Length": "0" } });
  if (!res.ok) {
    console.error(`Claim failed (HTTP ${res.status}). Setup Tokens work only once; create a new one in SimpleFIN Bridge.`);
    process.exit(1);
  }
  const accessUrl = (await res.text()).trim();
  if (!/^https:\/\/[^@\s]+@/.test(accessUrl)) {
    console.error("SimpleFIN returned something unexpected; nothing was saved.");
    process.exit(1);
  }
  fs.writeFileSync(ENV_FILE, `SIMPLEFIN_ACCESS_URL=${accessUrl}\n`, { mode: 0o600 });
  fs.chmodSync(ENV_FILE, 0o600);
  console.log("Saved the Access URL to bank-import/.env (owner-only, git-ignored).");
  console.log("Next: copy bank-import/config.example.json to bank-import/config.local.json and list your stores.");
}

main().catch((err) => {
  console.error(`Claim failed: ${err.message}`);
  process.exit(1);
});
