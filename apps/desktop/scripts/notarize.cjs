// SPDX-License-Identifier: AGPL-3.0-or-later
// electron-builder afterSign hook: submit the signed macOS app to Apple's
// notary service with the operator's notarytool keychain profile, then staple
// the ticket so Gatekeeper can check it offline.
//
// The certificate and the notary profile are owner-held credentials. They are
// read from the environment and never written to the repository:
//
//   CSC_NAME="Developer ID Application: <Team> (<TEAMID>)"  (electron-builder)
//   APPLE_KEYCHAIN_PROFILE=<profile stored by `notarytool store-credentials`>
//
// Without APPLE_KEYCHAIN_PROFILE the hook does nothing, so an unsigned local
// build still packages.
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

function run(command, args) {
  execFileSync(command, args, { stdio: "inherit" });
}

async function notarize(context) {
  if (context.electronPlatformName !== "darwin") return;
  const profile = process.env.APPLE_KEYCHAIN_PROFILE;
  if (!profile) {
    console.log("notarize: APPLE_KEYCHAIN_PROFILE is not set; skipping notarisation");
    return;
  }
  const appName = context.packager.appInfo.productFilename;
  const appPath = path.join(context.appOutDir, `${appName}.app`);
  const archive = path.join(os.tmpdir(), `${appName}-${process.pid}.zip`);
  run("ditto", ["-c", "-k", "--keepParent", appPath, archive]);
  try {
    run("xcrun", ["notarytool", "submit", archive, "--keychain-profile", profile, "--wait"]);
    run("xcrun", ["stapler", "staple", appPath]);
    run("xcrun", ["stapler", "validate", appPath]);
  } finally {
    fs.rmSync(archive, { force: true });
  }
}

module.exports = notarize;
