// SPDX-License-Identifier: AGPL-3.0-or-later
"use strict";

// The redial loop: an unreachable host is retried every 30 s and its state is
// reported, a success stops the loop, and the state it reports carries no
// credential. The timers are fake, so these tests pin the schedule instead of
// sleeping through it.

const assert = require("node:assert/strict");
const test = require("node:test");
const sender = require("../../sender.js");

function fakeTimers() {
	const scheduled = [];
	return {
		scheduled,
		timers: {
			set: (fn, ms) => {
				const timer = {
					ms,
					fn: () => {
						const index = scheduled.indexOf(timer);
						if (index >= 0) scheduled.splice(index, 1);
						fn();
					},
				};
				scheduled.push(timer);
				return timer;
			},
			clear: (timer) => {
				const index = scheduled.indexOf(timer);
				if (index >= 0) scheduled.splice(index, 1);
			},
		},
	};
}

function settle() {
	return new Promise((resolve) => setImmediate(resolve));
}

test("the redial interval is 30 seconds", () => {
	assert.equal(sender.REDIAL_INTERVAL_MS, 30000);
});

test("a lost host is retried every 30 s and a success stops the retries", async () => {
	const { scheduled, timers } = fakeTimers();
	const states = [];
	let attempts = 0;
	let down = true;
	const redial = new sender.RedialController({
		attempt: async () => {
			attempts += 1;
			if (down) throw new Error("connection refused");
			return "http://127.0.0.1:9999";
		},
		onState: (state) => states.push(state),
		timers,
	});

	redial.markLost(new Error("connection refused"));
	assert.equal(redial.snapshot().state, "unreachable");
	assert.equal(redial.snapshot().nextRetryInMs, 30000);
	assert.equal(scheduled.length, 1);
	assert.equal(scheduled[0].ms, 30000);

	scheduled[0].fn();
	await settle();
	assert.equal(attempts, 1);
	assert.equal(redial.snapshot().state, "unreachable");
	assert.equal(scheduled.length, 1, "a failed retry schedules the next one at the same interval");
	assert.equal(scheduled[0].ms, 30000);

	down = false;
	scheduled[0].fn();
	await settle();
	assert.equal(attempts, 2);
	assert.equal(redial.snapshot().state, "connected");
	assert.equal(redial.snapshot().url, "http://127.0.0.1:9999");
	assert.equal(redial.snapshot().attempts, 0);
	assert.equal(scheduled.length, 0, "a success leaves no pending retry");
	assert.ok(states.some((state) => state.state === "retrying"), "the retry itself is reported");
	redial.stop();
});

test("a second loss while unreachable keeps one retry scheduled", () => {
	const { scheduled, timers } = fakeTimers();
	const redial = new sender.RedialController({ attempt: async () => "", timers });

	redial.markLost(new Error("down"));
	redial.markLost(new Error("still down"));
	assert.equal(scheduled.length, 1);
	assert.equal(redial.snapshot().attempts, 1, "a repeat mark does not count as another attempt");
});

test("stopping cancels the pending retry", () => {
	const { scheduled, timers } = fakeTimers();
	const redial = new sender.RedialController({ attempt: async () => "", timers });

	redial.markLost(new Error("down"));
	assert.equal(scheduled.length, 1);
	redial.stop();
	assert.equal(scheduled.length, 0);
});

test("the reported state carries no credential or key material", () => {
	const state = sender.connectionTransition(sender.initialConnectionState("https://host.example"), {
		type: "lost",
		error: "host returned HTTP 503",
	});
	assert.deepEqual(Object.keys(state).sort(), ["attempts", "error", "nextRetryInMs", "state", "url"]);
	assert.equal(state.error, "host returned HTTP 503");
	assert.equal(state.url, "https://host.example");
});
