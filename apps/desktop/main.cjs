// SPDX-License-Identifier: AGPL-3.0-or-later
"use strict";

// ezCHAIN desktop supervisor.
//
// One product, two roles. As a host the app owns two private sidecars: the FastAPI paper
// API on an embedded SQLite database and the traced Next.js server. Both bind to 127.0.0.1
// on ephemeral ports and are never exposed. As a shell the app owns no process and no key:
// it opens a read-only view of a host the operator chose, and only GETs on an allowlist of
// read paths leave the window. Closing the window hides it to the tray either way.

const { app, BrowserWindow, Menu, Tray, dialog, ipcMain, nativeImage, shell, utilityProcess } = require("electron");
const { autoUpdater } = require("electron-updater");
const { spawn, execFileSync } = require("node:child_process");
const crypto = require("node:crypto");
const fs = require("node:fs");
const net = require("node:net");
const path = require("node:path");
const sender = require("./sender.js");
const updates = require("./updater.cjs");
const { cspHeader } = require("./csp.cjs");
const { backendBinPath } = require("./installer/runtime-paths.cjs");

const APP_NAME = "ezCHAIN";
const isDev = !app.isPackaged;
app.setName(APP_NAME);
// Electron's user data directory is the single home for the configuration and the
// supervisor's own logs. The data directory, token location and backup path are values
// inside that configuration; every runtime path is derived from them after setup loads.
const configDir = app.getPath("userData");
const logsDir = path.join(configDir, "logs");
const logFile = path.join(logsDir, "desktop.log");
const configFile = path.join(configDir, "host.json");
const iconPath = isDev
	? path.join(__dirname, "resources", "icon.png")
	: path.join(process.resourcesPath, "icon.png");
const resourcesRoot = isDev ? path.join(__dirname, "build") : process.resourcesPath;
const backendBin = backendBinPath(resourcesRoot, process.platform);
const webTar = path.join(resourcesRoot, "web.tar.gz");
function webRoot() {
	return isDev ? path.join(resourcesRoot, "web") : path.join(paths.dataDir, "runtime", `web-${app.getVersion()}`);
}
function webServer() {
	return path.join(webRoot(), "apps", "web", "server.js");
}

// One-time migration from the early package-name data directory. The database and token
// are the only durable state; logs can start fresh. It targets the configured data
// directory, so it runs only once setup has been resolved.
const legacyDataDir = path.join(app.getPath("appData"), "@ezchain", "desktop");
function migrateLegacyData() {
	if (!paths || paths.dataDir === legacyDataDir) return;
	if (fs.existsSync(path.join(paths.dataDir, "ezchain.db"))) return;
	if (!fs.existsSync(path.join(legacyDataDir, "ezchain.db"))) return;
	fs.mkdirSync(paths.dataDir, { recursive: true });
	for (const name of ["ezchain.db", "ezchain.db-wal", "ezchain.db-shm", "api-token"]) {
		const source = path.join(legacyDataDir, name);
		if (fs.existsSync(source)) fs.copyFileSync(source, path.join(paths.dataDir, name));
	}
}

fs.mkdirSync(logsDir, { recursive: true });
try {
	if (fs.statSync(logFile).size > 5 * 1024 * 1024) {
		fs.renameSync(logFile, `${logFile}.1`);
	}
} catch {
	// First run or a rotated log that does not exist yet.
}
let logStream = fs.createWriteStream(logFile, { flags: "a" });
function rotateLog() {
	try {
		if (fs.statSync(logFile).size <= 5 * 1024 * 1024) return;
		logStream.end();
		fs.renameSync(logFile, `${logFile}.1`);
		logStream = fs.createWriteStream(logFile, { flags: "a" });
	} catch {
		// Rotation is best-effort; a failed rename must not stop the supervisor.
	}
}
function log(message) {
	const line = `${new Date().toISOString()} ${message}`;
	logStream.write(`${line}\n`);
	if (isDev) console.log(line);
}

let mainWindow = null;
let splash = null;
let tray = null;
let firstRun = null;
let rebuildTray = () => {};
let setup = null;
let paths = null;
let role = null;
let hostUrl = null;
let viewerUrl = null;
let loadedViewerUrl = null;
let apiPort = null;
let webPort = null;
let apiToken = null;
let apiChild = null;
let webChild = null;
let sshChild = null;
let sshLocalPort = null;
let starting = false;
let restarting = false;
let quitting = false;
let watchdogTimer = null;
const intentionalStop = { api: false, web: false };
const restartTimers = { api: null, web: null };
let apiBackoff = 1000;
let webBackoff = 1000;
let updateState = "idle";
let updateInfo = null;
let installingUpdate = false;
let connection = sender.initialConnectionState();
let redial = null;

// The deployment token is created at setup for a local host and read from the same path on
// every start. Its value is returned to the supervisor only; no log line or window ever
// receives it.
function loadToken() {
	const file = paths.tokenFile;
	try {
		const existing = fs.readFileSync(file, "utf8").trim();
		if (existing.length >= 32 && existing.isWellFormed()) return existing;
	} catch {
		// Generate below.
	}
	const token = crypto.randomBytes(32).toString("hex");
	fs.mkdirSync(path.dirname(file), { recursive: true });
	fs.writeFileSync(file, token, { mode: 0o600 });
	fs.chmodSync(file, 0o600);
	return token;
}

// The remote host's deployment token belongs to the OS keychain, the same service the
// gateway client uses, with an owner-only file fallback for platforms without one. It is
// never written to host.json, never shown in a summary and never put on a command line.
const REMOTE_KEYCHAIN_SERVICE = "io.ezchain.gateway";
const REMOTE_KEYCHAIN_ACCOUNT = "remote";
let remoteToken = null;

function remoteTokenFile(usePaths = paths) {
	return usePaths ? path.join(usePaths.dataDir, "remote-token") : null;
}

function readRemoteToken(usePaths = paths) {
	if (process.platform === "darwin") {
		try {
			const out = execFileSync(
				"security",
				["find-generic-password", "-s", REMOTE_KEYCHAIN_SERVICE, "-a", REMOTE_KEYCHAIN_ACCOUNT, "-w"],
				{ encoding: "utf8", stdio: ["ignore", "pipe", "ignore"], timeout: 5000 },
			).trim();
			if (out) return out;
		} catch {
			// Fall through to the file, as the gateway client does.
		}
	}
	const file = remoteTokenFile(usePaths);
	if (!file) return null;
	try {
		const stored = fs.readFileSync(file, "utf8").trim();
		return stored || null;
	} catch {
		return null;
	}
}

function writeRemoteToken(token, usePaths = paths) {
	const value = typeof token === "string" ? token.trim() : "";
	if (!value) throw new Error("a remote gateway needs a deployment token");
	if (process.platform === "darwin") {
		try {
			execFileSync(
				"security",
				["add-generic-password", "-U", "-s", REMOTE_KEYCHAIN_SERVICE, "-a", REMOTE_KEYCHAIN_ACCOUNT, "-w", value],
				{ stdio: ["ignore", "ignore", "ignore"], timeout: 5000 },
			);
			remoteToken = value;
			return;
		} catch {
			// Fall through to the owner-only file, as the gateway client does.
		}
	}
	const file = remoteTokenFile(usePaths);
	if (!file) throw new Error("no place to store the deployment token");
	fs.mkdirSync(path.dirname(file), { recursive: true });
	fs.writeFileSync(file, value + "\n", { mode: 0o600 });
	fs.chmodSync(file, 0o600);
	remoteToken = value;
}

// host.json is the one home for every setup value. A missing or malformed file is a first
// run, not a reason to guess a host or a directory.
function loadSetup() {
	try {
		return sender.normalizeSetup(JSON.parse(fs.readFileSync(configFile, "utf8")), configDir);
	} catch {
		return null;
	}
}

function setupRecord() {
	return {
		mode: setup.mode,
		dataDir: setup.dataDir,
		backupDir: setup.backupDir,
		role: setup.role,
		url: setup.url,
	};
}

function saveSetup() {
	fs.mkdirSync(configDir, { recursive: true });
	fs.writeFileSync(configFile, `${JSON.stringify(setupRecord(), null, 2)}\n`, { mode: 0o600 });
}

// Resolve a validated setup, create its data directory and migrate any durable state from
// the old package name. No database file is ever removed or recreated here.
function applySetup(next, persist) {
	setup = sender.normalizeSetup(next, configDir);
	paths = sender.setupPaths(setup, configDir);
	fs.mkdirSync(paths.dataDir, { recursive: true });
	// A profile written before setup existed has no backup directory yet. Create the
	// default so the first backup never fails on a path the operator never chose.
	if (paths.backupDir === path.join(paths.dataDir, "backups")) {
		fs.mkdirSync(paths.backupDir, { recursive: true });
	}
	migrateLegacyData();
	remoteToken = setup.role === "remote" ? readRemoteToken(paths) : null;
	if (persist) saveSetup();
	return setup;
}

function setConnection(config) {
	applySetup({ ...setupRecord(), ...config }, true);
	role = setup.role;
	hostUrl = setup.url;
}

// A URL is tested before it is saved. The probe is a read-only GET over TLS, so a failed
// test leaves no configuration behind and the chooser stays open with a retry message.
async function testHost(rawUrl, token = null) {
	const probe = sender.hostProbeRequest(rawUrl, token);
	const response = await fetch(probe.url, { ...probe.init, signal: AbortSignal.timeout(5000) });
	if (!response.ok) throw new Error(`host returned HTTP ${response.status}`);
	await response.arrayBuffer();
	return sender.normalizeHostUrl(rawUrl);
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

function childEnv(extra) {
	return {
		...process.env,
		PYTHONUNBUFFERED: "1",
		PYTHONDONTWRITEBYTECODE: "1",
		...extra,
	};
}

function pipeChild(name, child) {
	child.stdout?.on("data", (chunk) => log(`[${name}] ${chunk.toString().trimEnd()}`));
	child.stderr?.on("data", (chunk) => log(`[${name}] ${chunk.toString().trimEnd()}`));
	child.on("error", (error) => log(`[${name}] spawn error: ${error.message}`));
}

function spawnBackend() {
	// The packaged app ships its own API sidecar; local mode must not depend on a shell PATH.
	// A missing sidecar is named here instead of surfacing as a generic start timeout.
	if (!fs.existsSync(backendBin)) {
		throw new Error(`backend sidecar missing at ${backendBin}`);
	}
	const child = spawn(backendBin, [], {
		cwd: paths.dataDir,
		env: childEnv({
			...sender.backendEnv(setup, paths, { api: apiPort, web: webPort }, apiToken),
			EZCHAIN_GATEWAY_DATA_DIR: paths.dataDir,
		}),
		stdio: ["ignore", "pipe", "pipe"],
	});
	apiChild = child;
	pipeChild("api", child);
	child.on("exit", (code, signal) => {
		log(`api exited code=${code} signal=${signal}`);
		if (apiChild === child) apiChild = null;
		if (intentionalStop.api) {
			intentionalStop.api = false;
			return;
		}
		if (!quitting) scheduleRestart("api");
	});
}

function ensureWebRuntime() {
	if (isDev) return;
	const root = webRoot();
	const server = webServer();
	const marker = path.join(root, ".complete");
	if (fs.existsSync(server) && fs.existsSync(marker)) return;
	if (!fs.existsSync(webTar)) {
		throw new Error(`web runtime archive missing at ${webTar}`);
	}
	const temp = `${root}.tmp`;
	fs.rmSync(temp, { recursive: true, force: true });
	fs.mkdirSync(temp, { recursive: true });
	log(`extracting web runtime to ${root}`);
	const result = require("node:child_process").spawnSync("tar", ["-xzf", webTar, "-C", temp], {
		stdio: "ignore",
	});
	if (result.status !== 0) {
		fs.rmSync(temp, { recursive: true, force: true });
		throw new Error(`web runtime extraction failed with status ${result.status}`);
	}
	fs.writeFileSync(path.join(temp, ".complete"), app.getVersion());
	fs.rmSync(root, { recursive: true, force: true });
	fs.renameSync(temp, root);
}

function spawnWeb() {
	ensureWebRuntime();
	const server = webServer();
	if (!fs.existsSync(server)) {
		throw new Error(`web sidecar missing at ${server}`);
	}
	// The packaged binary runs the Next server as a Node child. `ELECTRON_RUN_AS_NODE`
	// is a fuse the production build disables (RunAsNode off), so the child would
	// launch a second copy of the app instead of the server. Electron's utility
	// process is the supported Node environment and works with the fuse off.
	const child = utilityProcess.fork(server, [], {
		cwd: path.dirname(server),
		env: childEnv({
			NODE_ENV: "production",
			PORT: String(webPort),
			HOSTNAME: "127.0.0.1",
			NEXT_TELEMETRY_DISABLED: "1",
			EZCHAIN_WEB_MODE: "live",
			EZCHAIN_API_URL: `http://127.0.0.1:${apiPort}`,
			EZCHAIN_API_TOKEN: apiToken,
			EZCHAIN_PUBLIC_URL: `http://127.0.0.1:${webPort}`,
			EZCHAIN_DESKTOP: "1",
		}),
		stdio: "pipe",
		serviceName: "ezchain-web",
	});
	webChild = child;
	pipeChild("web", child);
	child.on("exit", (code) => {
		log(`web exited code=${code}`);
		if (webChild === child) webChild = null;
		if (intentionalStop.web) {
			intentionalStop.web = false;
			return;
		}
		if (!quitting) scheduleRestart("web");
	});
}

function scheduleRestart(which) {
	if (quitting || restarting) return;
	if (restartTimers[which]) return;
	if (starting) {
		// A start is in progress; retry once it has settled rather than spawning a duplicate.
		restartTimers[which] = setTimeout(() => {
			restartTimers[which] = null;
			scheduleRestart(which);
		}, 1000);
		return;
	}
	const delay = which === "api" ? apiBackoff : webBackoff;
	if (which === "api") apiBackoff = Math.min(apiBackoff * 2, 30000);
	else webBackoff = Math.min(webBackoff * 2, 30000);
	log(`scheduling ${which} restart in ${delay}ms`);
	restartTimers[which] = setTimeout(async () => {
		restartTimers[which] = null;
		if (starting || restarting || quitting) return;
		try {
			if (which === "api" && !apiChild) {
				spawnBackend();
				await waitFor(`http://127.0.0.1:${apiPort}/healthz`, 60000);
				apiBackoff = 1000;
			}
			if (which === "web" && !webChild) {
				spawnWeb();
				await waitFor(`http://127.0.0.1:${webPort}/desktop-health`, 60000);
				webBackoff = 1000;
			}
		} catch (error) {
			log(`${which} restart failed: ${error.message}`);
			scheduleRestart(which);
		}
	}, delay);
}

async function waitFor(url, timeoutMs) {
	const deadline = Date.now() + timeoutMs;
	let last = "";
	while (Date.now() < deadline) {
		try {
			const response = await fetch(url, { signal: AbortSignal.timeout(2500) });
			if (response.ok) return;
			last = `HTTP ${response.status}`;
		} catch (error) {
			last = error instanceof Error ? error.message : String(error);
		}
		await new Promise((resolve) => setTimeout(resolve, 500));
	}
	throw new Error(`timed out waiting for ${url} (${last})`);
}

async function startServices() {
	if (starting) return;
	starting = true;
	try {
		apiToken = loadToken();
		apiPort = await freePort();
		webPort = await freePort();
		log(`starting services: api=${apiPort} web=${webPort} data=${paths.dataDir}`);
		spawnBackend();
		await waitFor(`http://127.0.0.1:${apiPort}/readyz`, 90000);
		spawnWeb();
		await waitFor(`http://127.0.0.1:${webPort}/desktop-health`, 90000);
		log("services ready");
	} finally {
		starting = false;
	}
}

function terminateForRestart(child) {
	child.kill();
	setTimeout(() => {
		if (child.exitCode === null && child.pid) {
			log(`sidecar pid=${child.pid} ignored the stop request; sending SIGKILL`);
			try {
				process.kill(child.pid, "SIGKILL");
			} catch {
				// Already gone.
			}
		}
	}, 5000).unref?.();
}

async function stopChild(child, name) {
	if (!child) return;
	intentionalStop[name] = true;
	log(`stopping ${name} pid=${child.pid}`);
	child.kill();
	const exited = await Promise.race([
		new Promise((resolve) => child.once("exit", () => resolve(true))),
		new Promise((resolve) => setTimeout(() => resolve(false), 5000)),
	]);
	if (!exited && child.pid) {
		log(`${name} did not exit; sending SIGKILL`);
		try {
			process.kill(child.pid, "SIGKILL");
		} catch {
			// Already gone.
		}
	}
	intentionalStop[name] = false;
}

async function restartServices() {
	// A shell has no sidecars to restart; the tray's restart action reconnects instead.
	if (role === "remote") return reconnectHost();
	if (starting || restarting) return;
	restarting = true;
	for (const which of ["api", "web"]) {
		if (restartTimers[which]) {
			clearTimeout(restartTimers[which]);
			restartTimers[which] = null;
		}
	}
	await stopChild(webChild, "web");
	webChild = null;
	await stopChild(apiChild, "api");
	apiChild = null;
	try {
		await startServices();
		if (mainWindow) mainWindow.loadURL(`http://127.0.0.1:${webPort}/`);
	} catch (error) {
		log(`restart failed: ${error.message}`);
		dialog.showErrorBox(`${APP_NAME} could not restart`, `${error.message}\n\nLogs: ${logFile}`);
	} finally {
		restarting = false;
	}
}

function createSplash() {
	splash = new BrowserWindow({
		width: 420,
		height: 260,
		frame: false,
		resizable: false,
		alwaysOnTop: true,
		show: true,
		backgroundColor: "#161615",
		webPreferences: { sandbox: true, contextIsolation: true },
	});
	const html = `<!doctype html><meta charset="utf-8"><style>
		body{margin:0;background:#161615;color:#f2f2ef;font:14px system-ui;display:grid;place-items:center;height:100vh}
		main{text-align:center} .mark{font:700 28px/1 ui-monospace,monospace;letter-spacing:.08em}
		.sub{color:#a3a39c;margin-top:12px} .bar{width:220px;height:2px;background:#2c2c29;margin:24px auto 0;overflow:hidden}
		.bar i{display:block;width:80px;height:2px;background:#f2f2ef;animation:m 1.2s infinite ease-in-out}
		@keyframes m{0%{transform:translateX(-90px)}100%{transform:translateX(230px)}}
	</style><main><div class="mark">ezCHAIN</div><div class="sub">Starting the paper workstation…</div><div class="bar"><i></i></div></main>`;
	splash.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(html)}`);
	splash.on("closed", () => (splash = null));
}

function createFirstRun() {
	if (firstRun) {
		firstRun.show();
		firstRun.focus();
		return;
	}
	firstRun = new BrowserWindow({
		width: 560,
		height: 620,
		title: `${APP_NAME} — setup`,
		backgroundColor: "#161615",
		autoHideMenuBar: true,
		resizable: false,
		webPreferences: {
			preload: path.join(__dirname, "preload.cjs"),
			additionalArguments: ["--ezchain-setup-window"],
			contextIsolation: true,
			nodeIntegration: false,
			sandbox: true,
		},
	});
	firstRun.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(sender.FIRST_RUN_HTML)}`);
	firstRun.on("closed", () => (firstRun = null));
}

function createWindow() {
	if (mainWindow) {
		// A role change swaps the viewer (local web app vs remote read-only page). Reload
		// when the target changed; an ordinary show must not interrupt in-page navigation.
		if (loadedViewerUrl !== viewerUrl) {
			loadedViewerUrl = viewerUrl;
			mainWindow.loadURL(viewerUrl);
		}
		mainWindow.show();
		mainWindow.focus();
		return;
	}
	mainWindow = new BrowserWindow({
		width: 1440,
		height: 900,
		minWidth: 900,
		minHeight: 600,
		title: APP_NAME,
		backgroundColor: "#161615",
		autoHideMenuBar: true,
		show: false,
		webPreferences: {
			preload: path.join(__dirname, "preload.cjs"),
			contextIsolation: true,
			nodeIntegration: false,
			sandbox: true,
			webSecurity: true,
		},
	});
	if (!viewerUrl) viewerUrl = `http://127.0.0.1:${webPort}/`;
	loadedViewerUrl = viewerUrl;
	mainWindow.loadURL(viewerUrl);
	mainWindow.once("ready-to-show", () => {
		if (splash) splash.close();
		mainWindow.show();
		mainWindow.maximize();
		setTimeout(async () => {
			const bounds = mainWindow.getBounds();
			const viewport = await mainWindow.webContents.executeJavaScript(
				"({w: innerWidth, h: innerHeight, dpr: devicePixelRatio})",
			);
			log(`window bounds=${JSON.stringify(bounds)} viewport=${JSON.stringify(viewport)}`);
		}, 1500);
	});
	mainWindow.on("close", (event) => {
		if (quitting) return;
		event.preventDefault();
		mainWindow.hide();
	});
	mainWindow.webContents.setWindowOpenHandler(({ url }) => {
		const allowed =
			role === "remote"
				? url.startsWith("https://")
				: url.startsWith("http://127.0.0.1:") || url.startsWith("https://");
		if (allowed) shell.openExternal(url);
		return { action: "deny" };
	});
	mainWindow.webContents.on("will-navigate", (event, url) => {
		let same = url === viewerUrl;
		if (!same && role !== "remote") {
			try {
				same = new URL(url).origin === `http://127.0.0.1:${webPort}`;
			} catch {
				same = false;
			}
		}
		if (!same) {
			// A remote view never loads the host's web app. Its only navigation target is
			// the local read-only page, so a link to the operator's origin leaves the app.
			event.preventDefault();
			if (url.startsWith("http")) shell.openExternal(url);
		}
	});
	mainWindow.webContents.on("render-process-gone", (_event, details) => {
		log(`renderer gone: ${details.reason}`);
		if (!quitting && mainWindow) mainWindow.reload();
	});
	mainWindow.on("unresponsive", () => {
		log("renderer unresponsive; reloading");
		if (!quitting && mainWindow) mainWindow.reload();
	});
}

// Updates are user-controlled: a check only reports, a download needs the
// operator's consent, and install needs a second consent after the package has
// been verified. The feed is the project's own GitHub Releases.
function advanceUpdate(event) {
	try {
		updateState = updates.transition(updateState, event);
	} catch (error) {
		log(`update: ${error.message}`);
	}
	return updateState;
}

function showUpdateDialog(options) {
	const window = mainWindow || firstRun;
	return window ? dialog.showMessageBox(window, options) : dialog.showMessageBox(options);
}

async function offerUpdate(info) {
	const choice = await showUpdateDialog({
		type: "info",
		title: "Update available",
		message: `ezCHAIN ${info.version} is available`,
		detail: "Download it now? The package is verified before it can be installed.",
		buttons: ["Download", "Later"],
		defaultId: 0,
		cancelId: 1,
	});
	if (choice.response !== 0) {
		advanceUpdate("decline");
		return;
	}
	advanceUpdate("accept");
	try {
		await autoUpdater.downloadUpdate();
	} catch (error) {
		advanceUpdate("error");
		log(`update: download failed: ${error.message}`);
	}
}

async function offerInstall(event) {
	advanceUpdate("done");
	const files = (event.files && event.files.length > 0 && event.files) || (updateInfo && updateInfo.files) || [];
	const check = updates.verifyChecksum(event.downloadedFile, files[0] && files[0].sha512);
	if (!check.ok) {
		advanceUpdate("error");
		log(`update: refused: ${check.reason}`);
		return;
	}
	const choice = await showUpdateDialog({
		type: "info",
		title: "Update ready",
		message: `ezCHAIN ${event.version} is downloaded and verified`,
		detail: "Restart now to install it. Your ledger stays in the data directory.",
		buttons: ["Restart and install", "Later"],
		defaultId: 0,
		cancelId: 1,
	});
	if (!updates.mayInstall(updateState, choice.response === 0)) {
		advanceUpdate("later");
		return;
	}
	advanceUpdate("confirm");
	installingUpdate = true;
	app.quit();
}

async function checkForUpdates({ interactive = false } = {}) {
	if (isDev) {
		if (interactive) {
			await showUpdateDialog({
				type: "info",
				title: "Updates",
				message: "Development builds do not update.",
				detail: "Packaged builds check the project's GitHub Releases for a signed release.",
				buttons: ["OK"],
			});
		}
		return;
	}
	if (!["idle", "error"].includes(updateState)) return;
	advanceUpdate(updateState === "error" ? "retry" : "check");
	try {
		await autoUpdater.checkForUpdates();
	} catch (error) {
		advanceUpdate("error");
		log(`update: check failed: ${error.message}`);
		if (interactive) {
			await showUpdateDialog({
				type: "warning",
				title: "Updates",
				message: "Could not check for updates.",
				detail: "The app keeps working. Try again from the tray menu.",
				buttons: ["OK"],
			});
		}
	}
}

function setUpdater() {
	if (isDev) return;
	autoUpdater.autoDownload = false;
	autoUpdater.autoInstallOnAppQuit = false;
	autoUpdater.logger = {
		info: (...args) => log(`update: ${args.join(" ")}`),
		warn: (...args) => log(`update: ${args.join(" ")}`),
		error: (...args) => log(`update: ${args.join(" ")}`),
		debug: () => {},
	};
	autoUpdater.on("update-available", (info) => {
		if (!updates.isNewer(app.getVersion(), info.version)) return;
		updateInfo = info;
		advanceUpdate("available");
		void offerUpdate(info);
	});
	autoUpdater.on("update-not-available", () => advanceUpdate("none"));
	autoUpdater.on("update-downloaded", (event) => void offerInstall(event));
	autoUpdater.on("error", (error) => {
		advanceUpdate("error");
		log(`update: ${error.message}`);
	});
}

function createTray() {
	try {
		const image = nativeImage.createFromPath(iconPath).resize({ width: 22, height: 22 });
		if (image.isEmpty()) return;
		tray = new Tray(image);
		tray.setToolTip(APP_NAME);
		rebuildTray = () => {
			const login = app.getLoginItemSettings().openAtLogin;
			const remote = role === "remote";
			tray.setContextMenu(
				Menu.buildFromTemplate([
					{ label: "Open ezCHAIN", click: () => (mainWindow || firstRun)?.show() },
					{
						label: remote ? "Reconnect to host" : "Restart services",
						click: () => void (remote ? reconnectHost() : restartServices()),
					},
					{ type: "separator" },
					{ label: "Open logs", click: () => shell.openPath(logFile) },
					{ label: "Open data folder", click: () => shell.openPath(paths ? paths.dataDir : configDir) },
					{ label: "Setup…", click: () => createFirstRun() },
					{ label: "Check for updates…", click: () => void checkForUpdates({ interactive: true }) },
					...(process.platform === "linux"
						? []
						: [
								{
									label: "Start at login",
									type: "checkbox",
									checked: login,
									click: (item) => app.setLoginItemSettings({ openAtLogin: item.checked }),
								},
							]),
					{ type: "separator" },
					{ label: "Quit", click: () => app.quit() },
				]),
			);
		};
		rebuildTray();
		tray.on("click", () => (mainWindow || firstRun)?.show());
	} catch (error) {
		log(`tray unavailable: ${error.message}`);
	}
}

function createMenu() {
	Menu.setApplicationMenu(
		Menu.buildFromTemplate([
			{
				label: "File",
				submenu: [
					{ label: "Open logs", click: () => shell.openPath(logFile) },
					{ label: "Open data folder", click: () => shell.openPath(paths ? paths.dataDir : configDir) },
					{ label: "Setup…", click: () => createFirstRun() },
					{ label: "Check for updates…", click: () => void checkForUpdates({ interactive: true }) },
					{ type: "separator" },
					{ role: "quit" },
				],
			},
			{
				label: "View",
				submenu: [
					{ role: "reload" },
					...(isDev ? [{ role: "toggleDevTools" }] : []),
					{ type: "separator" },
					{ role: "resetZoom" },
					{ role: "zoomIn" },
					{ role: "zoomOut" },
				],
			},
			{ label: "Help", submenu: [{ label: "ezCHAIN docs", click: () => shell.openExternal("https://github.com/0xJ1nn/ezchain") }] },
		]),
	);
}

function startWatchdog() {
	if (watchdogTimer) return;
	watchdogTimer = setInterval(async () => {
		if (quitting || starting || restarting || !apiPort || !webPort) return;
		const probedApi = apiChild;
		const probedWeb = webChild;
		try {
			await waitFor(`http://127.0.0.1:${apiPort}/healthz`, 3000);
		} catch {
			if (probedApi && apiChild === probedApi) {
				log("watchdog: api unhealthy; restarting");
				terminateForRestart(probedApi);
			} else if (!apiChild) {
				scheduleRestart("api");
			}
		}
		try {
			await waitFor(`http://127.0.0.1:${webPort}/desktop-health`, 3000);
		} catch {
			if (probedWeb && webChild === probedWeb) {
				log("watchdog: web unhealthy; restarting");
				terminateForRestart(probedWeb);
			} else if (!webChild) {
				scheduleRestart("web");
			}
		}
	}, 15000);
}

// The connection state belongs to the supervisor, not the page. Every transition is
// broadcast to the windows, and an unreachable host is retried on the fixed 30 s clock
// in sender.RedialController. A remote role never falls back to the local one: the only
// way out of "unreachable" is a successful retry or the operator changing the setup.
function publishConnection(next) {
	connection = next;
	const detail = connection.error ? `: ${connection.error}` : "";
	log(`connection ${connection.state}${detail}`);
	for (const window of [mainWindow, firstRun]) {
		if (window && !window.isDestroyed()) {
			window.webContents.send("desktop:connection-state", connection);
		}
	}
}

function connectionTarget() {
	if (role === "ssh" && setup?.ssh) return startSshTunnel(setup.ssh);
	if (hostUrl) return testHost(hostUrl).then(() => hostUrl);
	return Promise.reject(new Error("no host is configured to reconnect to"));
}

function ensureRedial() {
	if (redial) return redial;
	redial = new sender.RedialController({
		attempt: async () => {
			const url = await connectionTarget();
			log(`reconnected to ${url}`);
			if (mainWindow && !mainWindow.isDestroyed()) mainWindow.loadURL(viewerUrl);
			return url;
		},
		onState: publishConnection,
	});
	connection = redial.snapshot();
	return redial;
}

function markConnectionLost(error) {
	if (role !== "remote" && role !== "ssh") return;
	ensureRedial().markLost(error && error.message ? error.message : String(error));
}

function stopRedial() {
	if (redial) redial.stop();
	redial = null;
}

function resetConnection(url) {
	stopRedial();
	connection = sender.initialConnectionState(url);
	publishConnection(connection);
}

// Reconnecting is a read-only probe and a reload of the local view. It never touches a
// process on the host, so a lost connection cannot end a strategy running there.
async function stopSshTunnel() {
	if (sshChild) {
		try { sshChild.kill("SIGTERM"); } catch {}
		sshChild = null;
	}
	sshLocalPort = null;
}

async function startSshTunnel(ssh) {
	await stopSshTunnel();
	const localPort = await freePort();
	const args = [
		"-N",
		"-L",
		`${localPort}:127.0.0.1:${ssh.remotePort || 8787}`,
		"-p",
		String(ssh.port || 22),
		"-i",
		ssh.keyPath,
		"-o",
		"ExitOnForwardFailure=yes",
		"-o",
		"BatchMode=yes",
		`${ssh.user}@${ssh.host}`,
	];
	const child = spawn("ssh", args, { stdio: ["ignore", "pipe", "pipe"] });
	sshChild = child;
	pipeChild("ssh", child);
	child.on("exit", (code, signal) => {
		if (sshChild !== child) return;
		sshChild = null;
		sshLocalPort = null;
		if (quitting) return;
		log(`ssh tunnel exited code=${code} signal=${signal}`);
		markConnectionLost(new Error(`SSH tunnel exited (${signal || code})`));
	});
	// A tunnel that never becomes healthy is not a connection. Let the timeout surface so
	// startRole's catch reports it instead of showing a dead host as connected.
	try {
		await waitFor(`http://127.0.0.1:${localPort}/healthz`, 15000);
	} catch (error) {
		await stopSshTunnel();
		throw error;
	}
	sshLocalPort = localPort;
	hostUrl = `http://127.0.0.1:${localPort}`;
	return hostUrl;
}

async function reconnectHost() {
	if (role === "local") return restartServices();
	try {
		const url = await connectionTarget();
		resetConnection(url);
		if (mainWindow) mainWindow.loadURL(viewerUrl);
		return true;
	} catch (error) {
		log(`reconnect failed: ${error.message}`);
		markConnectionLost(error);
		dialog.showErrorBox(`${APP_NAME} could not reconnect`, `${error.message}\n\nLogs: ${logFile}`);
		return false;
	}
}

// Leaving the local role tears down everything it owned: watchdog, restart timers and
// both sidecars. A shell labelled remote must not still supervise a local host.
async function stopLocalHost() {
	if (watchdogTimer) {
		clearInterval(watchdogTimer);
		watchdogTimer = null;
	}
	for (const which of ["api", "web"]) {
		if (restartTimers[which]) {
			clearTimeout(restartTimers[which]);
			restartTimers[which] = null;
		}
	}
	await stopChild(webChild, "web");
	webChild = null;
	await stopChild(apiChild, "api");
	apiChild = null;
	await stopSshTunnel();
	stopRedial();
	apiToken = null;
	apiPort = null;
	webPort = null;
}

async function startRole(config) {
	const previousRole = role;
	role = config.role;
	hostUrl = config.url || null;
	const plan = sender.rolePlan(role);
	if (
		sender.needsLocalTeardown(previousRole, {
			apiChild,
			webChild,
			watchdog: watchdogTimer,
		}) ||
		previousRole === "ssh"
	) {
		await stopLocalHost();
		loadedViewerUrl = null;
	}
	if (plan.spawnSidecars) {
		try {
			await startServices();
		} catch (error) {
			log(`startup failed: ${error.message}`);
			if (splash) splash.close();
			dialog.showErrorBox(`${APP_NAME} could not start`, `${error.message}\n\nLogs: ${logFile}`);
			if (tray) tray.displayBalloon?.({ title: APP_NAME, content: "Services failed to start. Use Restart services." });
			return false;
		}
		viewerUrl = `http://127.0.0.1:${webPort}/`;
	} else {
		if (role === "ssh" && config.ssh) {
			try {
				await startSshTunnel(config.ssh);
			} catch (error) {
				log(`ssh tunnel failed: ${error.message}`);
				if (splash) splash.close();
				dialog.showErrorBox(`${APP_NAME} could not connect over SSH`, `${error.message}\n\nLogs: ${logFile}`);
				return false;
			}
		}
		viewerUrl = `data:text/html;charset=utf-8,${encodeURIComponent(sender.REMOTE_VIEWER_HTML)}`;
	}
	if (!plan.spawnSidecars) resetConnection(hostUrl);
	if (splash) splash.close();
	if (firstRun) {
		firstRun.close();
		firstRun = null;
	}
	createWindow();
	rebuildTray();
	if (plan.watchdog) startWatchdog();
	return true;
}

// The bundled web server sends the nonce policy itself; this desktop copy is a
// fallback for that origin only and never replaces a header the server set. A remote
// host or a data: page is left untouched: injecting a nonce policy into HTML that was
// not rendered with that nonce would break it instead of protecting it.
function installContentSecurityPolicy() {
	const { session } = require("electron");
	session.defaultSession.webRequest.onHeadersReceived((details, callback) => {
		const local = webPort && details.url.startsWith(`http://127.0.0.1:${webPort}/`);
		if (!local) {
			callback({ responseHeaders: details.responseHeaders });
			return;
		}
		const responseHeaders = { ...details.responseHeaders };
		const hasPolicy = Object.keys(responseHeaders).some(
			(header) => header.toLowerCase() === "content-security-policy",
		);
		if (!hasPolicy) {
			const nonce = crypto.randomBytes(16).toString("base64");
			responseHeaders["Content-Security-Policy"] = [cspHeader(nonce)];
		}
		callback({ responseHeaders });
	});
}

async function boot() {
	setInterval(rotateLog, 60000);
	installContentSecurityPolicy();
	createTray();
	createMenu();
	setUpdater();
	void checkForUpdates();
	const saved = loadSetup();
	if (!saved) {
		createFirstRun();
		return;
	}
	applySetup(saved, false);
	createSplash();
	await startRole(setup);
}

if (!app.requestSingleInstanceLock()) {
	app.quit();
} else {
	app.setAppUserModelId("io.ezchain.workstation");
	app.on("second-instance", () => {
		const windowToShow = mainWindow || firstRun;
		if (windowToShow) {
			windowToShow.show();
			windowToShow.focus();
		}
	});
	app.on("before-quit", async (event) => {
		if (quitting) return;
		event.preventDefault();
		quitting = true;
		if (watchdogTimer) clearInterval(watchdogTimer);
		stopRedial();
		for (const which of ["api", "web"]) {
			if (restartTimers[which]) {
				clearTimeout(restartTimers[which]);
				restartTimers[which] = null;
			}
		}
		await stopChild(webChild, "web");
		await stopChild(apiChild, "api");
		// The tunnel is a child of this app too: left alone, `ssh` outlives it and keeps the
		// forwarded port open.
		await stopSshTunnel();
		if (installingUpdate) {
			// electron-updater spawns the installer and quits; this second quit
			// passes through because `quitting` is already set.
			installingUpdate = false;
			autoUpdater.quitAndInstall(false, true);
			return;
		}
		app.exit(0);
	});
	app.on("window-all-closed", () => {
		// Stay resident in the tray: the API, scheduler and market monitor keep running.
	});
	app.on("activate", () => {
		if (mainWindow) mainWindow.show();
		else if (firstRun) firstRun.show();
	});
	app.whenReady().then(boot);
}

ipcMain.handle("desktop:restart", () => restartServices());
ipcMain.handle("desktop:open-logs", () => shell.openPath(logFile));
ipcMain.handle("desktop:open-data", () => shell.openPath(paths ? paths.dataDir : configDir));

// Reconfiguration is a trusted operation. Only the setup window's own renderer may ask for
// it; the dashboard loads the web app in a different WebContents and a script there must
// not be able to stop the local host, re-point the view or move the data directory. The
// preload withholds these calls from that window, and this check holds even if a renderer
// manages to reach the channel directly. Setting up again is opened from the tray or the
// application menu, keeps the ledger and writes only the one host.json.
function assertSetupSender(event) {
	if (!sender.isSetupSender(event.sender.id, firstRun ? firstRun.webContents.id : null)) {
		throw new Error("setup changes are only accepted from the setup window");
	}
}

ipcMain.handle("desktop:setup-preview", (event, draft) => {
	assertSetupSender(event);
	const candidate = sender.normalizeSetup(
		{ ...(setup ? setupRecord() : {}), ...(draft || {}) },
		configDir,
	);
	const candidatePaths = sender.setupPaths(candidate, configDir);
	return sender.setupSummary(candidate, candidatePaths, {
		hasRemoteToken: Boolean(
			candidate.role === "remote" && readRemoteToken(candidatePaths),
		),
	});
});

ipcMain.handle("desktop:backup-now", (event) => {
	assertSetupSender(event);
	if (!paths) throw new Error("finish setup before taking a backup");
	return sender.backupDatabase({ dbFile: paths.dbFile, backupDir: paths.backupDir });
});

ipcMain.handle("desktop:finish-setup", async (event, draft) => {
	assertSetupSender(event);
	const draftToken = typeof draft?.token === "string" ? draft.token.trim() : "";
	let candidate;
	try {
		candidate = sender.normalizeSetup(
			{ ...(setup ? setupRecord() : {}), ...(draft || {}) },
			configDir,
		);
	} catch (error) {
		throw new Error(error.message);
	}
	const candidatePaths = sender.setupPaths(candidate, configDir);
	if (candidate.role === "remote") {
		if (draftToken) writeRemoteToken(draftToken, candidatePaths);
		const token = draftToken || readRemoteToken(candidatePaths);
		if (!token) {
			throw new Error("a remote gateway needs its deployment token");
		}
		await testHost(candidate.url, token);
	} else {
		// The default backup directory is created for the operator; a custom one must
		// already exist and be writable, and a bad path is refused before saving.
		const defaultBackup = path.join(candidatePaths.dataDir, "backups");
		if (candidatePaths.backupDir === defaultBackup) {
			fs.mkdirSync(candidatePaths.backupDir, { recursive: true });
		}
		const check = sender.validateBackupDir(candidatePaths.backupDir);
		if (!check.ok) throw new Error(check.reason);
	}
	applySetup(candidate, true);
	await startRole(setup);
	return sender.setupSummary(setup, paths, { hasRemoteToken: Boolean(remoteToken) });
});

ipcMain.handle("desktop:remote-config", () => ({ role, url: hostUrl }));
ipcMain.handle("desktop:connection-state", () => connection);

// The only channel from the read-only view to a host. The sender refuses every write
// method and every path outside the read allowlist, and drops all credential headers.
ipcMain.handle("desktop:remote-read", async (_event, requestPath) => {
	if ((role !== "remote" && role !== "ssh") || !hostUrl) {
		throw new Error("remote reads are only available after attaching to a host");
	}
	const request = sender.buildRemoteRequest({
		baseUrl: hostUrl,
		path: requestPath,
		token: remoteToken,
		// An SSH tunnel forwards to loopback over plain HTTP; a remote host stays HTTPS.
		allowLoopbackHttp: role === "ssh",
	});
	let response;
	try {
		response = await fetch(request.url, request.init);
	} catch (error) {
		markConnectionLost(error);
		throw error;
	}
	const body = await response.text();
	if (!response.ok) {
		if (response.status >= 500) markConnectionLost(new Error(`host returned HTTP ${response.status}`));
		throw new Error(`host returned HTTP ${response.status}`);
	}
	return { status: response.status, body };
});

process.on("uncaughtException", (error) => log(`uncaught: ${error.stack || error.message}`));
process.on("unhandledRejection", (error) => log(`unhandled: ${String(error)}`));
