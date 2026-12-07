// SPDX-License-Identifier: AGPL-3.0-or-later
/** Node-native unit tests for the funding entries behind the Donate popover.

 * Run with `node --test --experimental-strip-types e2e/funding.nodetest.ts`.
 * This file is not a Playwright spec: it opens no browser and reads no address.
 */

import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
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
