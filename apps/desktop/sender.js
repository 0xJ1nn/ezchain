// SPDX-License-Identifier: AGPL-3.0-or-later
"use strict";

// The remote surface is a view, not a participant. This module is the whole boundary:
// it decides what a shell may ask a host it did not start, and it renders the read-only
// page that displays the answers. It also holds the first-run setup decisions and the
// consistent-copy backup as pure functions over paths, so both the refusal paths and the
// setup can be tested with the platform's plain test runner. Nothing here imports Electron.

const fs = require("node:fs");
const path = require("node:path");

const ALLOWED_METHODS = Object.freeze(["GET", "HEAD"]);

// Only server-computed read models a workstation view needs. Approvals, execution, key
// management, plugin reload, mode changes and metrics are deliberately absent; a GET to
// them is refused just as a write method is. Each number stays computed by the host.
const READ_PATH_PREFIXES = Object.freeze([
	"/healthz",
	"/api/v1/agent/state",
	"/api/v1/agent/capabilities",
	"/api/v1/paper/account",
	"/api/v1/paper/positions",
	"/api/v1/paper/orders",
	"/api/v1/paper/fills",
	"/api/v1/paper/ledger",
	"/api/v1/paper/alerts",
	"/api/v1/system/kill-switch",
]);

// A shell sends no credential of its own. Any header that could carry the local
// deployment token, a venue key or a session cookie is dropped before a request leaves
// the process, even if a caller supplies one.
const CREDENTIAL_HEADER = /(authorization|cookie|token|secret|credential|api[-_]?key)/i;

class RemoteRequestDenied extends Error {
	constructor(code, message) {
		super(message);
		this.name = "RemoteRequestDenied";
		this.code = code;
	}
}

function deny(code, message) {
	throw new RemoteRequestDenied(code, message);
}

// A remote host is HTTPS. The one exception is the SSH tunnel's own loopback
// origin: ssh forwards to http://127.0.0.1, and that address never leaves the
// machine, so the caller may opt in to plain HTTP for a loopback host only.
function normalizeHostUrl(raw, { allowLoopbackHttp = false } = {}) {
	if (typeof raw !== "string" || raw.trim() === "") {
		deny("HOST_URL_REQUIRED", "a host URL is required");
	}
	let parsed;
	try {
		parsed = new URL(raw.trim());
	} catch {
		deny("HOST_URL_INVALID", "the host URL is not a valid URL");
	}
	if (parsed.protocol !== "https:") {
		const loopbackHttp =
			allowLoopbackHttp &&
			parsed.protocol === "http:" &&
			(parsed.hostname === "127.0.0.1" || parsed.hostname === "localhost" || parsed.hostname === "[::1]");
		if (!loopbackHttp) {
			deny("HOST_URL_NOT_HTTPS", "a remote host must use HTTPS");
		}
	}
	if (parsed.username || parsed.password) {
		deny("HOST_URL_HAS_CREDENTIALS", "a host URL must not contain credentials");
	}
	if (parsed.hash) {
		deny("HOST_URL_HAS_FRAGMENT", "a host URL must not contain a fragment");
	}
	if (!parsed.hostname) {
		deny("HOST_URL_INVALID", "the host URL has no hostname");
	}
	parsed.pathname = parsed.pathname.replace(/\/+$/, "");
	parsed.search = "";
	parsed.hash = "";
	return parsed.toString().replace(/\/$/, "");
}

function stripCredentials(headers) {
	const clean = {};
	if (!headers || typeof headers !== "object" || Array.isArray(headers)) return clean;
	for (const [name, value] of Object.entries(headers)) {
		if (CREDENTIAL_HEADER.test(name)) continue;
		if (typeof value === "string" && value.length <= 2048) clean[name] = value;
	}
	return clean;
}

function remoteUrl(baseUrl, path, options = {}) {
	const base = normalizeHostUrl(baseUrl, options);
	if (typeof path !== "string" || !path.startsWith("/") || path.startsWith("//") || path.includes("\\")) {
		deny("PATH_INVALID", "a read path must be an absolute path");
	}
	const target = new URL(path.slice(1), `${base}/`);
	if (target.origin !== new URL(base).origin) {
		deny("PATH_ESCAPES_HOST", "a read path must stay on the configured host");
	}
	return target.toString();
}

function buildRemoteRequest(options = {}) {
	const { baseUrl, method = "GET", path, headers = {}, token = null, allowLoopbackHttp = false } = options;
	if (typeof method !== "string" || !ALLOWED_METHODS.includes(method.toUpperCase())) {
		deny("METHOD_NOT_READ_ONLY", `remote attach allows only ${ALLOWED_METHODS.join(" and ")}`);
	}
	// The URL parser does not decode %2f or %5c, so a path that merely starts with an
	// allowed prefix could reach a different endpoint once a host decodes it. Refuse
	// encoded separators and dot segments outright instead of trusting the host's router.
	if (typeof path === "string" && /%2f|%5c|%2e%2e/i.test(path)) {
		deny("PATH_ENCODED_TRAVERSAL", "a read path must not contain encoded separators or traversal segments");
	}
	const base = normalizeHostUrl(baseUrl, { allowLoopbackHttp });
	const url = remoteUrl(base, path, { allowLoopbackHttp });
	const basePath = new URL(base).pathname.replace(/\/+$/, "");
	const pathname = new URL(url).pathname;
	const relative = basePath && pathname.startsWith(basePath) ? pathname.slice(basePath.length) : pathname;
	const allowed = READ_PATH_PREFIXES.some(
		(prefix) => relative === prefix || relative.startsWith(`${prefix}/`),
	);
	if (!allowed) {
		deny("PATH_NOT_READ_ONLY", "the requested path is not on the read-only allowlist");
	}
	const forwarded = stripCredentials(headers);
	// The caller's headers are filtered first; the client then attaches its own token.
	// A renderer-supplied Authorization header is still dropped, so only the supervisor's
	// stored credential ever leaves this process.
	if (typeof token === "string" && token) forwarded.Authorization = `Bearer ${token}`;
	return {
		url,
		init: {
			method: method.toUpperCase(),
			headers: forwarded,
			redirect: "error",
			cache: "no-store",
		},
	};
}

function hostProbeRequest(rawUrl, token = null) {
	return buildRemoteRequest({ baseUrl: rawUrl, path: "/healthz", token });
}

// A role is a plan, not a mood: remote/ssh never spawns a local sidecar, never
// generates a local token and never starts a local watchdog. The host owns those things,
// so closing a client or sleeping a laptop cannot stop a strategy that runs there.
function rolePlan(role) {
	if (role === "local") {
		return Object.freeze({ role: "local", spawnSidecars: true, generateToken: true, watchdog: true });
	}
	if (role === "remote" || role === "ssh") {
		return Object.freeze({ role, spawnSidecars: false, generateToken: false, watchdog: false });
	}
	deny("UNKNOWN_ROLE", "the workstation role must be local, remote, or ssh");
}

// Reconfiguration is a trusted operation. The dashboard loads the web app and the setup
// window loads a local page, both from data- or loopback URLs, so an origin check cannot
// tell them apart. A WebContents id can: only the window the supervisor created to hold
// the setup page may change the role, stop the host or move its data.
function isSetupSender(senderId, setupWindowId) {
	return Number.isInteger(setupWindowId) && senderId === setupWindowId;
}

// Re-applying a setup that owned a local host must stop its sidecars and watchdog before
// new ones start. The ports are ephemeral, so without a teardown the old pair is orphaned
// with the ledger still open and no watchdog watching it. A clean boot owns nothing.
function needsLocalTeardown(previousRole, running) {
	return (
		previousRole === "local" ||
		Boolean(running && (running.apiChild || running.webChild || running.watchdog))
	);
}

// A connection to a host is supervised like a child process: when the host stops
// answering, the shell retries every 30 s and reports the state to its window. The
// interval is fixed rather than a growing backoff because a host that comes back should
// be picked up within half a minute. There is no fallback to the local role: a view that
// cannot reach its host shows the state and keeps trying.
const REDIAL_INTERVAL_MS = 30_000;

function initialConnectionState(url = null) {
	return Object.freeze({
		state: "connected",
		url: url || null,
		error: null,
		attempts: 0,
		nextRetryInMs: null,
	});
}

function connectionTransition(previous, event) {
	const base = previous && typeof previous === "object" ? previous : initialConnectionState();
	const type = event && event.type;
	if (type === "lost" || type === "retry-failed") {
		return Object.freeze({
			state: "unreachable",
			url: base.url || null,
			error: event.error ? String(event.error) : base.error || null,
			attempts: (base.attempts || 0) + 1,
			nextRetryInMs: REDIAL_INTERVAL_MS,
		});
	}
	if (type === "retrying") {
		return Object.freeze({ ...base, state: "retrying", nextRetryInMs: null });
	}
	if (type === "connected") {
		return Object.freeze({
			state: "connected",
			url: event.url || base.url || null,
			error: null,
			attempts: 0,
			nextRetryInMs: null,
		});
	}
	throw new Error("unknown connection event");
}

// The redial loop itself, with the timers injected so the schedule is tested rather
// than slept through. One retry is in flight at a time; a lost connection while a
// retry runs does not start a second one.
class RedialController {
	constructor({ attempt, onState = () => {}, timers = { set: setTimeout, clear: clearTimeout } } = {}) {
		if (typeof attempt !== "function") throw new Error("redial needs an attempt function");
		this.attempt = attempt;
		this.onState = onState;
		this.timers = timers;
		this.state = initialConnectionState();
		this.timer = null;
		this.running = false;
	}

	snapshot() {
		return this.state;
	}

	markLost(error) {
		if (this.state.state === "unreachable") {
			this.#schedule();
			return;
		}
		this.#emit(connectionTransition(this.state, { type: "lost", error }));
		this.#schedule();
	}

	stop() {
		if (this.timer) this.timers.clear(this.timer);
		this.timer = null;
	}

	#emit(next) {
		this.state = next;
		this.onState(next);
	}

	#schedule() {
		if (this.timer || this.state.state === "connected") return;
		this.timer = this.timers.set(() => {
			this.timer = null;
			void this.#retry();
		}, REDIAL_INTERVAL_MS);
	}

	async #retry() {
		if (this.running) return;
		this.running = true;
		this.#emit(connectionTransition(this.state, { type: "retrying" }));
		try {
			const url = await this.attempt();
			if (this.timer) {
				this.timers.clear(this.timer);
				this.timer = null;
			}
			this.#emit(connectionTransition(this.state, { type: "connected", url }));
		} catch (error) {
			this.#emit(
				connectionTransition(this.state, {
					type: "retry-failed",
					error: error && error.message ? error.message : String(error),
				}),
			);
			this.#schedule();
		} finally {
			this.running = false;
		}
	}
}

// First-run setup. host.json in Electron's user data directory is the single home for
// every decision. The data directory, token location and backup directory are values in
// that one file; the supervisor derives every runtime path from them and hands the same
// paths to the API. The token's path is shown to the operator, its value never leaves the
// supervisor and is never a member of a summary or a log line.
const SETUP_MODE = "paper";

class SetupError extends Error {
	constructor(code, message) {
		super(message);
		this.name = "SetupError";
		this.code = code;
	}
}

// A clean profile. The data directory defaults to Electron's user data directory and the
// backup directory lives inside it, so a first run has paths that already exist.
function initialSetup(configDir) {
	const home = path.resolve(configDir);
	return Object.freeze({
		mode: SETUP_MODE,
		dataDir: home,
		backupDir: path.join(home, "backups"),
		role: "local",
		url: null,
		ssh: null,
		profiles: [],
		configured: false,
	});
}

function normalizeSshConfig(raw) {
	if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
		throw new SetupError("SETUP_SSH_REQUIRED", "an SSH setup needs host, user, and key path");
	}
	const host = typeof raw.host === "string" ? raw.host.trim() : "";
	const user = typeof raw.user === "string" ? raw.user.trim() : "";
	const keyPath = typeof raw.keyPath === "string" ? raw.keyPath.trim() : "";
	if (!host || !user || !keyPath) {
		throw new SetupError("SETUP_SSH_REQUIRED", "an SSH setup needs host, user, and key path");
	}
	const port = Number.isInteger(raw.port) ? raw.port : 22;
	const remotePort = Number.isInteger(raw.remotePort) ? raw.remotePort : 8787;
	return Object.freeze({ host, user, keyPath: path.resolve(keyPath), port, remotePort });
}

// Merge a saved choice over the defaults. Profiles written before gateway-client
// setup existed still resolve. A saved live request is ignored because v1 offers
// paper only, and the API is pinned to paper independently in backendEnv.
function normalizeSetup(saved, configDir) {
	const fallback = initialSetup(configDir);
	if (!saved || typeof saved !== "object" || Array.isArray(saved)) return fallback;
	let role = saved.role === undefined || saved.role === null ? "local" : saved.role;
	rolePlan(role);
	let url = null;
	let ssh = null;
	if (role === "remote") {
		if (typeof saved.url !== "string") {
			throw new SetupError("SETUP_URL_REQUIRED", "a remote setup needs a host URL");
		}
		url = normalizeHostUrl(saved.url);
	}
	if (role === "ssh") {
		ssh = normalizeSshConfig(saved.ssh || saved);
	}
	const dataDir =
		typeof saved.dataDir === "string" && saved.dataDir.trim()
			? path.resolve(saved.dataDir)
			: fallback.dataDir;
	const backupDir =
		typeof saved.backupDir === "string" && saved.backupDir.trim()
			? path.resolve(saved.backupDir)
			: path.join(dataDir, "backups");
	const profiles = Array.isArray(saved.profiles) ? saved.profiles.slice(0, 20) : [];
	return Object.freeze({ mode: SETUP_MODE, dataDir, backupDir, role, url, ssh, profiles, configured: true });
}

// Every path the supervisor and the API use is derived here, from the one configuration.
// Logs stay beside the configuration because the supervisor writes them before setup.
function setupPaths(setup, configDir) {
	const home = path.resolve(configDir);
	const dataDir = path.resolve(setup.dataDir);
	return Object.freeze({
		configDir: home,
		configFile: path.join(home, "host.json"),
		dataDir,
		dbFile: path.join(dataDir, "ezchain.db"),
		tokenFile: path.join(dataDir, "api-token"),
		backupDir: path.resolve(setup.backupDir),
		logsDir: path.join(home, "logs"),
		logFile: path.join(home, "logs", "desktop.log"),
		runtimeRoot: path.join(dataDir, "runtime"),
	});
}

// The values the screen displays. There is deliberately no token value here: the screen
// can say where the token is stored without ever holding what is stored there.
function setupSummary(setup, paths, { hasRemoteToken = false } = {}) {
	return Object.freeze({
		mode: setup.mode,
		dataDir: paths.dataDir,
		dbPath: paths.dbFile,
		tokenPath: paths.tokenFile,
		backupDir: paths.backupDir,
		configPath: paths.configFile,
		role: setup.role,
		url: setup.url || null,
		ssh: setup.ssh || null,
		hasRemoteToken: Boolean(hasRemoteToken),
		profiles: Array.isArray(setup.profiles) ? setup.profiles : [],
	});
}

// The environment the API is started with. The database URL, backup directory and
// execution mode come from the same setup that produced the displayed paths, so a value
// the operator approved cannot differ from a value the API receives.
function backendEnv(setup, paths, ports, token) {
	if (!setup || setup.mode !== SETUP_MODE) {
		throw new SetupError("SETUP_MODE_INVALID", "only paper mode is supported in this release");
	}
	return {
		EZCHAIN_ENVIRONMENT: "desktop",
		EZCHAIN_DATABASE_URL: `sqlite+pysqlite:///${paths.dbFile}`,
		EZCHAIN_AUTO_CREATE_SCHEMA: "true",
		EZCHAIN_AUTH_ENABLED: "true",
		EZCHAIN_API_TOKEN: token,
		EZCHAIN_EXECUTION_MODE: SETUP_MODE,
		EZCHAIN_BACKUP_DIR: paths.backupDir,
		EZCHAIN_DATA_MODE: "live", // live market data, not live execution
		EZCHAIN_ENGINE_INLINE: "true",
		EZCHAIN_ENGINE_INTERVAL_SECONDS: "30",
		EZCHAIN_MARKET_SCAN_INLINE: "true",
		EZCHAIN_MARKET_SCAN_INTERVAL_SECONDS: "90",
		EZCHAIN_LOG_LEVEL: "INFO",
		EZCHAIN_DESKTOP_API_PORT: String(ports.api),
		EZCHAIN_PUBLIC_URL: `http://127.0.0.1:${ports.web}`,
		EZCHAIN_CORS_ORIGINS: JSON.stringify([`http://127.0.0.1:${ports.web}`]),
	};
}

// A backup path is checked when it is chosen, not at the first backup. The reason travels
// back to the screen so the operator can fix the exact cause.
function validateBackupDir(raw) {
	if (typeof raw !== "string" || raw.trim() === "") {
		return { ok: false, reason: "a backup path is required" };
	}
	const dir = path.resolve(raw);
	try {
		if (!fs.statSync(dir).isDirectory()) {
			return { ok: false, reason: `backup path is not a directory: ${dir}` };
		}
		fs.accessSync(dir, fs.constants.W_OK);
		return { ok: true, path: dir };
	} catch (error) {
		const detail = error && error.code === "ENOENT" ? "backup path does not exist" : String(error && error.message || error);
		return { ok: false, reason: `${detail}: ${dir}` };
	}
}

// A consistent copy is made through SQLite's own VACUUM INTO: a read-only connection to
// the live database writes a compact, standalone snapshot that restores by replacing the
// database file. No table is copied by hand, so WAL state is folded in and the copy opens
// with its page structure intact.
function backupDatabase({ dbFile, backupDir, now = new Date() }) {
	const check = validateBackupDir(backupDir);
	if (!check.ok) throw new Error(`backup refused: ${check.reason}`);
	if (typeof dbFile !== "string" || !fs.existsSync(dbFile)) {
		throw new Error(`backup refused: no database at ${dbFile}`);
	}
	const stamp = now.toISOString().replace(/\.\d{3}Z$/, "Z").replace(/[-:]/g, "");
	let file = path.join(check.path, `ezchain-${stamp}.db`);
	for (let suffix = 1; fs.existsSync(file); suffix += 1) {
		file = path.join(check.path, `ezchain-${stamp}-${suffix}.db`);
	}
	const { DatabaseSync } = require("node:sqlite");
	const db = new DatabaseSync(dbFile, { readOnly: true });
	let snapshot = null;
	try {
		db.prepare("VACUUM INTO ?").run(file);
		// VACUUM INTO makes the copy consistent and folds WAL state into it. Check the
		// result before reporting it, so a bad snapshot fails here rather than on restore.
		snapshot = new DatabaseSync(file, { readOnly: true });
		const check = snapshot.prepare("PRAGMA integrity_check").get();
		if (!check || check.integrity_check !== "ok") {
			throw new Error(`backup snapshot failed integrity_check: ${check && check.integrity_check}`);
		}
	} catch (error) {
		try {
			fs.rmSync(file, { force: true });
		} catch {
			// Removing a partial copy is best-effort; the original error is the cause.
		}
		throw error;
	} finally {
		if (snapshot) snapshot.close();
		db.close();
	}
	return { file, bytes: fs.statSync(file).size };
}

// The setup screen. It shows the resolved values, never the token value, and checks a
// chosen backup path before anything is saved. The main process owns generation, storage
// and validation; this page only collects choices and reports what the supervisor did.
const FIRST_RUN_HTML = `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Set up ezCHAIN</title><style>
:root{color-scheme:dark;--bg-0:#05060b;--bg-1:rgb(20 22 34 / .52);--bg-2:rgb(255 255 255 / .07);--bg-3:rgb(255 255 255 / .11);--bg-4:rgb(255 255 255 / .16);--line-1:rgb(255 255 255 / .12);--line-2:rgb(255 255 255 / .20);--text-1:#ffffff;--text-2:rgb(236 239 255 / .80);--text-3:rgb(226 230 255 / .60);--text-4:rgb(226 230 255 / .38);--green:#2ee6a0;--amber:#ffc56b;--red:#ff5c7c;--on-accent:#04130d;--glass:blur(28px) saturate(180%);--glass-rim:inset 0 1px 0 rgb(255 255 255 / .34),inset 0 -1px 0 rgb(255 255 255 / .05),inset 0 0 0 .5px rgb(255 255 255 / .10);--font:"Geist",ui-sans-serif,system-ui,-apple-system,sans-serif;--mono:"Geist Mono",ui-monospace,"SF Mono",monospace;--r-4:18px;--r-3:14px;--r-pill:999px;--ease:cubic-bezier(.2,.8,.2,1);--t-2:240ms}
*{box-sizing:border-box}body{margin:0;min-height:100vh;padding:28px;background:radial-gradient(38% 30% at 10% 4%,rgb(46 230 160 / .42),transparent 70%),radial-gradient(34% 30% at 94% 10%,rgb(160 139 255 / .46),transparent 70%),radial-gradient(40% 32% at 70% 62%,rgb(111 211 255 / .30),transparent 70%),#05060b;color:var(--text-1);font:400 14px/1.45 var(--font);-webkit-font-smoothing:antialiased}
.wrap{max-width:760px;margin:0 auto}.eyebrow{font:500 12px/16px var(--font);color:var(--green);letter-spacing:.08em;text-transform:uppercase}h1{font:600 34px/1.1 var(--font);letter-spacing:-.045em;margin:8px 0 8px}.lead{color:var(--text-3);margin:0 0 20px;max-width:62ch}
.card{background:var(--bg-2);backdrop-filter:var(--glass);-webkit-backdrop-filter:var(--glass);box-shadow:var(--glass-rim),0 20px 44px -18px rgb(0 0 0 / .70);border-radius:var(--r-4);padding:18px;margin-bottom:14px}
h2{font:600 12px/16px var(--font);color:var(--text-3);margin:0 0 10px;text-transform:uppercase;letter-spacing:.06em}
.value{font:400 12px/1.5 var(--mono);color:var(--text-2);overflow-wrap:anywhere}.note{color:var(--text-3);font-size:12px;margin:8px 0 0}
.row{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.stack{display:grid;gap:10px}
input[type=text],input[type=url],input[type=number]{flex:1;min-width:180px;background:var(--bg-3);color:var(--text-1);border:1px solid var(--line-1);border-radius:12px;padding:10px 12px;font:400 13px/1.4 var(--mono);outline:none}
input:focus{border-color:rgb(111 211 255 / .5);box-shadow:0 0 0 2px rgb(111 211 255 / .18)}
button{background:var(--green);color:var(--on-accent);border:0;border-radius:var(--r-pill);padding:10px 16px;font:600 13px/1 var(--font);cursor:pointer;transition:transform var(--t-2) var(--ease),opacity var(--t-2) var(--ease)}
button:hover{transform:translateY(-1px)}button.secondary{background:var(--bg-3);color:var(--text-1);box-shadow:var(--glass-rim)}button[disabled]{opacity:.45;cursor:default;transform:none}
.pill{display:inline-flex;align-items:center;border:1px solid rgb(46 230 160 / .38);background:rgb(46 230 160 / .16);border-radius:var(--r-pill);padding:4px 10px;font:500 12px/1 var(--font);color:var(--green)}
.choice{display:flex;gap:10px;align-items:flex-start;padding:10px 12px;border-radius:12px;border:1px solid var(--line-1);background:rgb(255 255 255 / .03)}
.choice input{margin-top:3px}.choice strong{display:block;font-size:13px}.choice span{color:var(--text-3);font-size:12px}
#status{margin-top:12px;font-size:13px;color:var(--amber);min-height:20px}#status.ok{color:var(--green)}
#resolved{font:400 12px/1.7 var(--mono);color:var(--text-3);white-space:pre-wrap;overflow-wrap:anywhere}
.hidden{display:none}
</style></head><body><div class="wrap">
<div class="eyebrow">ezCHAIN workstation</div>
<h1>Connect to a gateway</h1>
<p class="lead">Choose where this desktop connects. The gateway keeps running when the window is closed. Paper mode only in this release.</p>
<div class="card"><h2>Mode</h2><span class="pill">PAPER</span>
<p class="note">Paper trading only in this release. Live mode is not offered here and no key material is created.</p></div>
<div class="card"><h2>Connection</h2><div class="stack">
<label class="choice"><input type="radio" name="role" value="local" checked><div><strong>Local</strong><span>Start or connect to a gateway on this machine.</span></div></label>
<label class="choice"><input type="radio" name="role" value="remote"><div><strong>Remote</strong><span>Connect to a gateway URL over HTTPS with a token.</span></div></label>
<label class="choice"><input type="radio" name="role" value="ssh"><div><strong>SSH</strong><span>Use your SSH key to tunnel to a host and start the gateway if needed.</span></div></label>
</div>
<div id="remote-fields" class="stack hidden" style="margin-top:12px">
<label for="url">Gateway URL</label>
<input id="url" type="url" placeholder="https://gateway.example" spellcheck="false" autocomplete="off">
<label for="remote-token">Deployment token</label>
<input id="remote-token" type="password" placeholder="the host's deployment token" spellcheck="false" autocomplete="off">
<p class="note">Stored in the OS keychain (falling back to an owner-only file in the data directory), never in host.json or a log.</p>
</div>
<div id="ssh-fields" class="stack hidden" style="margin-top:12px">
<div class="row"><input id="ssh-host" type="text" placeholder="host.example" spellcheck="false"><input id="ssh-user" type="text" placeholder="user" spellcheck="false"></div>
<div class="row"><input id="ssh-key" type="text" placeholder="~/.ssh/id_ed25519" spellcheck="false"><input id="ssh-port" type="number" value="22" min="1" max="65535"></div>
</div>
</div>
<div class="card"><h2>Data directory</h2>
<label for="data">Directory for the database and deployment token</label>
<div class="row"><input id="data" type="text" spellcheck="false" autocomplete="off"></div>
<p class="note">Resolved path: <span class="value" id="data-resolved"></span></p></div>
<div class="card"><h2>Backup path</h2>
<label for="backup">Directory for consistent SQLite snapshots</label>
<div class="row"><input id="backup" type="text" spellcheck="false" autocomplete="off"><button class="secondary" id="back-up">Back up now</button></div>
<p class="note">Resolved path: <span class="value" id="backup-resolved"></span></p>
<p class="note" id="backup-result" role="status" aria-live="polite"></p></div>
<div class="card"><h2>Resolved configuration</h2><div id="resolved"></div>
<p class="note">The deployment token is generated at setup, stored at the path above, and never displayed; its value stays in the supervisor and is never written to a log.</p></div>
<div class="row"><button id="finish">Finish setup</button></div>
<div id="status" role="status" aria-live="polite"></div>
</div><script>
(function () {
  var bridge = window.ezchainDesktop;
  var data = document.getElementById("data");
  var backup = document.getElementById("backup");
  var url = document.getElementById("url");
  var remoteToken = document.getElementById("remote-token");
  var sshHost = document.getElementById("ssh-host");
  var sshUser = document.getElementById("ssh-user");
  var sshKey = document.getElementById("ssh-key");
  var sshPort = document.getElementById("ssh-port");
  var status = document.getElementById("status");
  var resolved = document.getElementById("resolved");
  var backupResult = document.getElementById("backup-result");
  var finish = document.getElementById("finish");
  var backUp = document.getElementById("back-up");
  function say(text, ok) { status.textContent = text; status.className = ok ? "ok" : ""; }
  function role() { return document.querySelector('input[name="role"]:checked').value; }
  function syncFields() {
    var r = role();
    document.getElementById("remote-fields").className = r === "remote" ? "stack" : "stack hidden";
    document.getElementById("ssh-fields").className = r === "ssh" ? "stack" : "stack hidden";
  }
  function draft() {
    return {
      dataDir: data.value, backupDir: backup.value, role: role(), url: url.value,
      token: remoteToken.value,
      ssh: { host: sshHost.value, user: sshUser.value, keyPath: sshKey.value, port: Number(sshPort.value || 22) }
    };
  }
  function show(summary) {
    document.getElementById("data-resolved").textContent = summary.dataDir;
    document.getElementById("backup-resolved").textContent = summary.backupDir;
    var conn = summary.role === "remote" ? summary.url : summary.role === "ssh" ? "ssh://" + ((summary.ssh && summary.ssh.user) || "") + "@" + ((summary.ssh && summary.ssh.host) || "") : "this machine";
    resolved.textContent =
      "Mode: " + summary.mode + "\\n" +
      "Data directory: " + summary.dataDir + "\\n" +
      "Database: " + summary.dbPath + "\\n" +
      "Deployment token: stored at " + summary.tokenPath + "\\n" +
      "Backup path: " + summary.backupDir + "\\n" +
      "Connection: " + conn;
  }
  function preview() { return bridge.setupPreview(draft()).then(show); }
  [data, backup, url, remoteToken, sshHost, sshUser, sshKey, sshPort].forEach(function (el) { el.addEventListener("input", function () { preview().catch(function () {}); }); });
  document.querySelectorAll('input[name="role"]').forEach(function (el) { el.addEventListener("change", function () { syncFields(); preview().catch(function () {}); }); });
  bridge.setupPreview({}).then(function (summary) {
    data.value = summary.dataDir; backup.value = summary.backupDir; url.value = summary.url || "";
    if (summary.role === "remote" || summary.role === "ssh") document.querySelector('input[value="' + summary.role + '"]').checked = true;
    if (summary.ssh) { sshHost.value = summary.ssh.host || ""; sshUser.value = summary.ssh.user || ""; sshKey.value = summary.ssh.keyPath || ""; sshPort.value = summary.ssh.port || 22; }
    if (summary.hasRemoteToken) remoteToken.placeholder = "a token is stored for this host";
    syncFields(); return show(summary);
  }).catch(function (error) { say(String(error && error.message || error)); });
  backUp.addEventListener("click", function () {
    backUp.disabled = true; backupResult.textContent = "";
    bridge.backupNow().then(function (r) {
      backupResult.textContent = "Backup: " + r.file + " (" + r.bytes + " bytes)";
    }).catch(function (error) { backupResult.textContent = "Backup refused: " + String(error && error.message || error); })
      .finally(function () { backUp.disabled = false; });
  });
  finish.addEventListener("click", function () {
    finish.disabled = true; say("Saving setup…");
    bridge.finishSetup(draft()).then(function () { say("Setup saved. Opening the dashboard…", true); })
      .catch(function (error) { finish.disabled = false; say(String(error && error.message || error)); });
  });
})();
</script></body></html>`;

// The remote window is this page, not the host's web app. It has no order form and no
// write path: every value comes through a read-only bridge call to an allowlisted path.
const REMOTE_VIEWER_HTML = `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ezCHAIN remote workstation</title><style>
*{box-sizing:border-box}body{margin:0;background:#161615;color:#f2f2ef;font:14px/1.5 system-ui,sans-serif;padding:24px}
header{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap}
h1{font-size:19px;margin:0}.mark{font:700 20px ui-monospace,monospace;letter-spacing:.08em}
.badge{border:1px solid #2c2c29;border-radius:999px;padding:4px 10px;font-size:12px;color:#a3a39c}
.banner{border:1px solid #2c2c29;background:#1d1d1b;border-radius:6px;padding:10px 12px;margin:16px 0;color:#a3a39c;font-size:12px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px}
.panel{border:1px solid #2c2c29;border-radius:8px;padding:14px}
.panel h2{font-size:13px;color:#a3a39c;margin:0 0 10px;font-weight:600}
.stat{display:flex;justify-content:space-between;gap:12px;padding:3px 0}.stat b{font-weight:600}
.muted{color:#a3a39c}button{background:#f2f2ef;color:#161615;border:0;border-radius:5px;padding:7px 12px;font-weight:600;cursor:pointer}
.empty{color:#f2c14e}
</style></head><body>
<header><div><div class="mark">ezCHAIN</div><h1>Remote workstation</h1></div>
<div><span class="badge" id="host">read only</span> <button id="retry">Retry</button></div></header>
<p class="banner">Views are computed by the host. Approvals, execution and keys stay there; this window cannot send an order or read its credentials.</p>
<main class="grid" id="panels"></main>
<script>
(function () {
  var bridge = window.ezchainDesktop;
  var panels = document.getElementById("panels");
  var host = document.getElementById("host");
  var state = { host: "" };
  var connection = { state: "connected", error: null };
  var UNAVAILABLE = { unavailable: true };
  function node(tag, cls, text) {
    var el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }
  function panel(title, rows) {
    var box = node("section", "panel");
    box.appendChild(node("h2", "", title));
    if (rows === UNAVAILABLE) {
      box.appendChild(node("div", "muted", "Unavailable on this host"));
      return box;
    }
    rows.forEach(function (row) {
      var line = node("div", "stat");
      line.appendChild(node("span", "muted", row[0]));
      line.appendChild(node("b", "", row[1] === undefined || row[1] === null ? "—" : String(row[1])));
      box.appendChild(line);
    });
    return box;
  }
  function read(path) {
    return bridge.remoteRead(path).then(function (reply) { return JSON.parse(reply.body); });
  }
  // Each read model is isolated: one failed read (a 405 on kill-switch, say) blanks only
  // its own panel. The health read is the connection probe; only its failure, or a bridge
  // failure, replaces the whole view with the retry state.
  function readPanel(path) {
    return read(path).catch(function () { return UNAVAILABLE; });
  }
  // The supervisor owns the connection state and the retry clock; this page only
  // prints what it is told. A host that stops answering is retried every 30 s, and
  // the badge never claims a connection the supervisor does not have.
  function paintConnection() {
    if (connection.state === "connected") {
      host.textContent = "Connected · read only · " + (state.host || "host");
    } else if (connection.state === "retrying") {
      host.textContent = "Reconnecting · read only";
    } else {
      host.textContent = "Host unreachable · retrying every 30 s";
    }
    host.title = connection.error || "";
  }
  function render() {
    return Promise.all([
      read("/healthz"),
      readPanel("/api/v1/agent/state"),
      readPanel("/api/v1/paper/account"),
      readPanel("/api/v1/paper/positions"),
      readPanel("/api/v1/paper/fills"),
      readPanel("/api/v1/system/kill-switch"),
    ]).then(function (values) {
      var health = values[0], agent = values[1], account = values[2];
      var positions = values[3], fills = values[4], kill = values[5];
      var list = positions === UNAVAILABLE || !Array.isArray(positions) ? [] : positions;
      var recent = fills === UNAVAILABLE || !Array.isArray(fills) ? [] : fills;
      var mode = (agent !== UNAVAILABLE && agent && agent.mode) ||
        (account !== UNAVAILABLE && account && account.mode) || "unknown";
      panels.replaceChildren(
        panel("Host", [["Status", health && health.status || "unknown"], ["Mode", mode]]),
        panel("Paper account", account === UNAVAILABLE ? UNAVAILABLE : [["Equity", account && account.equity_usd], ["Cash", account && account.cash_usd], ["Realized", account && account.realized_usd]]),
        panel("Positions", positions === UNAVAILABLE || fills === UNAVAILABLE ? UNAVAILABLE : [["Open", list.length], ["Fills shown", recent.length]]),
        panel("Kill switch", kill === UNAVAILABLE ? UNAVAILABLE : [["Armed", kill && kill.armed], ["Updated", kill && kill.updated_at]]),
      );
      paintConnection();
    }).catch(function () {
      paintConnection();
      panels.replaceChildren(node("p", "empty", "The host could not be reached. No strategy on the host was stopped. Check the connection and retry."));
    });
  }
  document.getElementById("retry").addEventListener("click", render);
  bridge.onConnectionState(function (next) {
    if (!next) return;
    connection = next;
    paintConnection();
    if (next.state === "connected") render();
  });
  bridge.connectionState().then(function (next) {
    if (!next) return;
    connection = next;
    paintConnection();
  }).catch(function () {});
  bridge.remoteConfig().then(function (config) {
    state.host = config && config.url || "";
    return render();
  }).catch(function () { render(); });
  setInterval(render, 15000);
})();
</script></body></html>`;

module.exports = {
	ALLOWED_METHODS,
	READ_PATH_PREFIXES,
	REDIAL_INTERVAL_MS,
	RedialController,
	RemoteRequestDenied,
	SetupError,
	SETUP_MODE,
	FIRST_RUN_HTML,
	REMOTE_VIEWER_HTML,
	backupDatabase,
	connectionTransition,
	initialConnectionState,
	backendEnv,
	buildRemoteRequest,
	hostProbeRequest,
	initialSetup,
	isSetupSender,
	needsLocalTeardown,
	normalizeHostUrl,
	normalizeSetup,
	rolePlan,
	setupPaths,
	setupSummary,
	stripCredentials,
	validateBackupDir,
};
