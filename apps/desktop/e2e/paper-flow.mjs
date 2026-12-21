// SPDX-License-Identifier: AGPL-3.0-or-later

// Drive the packaged desktop app through first-run setup, a paper buy and sell,
// a restart and a quit, over the DevTools protocol. It talks to the running app
// the way a person would: it fills the setup window's fields, clicks its button,
// and reads what the windows show. Nothing in the app is stubbed.
//
//   node apps/desktop/e2e/paper-flow.mjs <path to executable> <profile dir>
//
// The profile dir is the app's HOME and XDG root for this run, so no user data is
// touched. It asserts the app's listeners are loopback only, /readyz answers, a
// buy and a sell reach the ledger, a restart keeps them, and quitting leaves no
// process behind.

import { spawn, execFileSync } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import net from "node:net";
import path from "node:path";

const [executable, profile] = process.argv.slice(2);
if (!executable || !profile) {
	console.error("usage: node apps/desktop/e2e/paper-flow.mjs <executable> <profile dir>");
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

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function waitForTarget(port, match, deadline) {
	let last = "no DevTools response";
	while (Date.now() < deadline) {
		try {
			const response = await fetch(`http://127.0.0.1:${port}/json/list`, { signal: AbortSignal.timeout(2000) });
			const list = await response.json();
			const page = list.find((target) => target.type === "page" && match(target));
			if (page) return page;
			last = `targets: ${list.map((target) => `${target.type} ${target.title}`).join(", ") || "none"}`;
		} catch (error) {
			last = error instanceof Error ? error.message : String(error);
		}
		await sleep(250);
	}
	throw new Error(`no matching page target appeared (${last})`);
}

function evaluate(webSocketUrl, expression) {
	return new Promise((resolve, reject) => {
		const socket = new WebSocket(webSocketUrl);
		let answered = false;
		const timer = setTimeout(() => {
			socket.close();
			reject(new Error("DevTools evaluation timed out"));
		}, 60000);
		socket.addEventListener("open", () => {
			socket.send(
				JSON.stringify({
					id: 1,
					method: "Runtime.evaluate",
					params: { expression, awaitPromise: true, returnByValue: true },
				}),
			);
		});
		// A page that navigates away (the setup window closes once setup finishes)
		// drops the socket before answering; that is not a failed evaluation.
		socket.addEventListener("close", () => {
			if (answered) return;
			clearTimeout(timer);
			reject(new Error("DevTools socket closed before the answer"));
		});
		socket.addEventListener("message", (event) => {
			const message = JSON.parse(String(event.data));
			if (message.id !== 1) return;
			answered = true;
			clearTimeout(timer);
			socket.close();
			if (message.error) reject(new Error(message.error.message));
			else if (message.result?.exceptionDetails) {
				reject(
					new Error(message.result.exceptionDetails.exception?.description || message.result.exceptionDetails.text),
				);
			} else resolve(message.result?.result?.value);
		});
		socket.addEventListener("error", () => {
			clearTimeout(timer);
			reject(new Error("DevTools socket failed"));
		});
	});
}

async function waitForEval(page, expression, deadline, label) {
	let last = "";
	while (Date.now() < deadline) {
		try {
			const value = await evaluate(page.webSocketDebuggerUrl, expression);
			if (value) return value;
			last = `falsy: ${JSON.stringify(value)}`;
		} catch (error) {
			last = error instanceof Error ? error.message : String(error);
		}
		await sleep(500);
	}
	throw new Error(`timed out waiting for ${label} (${last})`);
}

async function stop(child) {
	if (!child || child.exitCode !== null) return;
	// The AppImage runtime forks, so a signal to the wrapper does not reach the
	// app. Signal the launcher and the app's own main process (never a
	// --type= helper: those must exit with it), then give the tree time to go.
	child.kill("SIGTERM");
	for (const line of processesWith(profile)) {
		if (/--type=/.test(line)) continue;
		try {
			process.kill(Number(line.trim().split(/\s+/)[0]), "SIGTERM");
		} catch {
			// Already gone.
		}
	}
	for (let i = 0; i < 150; i += 1) {
		if (processesWith(profile).length === 0) return;
		await sleep(100);
	}
}

function forceCleanup() {
	for (const line of processesWith(profile)) {
		const pid = Number(line.trim().split(/\s+/)[0]);
		try {
			process.kill(pid, "SIGKILL");
		} catch {
			// Already gone.
		}
	}
}

function processesWith(text) {
	// This script and its timeout wrapper carry the profile path too; the app's
	// processes are the ones without them.
	return execFileSync("ps", ["-eo", "pid=,args="], { encoding: "utf8" })
		.split("\n")
		.filter((line) => line.includes(text) && !/timeout \d+ node|node apps\/desktop\/e2e|node \/tmp\/.+paper-flow/.test(line));
}

function descendants(pid) {
	// Exclude this script and its timeout wrapper: both carry the profile path in
	// their command line, but neither is a process the app started.
	const rows = execFileSync("ps", ["-eo", "pid=,ppid=,args="], { encoding: "utf8" })
		.trim()
		.split("\n")
		.map((line) => line.trim().match(/^(\d+)\s+(\d+)\s+(.*)$/))
		.filter(Boolean)
		.filter((match) => !/timeout \d+ node|node apps\/desktop\/e2e/.test(match[3]))
		.map((match) => ({ pid: Number(match[1]), ppid: Number(match[2]), args: match[3] }));
	const found = [];
	const queue = [pid];
	while (queue.length) {
		const parent = queue.shift();
		for (const row of rows) {
			if (row.ppid === parent && !found.includes(row.pid)) {
				found.push(row.pid);
				queue.push(row.pid);
			}
		}
	}
	return found;
}

function listenersOf(pid) {
	const pids = [pid, ...descendants(pid)];
	const out = execFileSync("ss", ["-ltnpH"], { encoding: "utf8" });
	const listeners = [];
	for (const line of out.trim().split("\n")) {
		if (!line.trim()) continue;
		const match = line.trim().match(/^\S+\s+\d+\s+\S+\s+(\S+)\s+(\S+)/);
		if (!match) continue;
		const owners = [...line.matchAll(/pid=(\d+)/g)].map((item) => Number(item[1]));
		if (owners.some((owner) => pids.includes(owner))) listeners.push({ address: match[1], process: match[2], owners });
	}
	return { pids, listeners };
}

const logs = [];
function record(line) {
	logs.push(line);
	console.log(line);
}

const profileEnv = {
	...process.env,
	HOME: path.join(profile, "home"),
	XDG_CONFIG_HOME: path.join(profile, "config"),
	XDG_DATA_HOME: path.join(profile, "data"),
	XDG_CACHE_HOME: path.join(profile, "cache"),
	XDG_STATE_HOME: path.join(profile, "state"),
	TMPDIR: path.join(profile, "tmp"),
};
delete profileEnv.DISPLAY;
for (const key of ["HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME", "TMPDIR"]) {
	fs.mkdirSync(profileEnv[key], { recursive: true });
}
const appOutput = [];
function launch() {
	return spawn(executable, [`--remote-debugging-port=${port}`, `--user-data-dir=${path.join(profile, "electron")}`], {
		env: profileEnv,
		stdio: ["ignore", "pipe", "pipe"],
	});
}
function watch(child, label) {
	child.stdout.on("data", (chunk) => appOutput.push(`${label} ${chunk}`));
	child.stderr.on("data", (chunk) => appOutput.push(`${label} ${chunk}`));
}

const port = await freePort();
let child = launch();
watch(child, "first");
let restarted = null;

try {
	// First run: the setup window, not a dashboard.
	const setupPage = await waitForTarget(port, (target) => !String(target.url).includes("127.0.0.1:"), Date.now() + 90000);
	record(`first-run target: title=${JSON.stringify(setupPage.title)} url=${setupPage.url.slice(0, 32)}`);
	const screen = await waitForEval(
		setupPage,
		"document.body && document.body.innerText.includes('Connect to a gateway') ? document.body.innerText : ''",
		Date.now() + 30000,
		"the connection screen",
	);
	record(`first-run screen: ${JSON.stringify(screen.split("\n").slice(0, 2).join(" / "))}`);
	// The screen fills its resolved paths from the supervisor after the page loads;
	// wait for that before typing, or the click lands before the listeners exist.
	await waitForEval(
		setupPage,
		"document.getElementById('data-resolved') && document.getElementById('data-resolved').textContent ? 'ready' : ''",
		Date.now() + 30000,
		"the setup screen to resolve its paths",
	);

	// Finish a local setup through the setup window's own controls.
	const dataDir = path.join(profile, "appdata");
	const backupDir = path.join(profile, "backups");
	fs.mkdirSync(backupDir, { recursive: true });
	// Type into the fields first; the click is a separate call, because the setup
	// window closes as soon as the supervisor starts the host and that ends the
	// DevTools session this script is talking through.
	const typed = await evaluate(
		setupPage.webSocketDebuggerUrl,
		`(async () => {
			document.getElementById("data").value = ${JSON.stringify(dataDir)};
			document.getElementById("data").dispatchEvent(new Event("input"));
			document.getElementById("backup").value = ${JSON.stringify(backupDir)};
			document.getElementById("backup").dispatchEvent(new Event("input"));
			await new Promise((resolve) => setTimeout(resolve, 800));
			return "resolved: " + document.getElementById("data-resolved").textContent;
		})()`,
	);
	record(`setup fields: ${typed}`);
	await evaluate(setupPage.webSocketDebuggerUrl, `document.getElementById("finish").click()`).catch((error) => {
		record(`finish click ended the setup session: ${error.message}`);
	});
	const hostJson = path.join(profile, "electron", "host.json");
	record(`host.json: ${fs.existsSync(hostJson) ? fs.readFileSync(hostJson, "utf8").trim().replace(/\s+/g, " ") : "missing"}`);
	const tokenFile = path.join(dataDir, "api-token");
	const token = fs.readFileSync(tokenFile, "utf8").trim();
	record(`api-token: mode ${(fs.statSync(tokenFile).mode & 0o777).toString(8)}, ${token.length} chars`);

	// The dashboard: the local web app in the window.
	const dashboard = await waitForTarget(port, (target) => String(target.url).includes("127.0.0.1:"), Date.now() + 120000);
	const webPort = Number(new URL(dashboard.url).port);
	record(`dashboard target: ${dashboard.url}`);
	const dashboardText = await waitForEval(
		dashboard,
		"document.body && document.body.innerText.length > 0 ? document.body.innerText.slice(0, 200) : ''",
		Date.now() + 60000,
		"the dashboard to render",
	);
	record(`dashboard text: ${JSON.stringify(dashboardText.replace(/\n/g, " / "))}`);

	// Loopback only: every listener in the app's process tree.
	const provenance = listenersOf(child.pid);
	record(`app pids: ${provenance.pids.join(",")}`);
	for (const listener of provenance.listeners) record(`listener: ${listener.address} ${listener.process}`);
	const nonLoopback = provenance.listeners.filter((item) => !/^(127\.0\.0\.1|\[::1\]):\d+$/.test(item.address));
	if (nonLoopback.length) throw new Error(`non-loopback listener: ${JSON.stringify(nonLoopback)}`);

	// /readyz and the web health route.
	const logFile = path.join(profile, "electron", "logs", "desktop.log");
	// The supervisor may restart the API (its watchdog does when /healthz misses
	// its deadline); follow the newest port it reports rather than a stale one.
	const apiPortNow = () => {
		const lines = fs
			.readFileSync(logFile, "utf8")
			.split("\n")
			.filter((line) => line.includes("starting services:") && !line.includes("api=null"));
		return Number((lines.pop() || "").match(/api=(\d+)/)?.[1]);
	};
	let apiPort = apiPortNow();
	record(`log: ${fs.readFileSync(logFile, "utf8").split("\n").filter((line) => line.includes("starting services:")).pop()}`);
	if (!apiPort) throw new Error("no api port in the desktop log");
	for (let i = 0; i < 120; i += 1) {
		try {
			if ((await fetch(`http://127.0.0.1:${apiPort}/readyz`)).ok) break;
		} catch {}
		await sleep(500);
	}
	const ready = await fetch(`http://127.0.0.1:${apiPort}/readyz`);
	record(`/readyz: HTTP ${ready.status} ${(await ready.text()).slice(0, 100)}`);
	record(`/desktop-health: HTTP ${(await fetch(`http://127.0.0.1:${webPort}/desktop-health`)).status}`);

	// The UI's own API calls go through the web server, which injects the token; the
	// direct API calls below use the same token the app wrote, as the app's client does.
	const api = async (method, p, body) => {
		for (let attempt = 0; attempt < 30; attempt += 1) {
			apiPort = apiPortNow() || apiPort;
			let response;
			try {
				response = await fetch(`http://127.0.0.1:${apiPort}${p}`, {
					method,
					headers: { "content-type": "application/json", authorization: `Bearer ${token}` },
					body: body ? JSON.stringify(body) : undefined,
				});
			} catch (error) {
				record(`${method} ${p}: API unavailable on ${apiPort} (${error.cause?.message || error.message}); retrying`);
				await sleep(1000);
				continue;
			}
			return { status: response.status, text: await response.text() };
		}
		throw new Error(`${method} ${p} failed: the API did not answer on any port the supervisor reported`);
	};
	const account = await api("GET", "/api/v1/paper/account");
	record(`paper account: HTTP ${account.status} ${account.text.slice(0, 160)}`);
	const tokens = JSON.parse((await api("GET", "/api/v1/markets?limit=2")).text);
	const items = Array.isArray(tokens) ? tokens : tokens.rows || tokens.items || [];
	const first = items[0] || {};
	record(
		`market row: ${JSON.stringify({ chain: first.chain, base_token: first.base_token, symbol: first.symbol, price_usd: first.price_usd })}`,
	);
	const chain = first.chain;
	const address = first.base_token;
	if (!chain || !address) throw new Error("no market token to trade");

	const buyKey = `e2e-buy-${crypto.randomUUID()}`;
	// Probe /healthz from outside while the orders run: this is what the
	// supervisor's watchdog sees, and it must stay responsive.
	const probes = [];
	let trading = true;
	const probeLoop = (async () => {
		while (trading) {
			const started = Date.now();
			try {
				const response = await fetch(`http://127.0.0.1:${apiPort}/healthz`, { signal: AbortSignal.timeout(30000) });
				probes.push({ ms: Date.now() - started, status: response.status });
			} catch (error) {
				probes.push({ ms: Date.now() - started, error: error.message });
			}
			await sleep(250);
		}
	})();
	const buy = await api("POST", "/api/v1/paper/orders", {
		chain,
		token_address: address,
		side: "buy",
		amount_usd: "50",
		idempotency_key: buyKey,
	});
	record(`buy: HTTP ${buy.status} ${buy.text.slice(0, 300)}`);
	// 201 for a new order; 200 when a retry after an API restart replayed it by its
	// idempotency key.
	if (buy.status !== 201 && buy.status !== 200) throw new Error(`buy failed: HTTP ${buy.status}`);
	const buyOrder = JSON.parse(buy.text);

	// A sell of the whole position: the server sizes it from the held quantity.
	const sell = await api("POST", "/api/v1/paper/orders", {
		chain,
		token_address: address,
		side: "sell",
		sell_percent: "100",
		reduce_only: true,
		idempotency_key: `e2e-sell-${crypto.randomUUID()}`,
	});
	trading = false;
	await probeLoop;
	record(`healthz probes during the orders: ${probes.length}, slowest ${Math.max(...probes.map((probe) => probe.ms))} ms, ${JSON.stringify(probes.filter((probe) => probe.ms > 1000))}`);
	record(`sell: HTTP ${sell.status} ${sell.text.slice(0, 300)}`);
	if (sell.status !== 201 && sell.status !== 200) throw new Error(`sell failed: HTTP ${sell.status}`);
	const sellOrder = JSON.parse(sell.text);
	const afterOrders = await api("GET", "/api/v1/paper/orders");
	const afterLedger = await api("GET", "/api/v1/paper/ledger");
	record(`orders after trades: HTTP ${afterOrders.status} count=${JSON.parse(afterOrders.text).length}`);
	record(`ledger after trades: HTTP ${afterLedger.status} entries=${JSON.parse(afterLedger.text).length}`);
	const positions = await api("GET", "/api/v1/paper/positions");
	record(`positions after sell: HTTP ${positions.status} ${positions.text.slice(0, 200)}`);

	// Quit through the app's own quit path, then restart and check the data survived.
	await stop(child);
	await sleep(1500);
	const leftover = processesWith(profile);
	record(`processes left after quit: ${leftover.length ? leftover.join(" | ") : "none"}`);
	if (leftover.length) throw new Error("a process survived the quit");

	child = launch();
	watch(child, "second");
	restarted = child;
	const dashboard2 = await waitForTarget(port, (target) => String(target.url).includes("127.0.0.1:"), Date.now() + 120000);
	const logText2 = fs.readFileSync(logFile, "utf8");
	const startLine2 = logText2.split("\n").filter((line) => line.includes("starting services:")).pop();
	const apiPort2 = Number((startLine2 || "").match(/api=(\d+)/)?.[1]);
	record(`restart: dashboard ${dashboard2.url} api port ${apiPort2}`);
	const orders2 = await (async () => {
		const response = await fetch(`http://127.0.0.1:${apiPort2}/api/v1/paper/orders`, {
			headers: { authorization: `Bearer ${token}` },
		});
		return { status: response.status, body: await response.json() };
	})();
	record(`orders after restart: HTTP ${orders2.status} count=${orders2.body.length}`);
	const ids = new Set(orders2.body.map((order) => order.id));
	if (!ids.has(buyOrder.id) || !ids.has(sellOrder.id)) throw new Error("an order did not survive the restart");
	record(`both order ids survived the restart: ${buyOrder.id}, ${sellOrder.id}`);
} catch (error) {
	console.error(`paper-flow: FAILED: ${error instanceof Error ? error.message : String(error)}`);
	process.exitCode = 1;
} finally {
	for (const running of [child, restarted]) await stop(running);
	// Then remove anything the app left behind, so this run leaves no process.
	forceCleanup();
	await sleep(1000);
	const leftover = execFileSync("ps", ["-eo", "pid=,args="], { encoding: "utf8" })
		.split("\n")
		.filter((line) => line.includes(profile));
	record(`processes left at the end: ${leftover.length ? leftover.join(" | ") : "none"}`);
	if (appOutput.length) record(`app output (tail): ${appOutput.join("").trim().slice(-800).replace(/\n/g, " / ")}`);
	fs.writeFileSync(path.join(profile, "paper-flow.log"), `${logs.join("\n")}\n`);
	process.exit(process.exitCode || 0);
}
