// SPDX-License-Identifier: AGPL-3.0-or-later
// Pure update policy for the desktop app: version comparison, package checksum
// verification and the one state machine that decides when an update may
// install. main.cjs wires these to electron-updater; this module imports no
// Electron so the policy is testable without a window.
const crypto = require("node:crypto");
const fs = require("node:fs");

const STATES = ["idle", "checking", "available", "downloading", "downloaded", "installing", "error"];

const TRANSITIONS = {
	idle: { check: "checking" },
	checking: { available: "available", none: "idle", error: "error" },
	available: { accept: "downloading", decline: "idle" },
	downloading: { done: "downloaded", error: "error" },
	downloaded: { confirm: "installing", later: "downloaded", error: "error" },
	installing: {},
	error: { retry: "checking" },
};

function normalize(state) {
	return STATES.includes(state) ? state : "idle";
}

function transition(state, event) {
	const current = normalize(state);
	const next = TRANSITIONS[current][event];
	if (!next) throw new Error(`no update transition from ${current} on ${event}`);
	return next;
}

// Versions are dotted numeric strings from package.json; a prerelease suffix
// sorts before its release. No range syntax: the updater only asks whether the
// published version is newer than the running one.
function parseVersion(version) {
	const [core, ...rest] = String(version).trim().split("-");
	const numbers = core.split(".").map((part) => {
		const value = Number.parseInt(part, 10);
		return Number.isFinite(value) ? value : 0;
	});
	while (numbers.length < 3) numbers.push(0);
	return { numbers, prerelease: rest.length > 0 };
}

function compareVersions(left, right) {
	const a = parseVersion(left);
	const b = parseVersion(right);
	for (let index = 0; index < Math.max(a.numbers.length, b.numbers.length); index += 1) {
		const diff = (a.numbers[index] || 0) - (b.numbers[index] || 0);
		if (diff !== 0) return Math.sign(diff);
	}
	if (a.prerelease !== b.prerelease) return a.prerelease ? -1 : 1;
	return 0;
}

function isNewer(current, candidate) {
	return compareVersions(candidate, current) > 0;
}

function sha512Base64(file) {
	const hash = crypto.createHash("sha512");
	hash.update(fs.readFileSync(file));
	return hash.digest("base64");
}

// electron-updater checks the feed's sha512 while downloading; this is the
// second, independent check before install is offered, so a tampered package is
// refused even if the download path is wrong.
function verifyChecksum(file, expectedBase64) {
	if (!expectedBase64) return { ok: false, reason: "the feed carries no sha512 for this package" };
	if (!fs.existsSync(file)) return { ok: false, reason: "the downloaded package is missing" };
	const actual = sha512Base64(file);
	if (actual !== expectedBase64) {
		return { ok: false, reason: "the downloaded package does not match the feed checksum" };
	}
	return { ok: true };
}

function mayInstall(state, userConfirmed) {
	return normalize(state) === "downloaded" && userConfirmed === true;
}

module.exports = {
	STATES,
	TRANSITIONS,
	normalize,
	transition,
	compareVersions,
	isNewer,
	sha512Base64,
	verifyChecksum,
	mayInstall,
};
