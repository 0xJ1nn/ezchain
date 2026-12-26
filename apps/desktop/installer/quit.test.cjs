// SPDX-License-Identifier: AGPL-3.0-or-later
// Runs the real supervisor in a child process with a stand-in for Electron and for `ssh`,
// then quits it the way Electron does and looks at the process table.
const assert = require("node:assert/strict");
const { spawn, spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");

const main = path.join(__dirname, "..", "main.cjs");

const HARNESS = `
const Module = require("node:module");
const { EventEmitter } = require("node:events");
const nothing = () => new Proxy(function () {}, {
	get: (_t, key) => (key === "then" || typeof key === "symbol" ? undefined : nothing()),
	apply: () => nothing(),
	construct: () => nothing(),
});
const app = Object.assign(new EventEmitter(), {
	isPackaged: false,
	setName() {}, setAppUserModelId() {},
	getName: () => "ezCHAIN", getVersion: () => "0.0.0",
	getPath: () => process.env.TEST_HOME,
	requestSingleInstanceLock: () => true,
	whenReady: () => Promise.resolve(),
	exit: (code) => process.exit(code),
	quit: () => app.emit("before-quit", { preventDefault() {} }),
});
const electron = new Proxy({ app }, { get: (t, key) => t[key] || nothing() });
const load = Module._load;
Module._load = function (name, ...rest) {
	if (name === "electron") return electron;
	if (name === "electron-updater") return { autoUpdater: nothing() };
	return load.call(this, name, ...rest);
};
process.on("SIGTERM", () => app.quit());
require(process.env.TEST_MAIN);
`;

// An exited process keeps its pid until its parent collects it, and in a container whose PID 1
// never does, signal 0 still succeeds. So a zombie counts as ended.
function alive(pid) {
	try {
		process.kill(pid, 0);
	} catch {
		return false;
	}
	if (process.platform === "linux") {
		try {
			const stat = fs.readFileSync(`/proc/${pid}/stat`, "utf8");
			return stat.slice(stat.lastIndexOf(")") + 2)[0] !== "Z";
		} catch (error) {
			if (error.code === "ENOENT" || error.code === "ESRCH") return false;
			throw error;
		}
	}
	const { stdout } = spawnSync("ps", ["-o", "stat=", "-p", String(pid)], { encoding: "utf8" });
	return !stdout.trim().startsWith("Z");
}

async function until(check, what) {
	for (let i = 0; i < 100; i++) {
		const value = check();
		if (value) return value;
		await new Promise((resolve) => setTimeout(resolve, 100));
	}
	throw new Error(`timed out waiting for ${what}`);
}

test("quitting the app ends its ssh tunnel", { skip: process.platform === "win32" }, async () => {
	const home = fs.mkdtempSync(path.join(os.tmpdir(), "ezchain-quit-"));
	const pidFile = path.join(home, "ssh.pid");
	fs.writeFileSync(path.join(home, "ssh"), `#!/bin/sh\necho $$ > "${pidFile}"\nexec sleep 60\n`, {
		mode: 0o755,
	});
	const key = path.join(home, "test-key");
	fs.writeFileSync(key, "not a key\n", { mode: 0o600 });
	fs.writeFileSync(
		path.join(home, "host.json"),
		JSON.stringify({ role: "ssh", ssh: { host: "host.invalid", user: "tester", keyPath: key } }),
	);
	let output = "";
	const supervisor = spawn(process.execPath, ["-e", HARNESS], {
		env: { ...process.env, PATH: `${home}:${process.env.PATH}`, TEST_HOME: home, TEST_MAIN: main },
	});
	supervisor.stdout.on("data", (chunk) => (output += chunk));
	supervisor.stderr.on("data", (chunk) => (output += chunk));
	let tunnel = 0;
	try {
		tunnel = await until(
			() => fs.existsSync(pidFile) && Number(fs.readFileSync(pidFile, "utf8")),
			"the tunnel to start",
		).catch((error) => assert.fail(`${error.message}\n${output}`));
		assert.ok(alive(tunnel));
		const exited = new Promise((resolve) => supervisor.once("exit", resolve));
		supervisor.kill("SIGTERM");
		assert.equal(await exited, 0, output);
		await until(() => !alive(tunnel), `ssh pid ${tunnel} to end after the app quit`);
	} finally {
		supervisor.kill("SIGKILL");
		if (tunnel && alive(tunnel)) process.kill(tunnel, "SIGKILL");
		fs.rmSync(home, { recursive: true, force: true });
	}
});
