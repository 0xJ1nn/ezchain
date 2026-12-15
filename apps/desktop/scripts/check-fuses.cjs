#!/usr/bin/env node
// SPDX-License-Identifier: AGPL-3.0-or-later
// Read the Electron fuse wire back from a packaged binary and refuse anything
// weaker than the build claims. electron-builder writes the fuses from the
// `electronFuses` block in package.json; this is the independent read-back the
// issue asks for, so a build that silently skipped the flip is caught.
//
//   node apps/desktop/scripts/check-fuses.cjs /path/to/ezCHAIN.app/Contents/MacOS/ezchain
//
// FuseState values are the wire bytes: 49 is enabled, 48 is disabled.
const { FuseV1Options, getCurrentFuseWire } = require("@electron/fuses");

const ENABLED = 49;

// Keep this map equal to build.electronFuses in package.json.
const EXPECTED = {
  [FuseV1Options.RunAsNode]: false,
  [FuseV1Options.EnableCookieEncryption]: true,
  [FuseV1Options.EnableNodeOptionsEnvironmentVariable]: false,
  [FuseV1Options.EnableNodeCliInspectArguments]: false,
  [FuseV1Options.EnableEmbeddedAsarIntegrityValidation]: true,
  [FuseV1Options.OnlyLoadAppFromAsar]: true,
};

const NAMES = {
  [FuseV1Options.RunAsNode]: "RunAsNode",
  [FuseV1Options.EnableCookieEncryption]: "EnableCookieEncryption",
  [FuseV1Options.EnableNodeOptionsEnvironmentVariable]: "EnableNodeOptionsEnvironmentVariable",
  [FuseV1Options.EnableNodeCliInspectArguments]: "EnableNodeCliInspectArguments",
  [FuseV1Options.EnableEmbeddedAsarIntegrityValidation]: "EnableEmbeddedAsarIntegrityValidation",
  [FuseV1Options.OnlyLoadAppFromAsar]: "OnlyLoadAppFromAsar",
};

function checkWire(wire) {
  const problems = [];
  for (const [option, expected] of Object.entries(EXPECTED)) {
    const actual = wire[option] === ENABLED;
    if (actual !== expected) {
      problems.push(`${NAMES[option]}: expected ${expected ? "on" : "off"}, read ${actual ? "on" : "off"}`);
    }
  }
  return problems;
}

async function main(argv) {
  const binary = argv[0] || process.env.EZCHAIN_DESKTOP_BINARY;
  if (!binary) {
    console.error("check-fuses: pass the packaged executable path or set EZCHAIN_DESKTOP_BINARY");
    return 2;
  }
  const problems = checkWire(await getCurrentFuseWire(binary));
  if (problems.length > 0) {
    for (const problem of problems) console.error(`check-fuses: ${problem}`);
    return 1;
  }
  console.log(`check-fuses: ${Object.keys(EXPECTED).length} fuses read back as configured`);
  return 0;
}

module.exports = { EXPECTED, checkWire };

if (require.main === module) {
  main(process.argv.slice(2)).then((code) => process.exit(code));
}
