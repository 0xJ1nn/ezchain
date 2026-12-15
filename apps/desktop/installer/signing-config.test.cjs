// SPDX-License-Identifier: AGPL-3.0-or-later
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const desktop = path.join(__dirname, "..");
const config = require(path.join(desktop, "package.json"));
const { EXPECTED, checkWire } = require(path.join(desktop, "scripts", "check-fuses.cjs"));

test("macOS packaging is hardened and wired to the entitlements and signing hooks", () => {
  const mac = config.build.mac;
  assert.equal(mac.hardenedRuntime, true);
  assert.equal(mac.gatekeeperAssess, false);
  assert.ok(fs.existsSync(path.join(desktop, mac.entitlements)));
  assert.ok(fs.existsSync(path.join(desktop, mac.entitlementsInherit)));
  assert.ok(fs.existsSync(path.join(desktop, config.build.afterPack)));
  assert.ok(fs.existsSync(path.join(desktop, config.build.afterSign)));
});

test("the entitlements allow JIT and unsigned executable memory, nothing broader", () => {
  const plist = fs.readFileSync(path.join(desktop, "resources/entitlements.mac.plist"), "utf8");
  assert.match(plist, /com\.apple\.security\.cs\.allow-jit/);
  assert.match(plist, /com\.apple\.security\.cs\.allow-unsigned-executable-memory/);
  assert.doesNotMatch(plist, /disable-library-validation/);
  assert.doesNotMatch(plist, /allow-dyld-environment-variables/);
});

test("the fuse read-back accepts the configured wire and names a weakened one", () => {
  const wire = {};
  for (const [option, expected] of Object.entries(EXPECTED)) wire[option] = expected ? 49 : 48;
  assert.deepEqual(checkWire(wire), []);
  wire[0] = 49;
  assert.deepEqual(checkWire(wire), ["RunAsNode: expected off, read on"]);
});

test("the signing hooks do nothing without the owner-held credentials", async () => {
  delete process.env.APPLE_KEYCHAIN_PROFILE;
  delete process.env.CSC_NAME;
  const notarize = require(path.join(desktop, "scripts", "notarize.cjs"));
  const signSidecar = require(path.join(desktop, "scripts", "sign-sidecar.cjs"));
  const context = {
    electronPlatformName: "darwin",
    appOutDir: "/nonexistent",
    packager: { appInfo: { productFilename: "ezCHAIN" } },
  };
  await notarize(context);
  await signSidecar(context);
  await notarize({ ...context, electronPlatformName: "linux" });
});
