// SPDX-License-Identifier: AGPL-3.0-or-later
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { normalizeProfile, MemoryTokenStore, FileTokenStore, ProfileStore, GatewayConnection } from "../src/index.js";

test("normalizeProfile requires valid type", () => {
  assert.throws(() => normalizeProfile({ type: "bogus" }), /type/);
});

test("normalizeProfile local uses http loopback by default", () => {
  const p = normalizeProfile({ type: "local" });
  assert.equal(p.type, "local");
  assert.equal(p.url, "http://127.0.0.1:8787");
});

test("normalizeProfile remote requires https", () => {
  assert.throws(() => normalizeProfile({ type: "remote", url: "http://evil.example" }), /https/);
  const p = normalizeProfile({ type: "remote", url: "https://gateway.example" });
  assert.equal(p.url, "https://gateway.example");
});

test("memory token store works", async () => {
  const store = new MemoryTokenStore();
  assert.equal(await store.get("p1"), null);
  await store.set("p1", "tok");
  assert.equal(await store.get("p1"), "tok");
  await store.set("p1", null);
  assert.equal(await store.get("p1"), null);
});

test("file token store persists", async () => {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "gwclient-"));
  const file = path.join(dir, "tokens.json");
  const store = new FileTokenStore(file);
  await store.set("p1", "tok123");
  const store2 = new FileTokenStore(file);
  assert.equal(await store2.get("p1"), "tok123");
});

test("profile store upsert/list/remove", async () => {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "gwclient-"));
  const file = path.join(dir, "profiles.json");
  const store = new ProfileStore(file);
  const p = await store.upsert({ type: "local", name: "dev" });
  const listed = await store.list();
  assert.equal(listed.length, 1);
  assert.equal(listed[0].id, p.id);
  await store.remove(p.id);
  assert.equal((await store.list()).length, 0);
});

test("gateway connection connects with token and sets state", async () => {
  const calls = [];
  const fetchImpl = async (url, opts) => {
    calls.push({ url, opts });
    if (opts?.headers?.Authorization !== "Bearer tok") return { ok: false, status: 401 };
    return { ok: true, status: 200, json: async () => ({ status: "ok" }) };
  };
  const profile = normalizeProfile({ type: "remote", url: "https://g.example" });
  const tokens = new MemoryTokenStore();
  await tokens.set(profile.id, "tok");
  const conn = new GatewayConnection({ profile, tokenStore: tokens, fetchImpl, redialMs: 100000 });
  await conn.connect();
  assert.equal(conn.state, "connected");
  await conn.close();
});

test("gateway connection reports auth failure", async () => {
  const fetchImpl = async () => ({ ok: false, status: 401 });
  const profile = normalizeProfile({ type: "remote", url: "https://g.example" });
  const conn = new GatewayConnection({ profile, tokenStore: new MemoryTokenStore(), fetchImpl, redialMs: 100000 });
  await conn.connect();
  assert.equal(conn.state, "disconnected");
  assert.match(conn.lastError || "", /authentication/i);
  await conn.close();
});
