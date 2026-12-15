// SPDX-License-Identifier: AGPL-3.0-or-later
/** Node-native unit tests for the funding entries behind the Donate popover.

 * Run with `node --test --experimental-strip-types e2e/funding.nodetest.ts`.
 * This file is not a Playwright spec: it opens no browser and reads no address.
 */

import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { cpSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "../../..");
const funding = await import("../lib/funding.ts");

const EMPTY = { github: "", wallets: {} };

test("an empty config shows Not set yet for every row with copy and QR disabled", () => {
	const rows = funding.donateRows(EMPTY);
	assert.deepEqual(
		rows.map((row: { key: string }) => row.key),
		["solana", "evm", "bitcoin"],
	);
	for (const row of rows) {
		assert.equal(row.label, "Not set yet", row.key);
		assert.equal(row.address, "", row.key);
		assert.equal(row.short, "", row.key);
		assert.equal(row.copyDisabled, true, row.key);
		assert.equal(row.qrDisabled, true, row.key);
	}
});

test("an empty config leaves the sponsors entry closed", () => {
	const sponsors = funding.sponsorsEntry(EMPTY);
	assert.equal(sponsors.label, "Not set up yet");
	assert.equal(sponsors.url, "");
	assert.equal(sponsors.openDisabled, true);
});

test("a set address enables copy and shortens the label, and QR needs its image", () => {
	const [solana] = funding.donateRows({
		github: "",
		wallets: { solana: { address: "So11111111111111111111111111111111111111112", qr: "" } },
	});
	assert.equal(solana.label, "So11…1112");
	assert.equal(solana.copyDisabled, false);
	assert.equal(solana.qrDisabled, true);

	const [withQr] = funding.donateRows({
		github: "",
		wallets: { solana: { address: "So11111111111111111111111111111111111111112", qr: "/brand/funding/solana.svg" } },
	});
	assert.equal(withQr.qr, "/brand/funding/solana.svg");
	assert.equal(withQr.qrDisabled, false);
});

test("a set sponsors account opens its GitHub Sponsors page", () => {
	const sponsors = funding.sponsorsEntry({ github: "ezchain", wallets: {} });
	assert.equal(sponsors.label, "@ezchain");
	assert.equal(sponsors.url, "https://github.com/sponsors/ezchain");
	assert.equal(sponsors.openDisabled, false);
});

test("the generated funding files and the documents match config/funding.json", () => {
	execFileSync(process.execPath, [join(root, "tools/build-funding.mjs"), "--check"], {
		cwd: root,
		stdio: "pipe",
	});
});

// The refusal paths run against a throwaway copy of the tree: the script finds
// its root from its own location, so a copy under a temp dir is a safe repo.
function sandbox() {
	const dir = mkdtempSync(join(tmpdir(), "ezchain-funding-"));
	const files = [
		"tools/build-funding.mjs",
		"config/funding.json",
		".github/FUNDING.yml",
		"apps/web/lib/funding.generated.ts",
		"README.md",
		"docs/FUNDING.md",
		"docs/RELEASES.md",
	];
	for (const rel of files) cpSync(join(root, rel), join(dir, rel), { recursive: true });
	return dir;
}

function check(dir: string) {
	return spawnSync(process.execPath, [join(dir, "tools/build-funding.mjs"), "--check"], { encoding: "utf8" });
}

test("the funding check refuses a bad wallet, a stale file and a document that stopped naming the config", () => {
	const clean = sandbox();
	assert.equal(check(clean).status, 0);

	const shape = sandbox();
	const configPath = join(shape, "config/funding.json");
	const config = JSON.parse(readFileSync(configPath, "utf8"));
	config.wallets.solana = { address: 1, qr: "" };
	writeFileSync(configPath, JSON.stringify(config));
	const shapeRun = check(shape);
	assert.equal(shapeRun.status, 1);
	assert.match(shapeRun.stderr, /wallets\.solana needs string address and qr fields/);

	const orphanQr = sandbox();
	const orphanPath = join(orphanQr, "config/funding.json");
	const orphan = JSON.parse(readFileSync(orphanPath, "utf8"));
	orphan.wallets.solana = { address: "", qr: "/brand/funding/solana.svg" };
	writeFileSync(orphanPath, JSON.stringify(orphan));
	const orphanRun = check(orphanQr);
	assert.equal(orphanRun.status, 1);
	assert.match(orphanRun.stderr, /wallets\.solana has a QR but no address/);

	const stale = sandbox();
	const stalePath = join(stale, ".github/FUNDING.yml");
	writeFileSync(stalePath, readFileSync(stalePath, "utf8") + "patched: true\n");
	const staleRun = check(stale);
	assert.equal(staleRun.status, 1);
	assert.match(staleRun.stderr, /stale funding file: \.github\/FUNDING\.yml/);

	const unnamed = sandbox();
	const readmePath = join(unnamed, "README.md");
	writeFileSync(readmePath, readFileSync(readmePath, "utf8").replaceAll("config/funding.json", "the funding file"));
	const unnamedRun = check(unnamed);
	assert.equal(unnamedRun.status, 1);
	assert.match(unnamedRun.stderr, /funding: README\.md does not name config\/funding\.json/);
});
