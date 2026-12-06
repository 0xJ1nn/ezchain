// SPDX-License-Identifier: AGPL-3.0-or-later
import { spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";

const REDIAL_MS = 30_000;
const DEFAULT_LOCAL_URL = "http://127.0.0.1:8787";

export function normalizeProfile(input) {
  const profile = input && typeof input === "object" ? input : {};
  const type = profile.type;
  if (!["local", "remote", "ssh"].includes(type)) {
    throw new Error("profile.type must be local, remote, or ssh");
  }
  const id = typeof profile.id === "string" && profile.id ? profile.id : randomUUID();
  const name =
    typeof profile.name === "string" && profile.name.trim()
      ? profile.name.trim()
      : type === "local"
        ? "Local gateway"
        : type === "remote"
          ? "Remote gateway"
          : "SSH gateway";
  const base = { id, name, type };
  if (type === "local") {
    const url = normalizeHttpUrl(profile.url || DEFAULT_LOCAL_URL, { allowHttp: true });
    return { ...base, url };
  }
  if (type === "remote") {
    const url = normalizeHttpUrl(profile.url, { allowHttp: false });
    return { ...base, url };
  }
  const host = requireString(profile.host, "profile.host");
  const user = requireString(profile.user, "profile.user");
  const keyPath = expandHome(requireString(profile.keyPath, "profile.keyPath"));
  const port = Number.isInteger(profile.port) ? profile.port : 22;
  const remotePort = Number.isInteger(profile.remotePort) ? profile.remotePort : 8787;
  if (port < 1 || port > 65535) throw new Error("profile.port must be a valid port");
  if (remotePort < 1 || remotePort > 65535) throw new Error("profile.remotePort must be a valid port");
  return { ...base, host, user, keyPath, port, remotePort };
}

function requireString(value, name) {
  if (typeof value !== "string" || !value.trim()) throw new Error(`${name} is required`);
  return value.trim();
}

function expandHome(value) {
  if (value === "~") return os.homedir();
  if (value.startsWith("~/")) return path.join(os.homedir(), value.slice(2));
  return value;
}

export function normalizeHttpUrl(raw, { allowHttp }) {
  let url;
  try {
    url = new URL(String(raw));
  } catch {
    throw new Error("invalid URL");
  }
  if (url.protocol !== "https:" && !(allowHttp && url.protocol === "http:")) {
    throw new Error(allowHttp ? "URL must use http or https" : "remote gateway URL must use https");
  }
  if (url.protocol === "http:" && !isLoopback(url.hostname)) {
    throw new Error("plain HTTP is only allowed for loopback");
  }
  url.pathname = url.pathname.replace(/\/+$/, "") || "/";
  return url.toString().replace(/\/$/, "");
}

function isLoopback(hostname) {
  return hostname === "localhost" || hostname === "127.0.0.1" || hostname === "::1" || hostname === "[::1]";
}

export class MemoryTokenStore {
  constructor() {
    this.map = new Map();
  }
  async get(profileId) {
    return this.map.get(profileId) ?? null;
  }
  async set(profileId, token) {
    if (!token) this.map.delete(profileId);
    else this.map.set(profileId, token);
  }
  async delete(profileId) {
    this.map.delete(profileId);
  }
}

export class FileTokenStore {
  constructor(filePath) {
    this.filePath = filePath;
  }
  async #read() {
    try {
      return JSON.parse(await fs.readFile(this.filePath, "utf8"));
    } catch {
      return {};
    }
  }
  async get(profileId) {
    const data = await this.#read();
    return typeof data[profileId] === "string" ? data[profileId] : null;
  }
  async set(profileId, token) {
    const data = await this.#read();
    if (!token) delete data[profileId];
    else data[profileId] = token;
    await fs.mkdir(path.dirname(this.filePath), { recursive: true });
    await fs.writeFile(this.filePath, JSON.stringify(data, null, 2) + "\n", { mode: 0o600 });
  }
  async delete(profileId) {
    await this.set(profileId, null);
  }
}

export class KeychainTokenStore {
  constructor({ service = "io.ezchain.gateway", fallbackFile } = {}) {
    this.service = service;
    this.fallback = fallbackFile ? new FileTokenStore(fallbackFile) : null;
  }
  async get(profileId) {
    if (process.platform === "darwin") {
      const out = await runCapture("security", ["find-generic-password", "-s", this.service, "-a", profileId, "-w"]);
      if (out.code === 0) return out.stdout.trim() || null;
    }
    return this.fallback ? this.fallback.get(profileId) : null;
  }
  async set(profileId, token) {
    if (!token) return this.delete(profileId);
    if (process.platform === "darwin") {
      const out = await runCapture("security", ["add-generic-password", "-U", "-s", this.service, "-a", profileId, "-w", token]);
      if (out.code === 0) return;
    }
    if (this.fallback) return this.fallback.set(profileId, token);
    throw new Error("no keychain backend available");
  }
  async delete(profileId) {
    if (process.platform === "darwin") {
      await runCapture("security", ["delete-generic-password", "-s", this.service, "-a", profileId]);
    }
    if (this.fallback) await this.fallback.delete(profileId);
  }
}

function runCapture(command, args) {
  return new Promise((resolve) => {
    const child = spawn(command, args, { stdio: ["ignore", "pipe", "pipe"] });
    let stdout = "";
    let stderr = "";
    child.stdout.on("data", (d) => (stdout += d));
    child.stderr.on("data", (d) => (stderr += d));
    child.on("error", (error) => resolve({ code: 127, stdout, stderr: error.message }));
    child.on("close", (code) => resolve({ code: code ?? 1, stdout, stderr }));
  });
}

export class ProfileStore {
  constructor(filePath) {
    this.filePath = filePath;
  }
  async list() {
    try {
      const raw = JSON.parse(await fs.readFile(this.filePath, "utf8"));
      const list = Array.isArray(raw) ? raw : Array.isArray(raw?.profiles) ? raw.profiles : [];
      return list.map((p) => normalizeProfile(p));
    } catch {
      return [];
    }
  }
  async save(profiles) {
    const normalized = profiles.map((p) => normalizeProfile(p));
    await fs.mkdir(path.dirname(this.filePath), { recursive: true });
    await fs.writeFile(this.filePath, JSON.stringify({ profiles: normalized }, null, 2) + "\n", { mode: 0o600 });
    return normalized;
  }
  async upsert(profile) {
    const profiles = await this.list();
    const normalized = normalizeProfile(profile);
    const idx = profiles.findIndex((p) => p.id === normalized.id);
    if (idx >= 0) profiles[idx] = normalized;
    else profiles.push(normalized);
    await this.save(profiles);
    return normalized;
  }
  async remove(profileId) {
    const profiles = await this.list();
    const next = profiles.filter((p) => p.id !== profileId);
    await this.save(next);
    return next;
  }
}

export class GatewayConnection {
  constructor({ profile, tokenStore, fetchImpl = fetch, redialMs = REDIAL_MS, sshLauncher }) {
    this.profile = normalizeProfile(profile);
    this.tokenStore = tokenStore;
    this.fetchImpl = fetchImpl;
    this.redialMs = redialMs;
    this.sshLauncher = sshLauncher || defaultSshLauncher;
    this.state = "disconnected";
    this.lastError = null;
    this.url = this.profile.type === "ssh" ? null : this.profile.url;
    this.listeners = new Set();
    this._timer = null;
    this._closed = false;
    this._ssh = null;
  }

  onState(listener) {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  _emit() {
    const snapshot = this.snapshot();
    for (const l of this.listeners) l(snapshot);
  }

  snapshot() {
    return {
      profileId: this.profile.id,
      type: this.profile.type,
      state: this.state,
      url: this.url,
      lastError: this.lastError,
    };
  }

  async connect() {
    this._closed = false;
    await this._attempt();
    this._schedule();
    return this.snapshot();
  }

  async _attempt() {
    this.state = "connecting";
    this._emit();
    try {
      if (this.profile.type === "ssh") {
        await this._ensureSsh();
      } else {
        this.url = this.profile.url;
      }
      await this._probe();
      this.state = "connected";
      this.lastError = null;
    } catch (err) {
      this.state = "disconnected";
      this.lastError = err instanceof Error ? err.message : String(err);
    }
    this._emit();
  }

  async _probe() {
    const token = this.tokenStore ? await this.tokenStore.get(this.profile.id) : null;
    const headers = {};
    if (token) headers.Authorization = `Bearer ${token}`;
    const response = await this.fetchImpl(`${this.url}/healthz`, { headers });
    if (response.status === 401 || response.status === 403) {
      throw new Error("authentication required");
    }
    if (!response.ok) {
      throw new Error(`gateway unhealthy (${response.status})`);
    }
  }

  async _ensureSsh() {
    if (this._ssh && this._ssh.url) {
      this.url = this._ssh.url;
      return;
    }
    if (this._ssh) {
      await this._ssh.close().catch(() => {});
      this._ssh = null;
    }
    this._ssh = await this.sshLauncher(this.profile);
    this.url = this._ssh.url;
  }

  _schedule() {
    if (this._timer || this._closed) return;
    this._timer = setInterval(() => {
      if (this._closed) return;
      if (this.state === "connected") {
        this._probe().catch((err) => {
          this.state = "disconnected";
          this.lastError = err instanceof Error ? err.message : String(err);
          this._emit();
        });
        return;
      }
      this._attempt().catch(() => {});
    }, this.redialMs);
    this._timer.unref?.();
  }

  async close() {
    this._closed = true;
    if (this._timer) clearInterval(this._timer);
    this._timer = null;
    if (this._ssh) await this._ssh.close().catch(() => {});
    this._ssh = null;
    this.state = "disconnected";
    this._emit();
  }
}

export async function defaultSshLauncher(profile) {
  const localPort = await freePort();
  const args = [
    "-N",
    "-L",
    `${localPort}:127.0.0.1:${profile.remotePort}`,
    "-p",
    String(profile.port),
    "-i",
    profile.keyPath,
    "-o",
    "ExitOnForwardFailure=yes",
    "-o",
    "BatchMode=yes",
    `${profile.user}@${profile.host}`,
  ];
  const child = spawn("ssh", args, { stdio: ["ignore", "pipe", "pipe"] });
  await waitForPort(localPort, child);
  return {
    url: `http://127.0.0.1:${localPort}`,
    close: async () => {
      if (!child.killed) child.kill("SIGTERM");
    },
  };
}

function freePort() {
  return import("node:net").then(
    (net) =>
      new Promise((resolve, reject) => {
        const srv = net.createServer();
        srv.listen(0, "127.0.0.1", () => {
          const addr = srv.address();
          const port = typeof addr === "object" && addr ? addr.port : 0;
          srv.close((err) => (err ? reject(err) : resolve(port)));
        });
        srv.on("error", reject);
      }),
  );
}

function waitForPort(port, child) {
  const deadline = Date.now() + 5000;
  return new Promise((resolve, reject) => {
    const onExit = (code) => reject(new Error(`ssh exited (${code})`));
    child.once("exit", onExit);
    const tick = async () => {
      if (Date.now() > deadline) {
        child.off("exit", onExit);
        try { child.kill("SIGTERM"); } catch {}
        reject(new Error("ssh tunnel did not open"));
        return;
      }
      try {
        const net = await import("node:net");
        await new Promise((ok, bad) => {
          const s = net.createConnection(port, "127.0.0.1");
          s.on("connect", () => { s.destroy(); ok(); });
          s.on("error", bad);
        });
        child.off("exit", onExit);
        resolve();
      } catch {
        setTimeout(tick, 100);
      }
    };
    tick();
  });
}

export { REDIAL_MS };
