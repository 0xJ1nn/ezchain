// SPDX-License-Identifier: AGPL-3.0-or-later
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");

const desktop = path.join(__dirname, "..");
const config = require(path.join(desktop, "package.json"));
const updater = require(path.join(desktop, "updater.cjs"));

test("a newer release is detected and an equal or older one is not", () => {
	assert.equal(updater.isNewer("0.1.0", "0.1.1"), true);
	assert.equal(updater.isNewer("0.1.0", "0.2.0"), true);
	assert.equal(updater.isNewer("0.1.1", "0.1.0"), false);
	assert.equal(updater.isNewer("0.1.0", "0.1.0"), false);
	assert.equal(updater.isNewer("0.2.0-beta.1", "0.2.0"), true);
	assert.equal(updater.isNewer("0.2.0", "0.2.0-beta.1"), false);
});

test("a tampered package fails the feed checksum", () => {
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "ezchain-update-"));
	const file = path.join(dir, "ezCHAIN.zip");
	try {
		fs.writeFileSync(file, "the signed release");
		const expected = updater.sha512Base64(file);
		assert.deepEqual(updater.verifyChecksum(file, expected), { ok: true });

		fs.writeFileSync(file, "the tampered release");
		const refused = updater.verifyChecksum(file, expected);
		assert.equal(refused.ok, false);
		assert.match(refused.reason, /checksum/);

		assert.equal(updater.verifyChecksum(file, "").ok, false);
		assert.equal(updater.verifyChecksum(path.join(dir, "missing.zip"), expected).ok, false);
	} finally {
		fs.rmSync(dir, { recursive: true, force: true });
	}
});

test("the state machine only reaches install after the operator confirms", () => {
	let state = "idle";
	for (const event of ["check", "available", "accept", "done"]) state = updater.transition(state, event);
	assert.equal(state, "downloaded");
	assert.equal(updater.mayInstall(state, false), false);
	assert.equal(updater.mayInstall(state, true), true);
	state = updater.transition(state, "confirm");
	assert.equal(state, "installing");
	assert.throws(() => updater.transition("installing", "check"), /no update transition/);
	assert.equal(updater.normalize("legacy-status"), "idle");
});

test("the update feed is the first-party GitHub Releases host", () => {
	const publish = config.build.publish;
	assert.equal(publish.length, 1);
	assert.equal(publish[0].provider, "github");
	assert.equal(publish[0].owner, "0xJ1nn");
	assert.equal(publish[0].repo, "ezchain");
	assert.ok(config.dependencies["electron-updater"]);
});
