// SPDX-License-Identifier: AGPL-3.0-or-later

// Launch a built desktop artifact with an isolated profile, never touching it, and
// read the first-run connection screen through the DevTools protocol. This is the
// evidence that a package starts and reaches the chooser; it is not a substitute
// for a person clicking through it.
//
//   node apps/desktop/e2e/launch-check.mjs <path to .app or its executable>

import { spawn } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";

const EXPECTED = ["Connect to a gateway", "Local", "Remote", "SSH"];
const artifact = process.argv[2];
if (!artifact) {
	console.error("usage: node apps/desktop/e2e/launch-check.mjs <path to .app or its executable>");
	process.exit(2);
}
const executable = artifact.endsWith(".app")
	? path.join(artifact, "Contents", "MacOS", "ezchain")
	: artifact;
if (!fs.existsSync(executable)) {
	console.error(`launch-check: no executable at ${executable}`);
	process.exit(2);
}

function freePort() {
	return new Promise((resolve, reject) => {
		const server = net.createServer();
		server.once("error", reject);
		server.listen(0, "127.0.0.1", () => {
			const address = server.address();
			const port = typeof address === "object" && address ? address.port : null;
			server.close(() => (port ? resolve(port) : reject(new Error("no port"))));
		});
	});
}

function sleep(ms) {
	return new Promise((resolve) => setTimeout(resolve, ms));
}

async function waitForPage(port, deadline) {
	let last = "no DevTools response";
	while (Date.now() < deadline) {
		try {
			const response = await fetch(`http://127.0.0.1:${port}/json/list`, {
				signal: AbortSignal.timeout(2000),
			});
			const targets = await response.json();
			const page = targets.find((target) => target.type === "page" && target.webSocketDebuggerUrl);
			if (page) return page;
			last = `targets: ${targets.map((target) => target.type).join(", ") || "none"}`;
		} catch (error) {
			last = error instanceof Error ? error.message : String(error);
		}
		await sleep(250);
	}
	throw new Error(`no page target appeared (${last})`);
}

async function waitForText(webSocketUrl, expression, deadline) {
	let last = "";
	while (Date.now() < deadline) {
		try {
			const value = await evaluate(webSocketUrl, expression);
			// The page fills its options after it loads, so wait for all of them: the title
			// alone is still the static shell. A text that never completes is reported below.
			if (EXPECTED.every((item) => String(value).includes(item))) return value;
			last = String(value).slice(0, 400);
		} catch (error) {
			last = error instanceof Error ? error.message : String(error);
		}
		await sleep(500);
	}
	throw new Error(`the connection screen never rendered (last body: ${last})`);
}

function evaluate(webSocketUrl, expression) {
	return new Promise((resolve, reject) => {
		const socket = new WebSocket(webSocketUrl);
		const timer = setTimeout(() => {
			socket.close();
			reject(new Error("DevTools evaluation timed out"));
		}, 10000);
		socket.addEventListener("open", () => {
			socket.send(
				JSON.stringify({
					id: 1,
					method: "Runtime.evaluate",
					params: { expression, returnByValue: true },
				}),
			);
		});
		socket.addEventListener("message", (event) => {
			const message = JSON.parse(String(event.data));
			if (message.id !== 1) return;
			clearTimeout(timer);
			socket.close();
			if (message.error) reject(new Error(message.error.message));
			else resolve(message.result?.result?.value);
		});
		socket.addEventListener("error", () => {
			clearTimeout(timer);
			reject(new Error("DevTools socket failed"));
		});
	});
}

async function stop(child) {
	if (!child || child.exitCode !== null) return;
	child.kill("SIGTERM");
	for (let i = 0; i < 50 && child.exitCode === null; i += 1) await sleep(100);
	if (child.exitCode === null) child.kill("SIGKILL");
}

const profile = fs.mkdtempSync(path.join(os.tmpdir(), "ezchain-launch-"));
const port = await freePort();
const child = spawn(executable, [`--remote-debugging-port=${port}`, `--user-data-dir=${profile}`], {
	env: { ...process.env, HOME: profile },
	stdio: ["ignore", "pipe", "pipe"],
});
let output = "";
child.stdout.on("data", (chunk) => (output += chunk));
child.stderr.on("data", (chunk) => (output += chunk));

try {
	const page = await waitForPage(port, Date.now() + 90000);
	// The setup page fills its fields from the supervisor after it loads; read it
	// only once that has happened, or the body is still the static shell.
	const text = await waitForText(page.webSocketDebuggerUrl, "document.body ? document.body.innerText : ''", Date.now() + 30000);
	for (const expected of EXPECTED) {
		if (!String(text).includes(expected)) {
			throw new Error(`connection screen is missing ${JSON.stringify(expected)}; page text: ${String(text).slice(0, 400)}`);
		}
	}
	// The profile must be the throwaway one, or the launch could have read or
	// written the operator's real configuration.
	const log = path.join(profile, "logs", "desktop.log");
	const isolated = fs.existsSync(log);
	if (!isolated) throw new Error(`the app did not use the isolated profile at ${profile}`);
	console.log(`launch-check: ok: ${path.basename(artifact)} started and reached the connection screen`);
	console.log(`launch-check: page shows ${EXPECTED.map((item) => JSON.stringify(item)).join(", ")}`);
	console.log(`launch-check: isolated profile ${profile}`);
} catch (error) {
	console.error(`launch-check: FAILED: ${error instanceof Error ? error.message : String(error)}`);
	if (output.trim()) console.error(`launch-check: app output:\n${output.trim().slice(-2000)}`);
	process.exitCode = 1;
} finally {
	await stop(child);
	fs.rmSync(profile, { recursive: true, force: true });
	// Electron's helpers can keep the inherited pipes open after the app is gone.
	process.exit(process.exitCode || 0);
}
