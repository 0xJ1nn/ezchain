// SPDX-License-Identifier: AGPL-3.0-or-later
// electron-builder afterPack hook: sign the frozen API sidecar inside the macOS
// bundle before electron-builder signs the outer app.
//
// electron-builder signs the app's own executables but not extraResources. The
// notary service rejects a bundle that contains unsigned Mach-O code, so every
// native file under Resources/backend is signed here, inside-out: libraries
// first, the main executable last. Nothing runs without CSC_NAME, so unsigned
// local builds are unaffected.
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");

const MACHO_MAGIC = new Set([0xfeedface, 0xfeedfacf, 0xcafebabe, 0xbebafeca, 0xcffaedfe, 0xcefaedfe]);

function isMachO(file) {
  const fd = fs.openSync(file, "r");
  try {
    const magic = Buffer.alloc(4);
    if (fs.readSync(fd, magic, 0, 4, 0) !== 4) return false;
    return MACHO_MAGIC.has(magic.readUInt32BE(0));
  } finally {
    fs.closeSync(fd);
  }
}

function machOFiles(root) {
  const found = [];
  const walk = (dir) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) walk(full);
      else if (entry.isFile() && isMachO(full)) found.push(full);
    }
  };
  walk(root);
  return found;
}

async function signSidecar(context) {
  if (context.electronPlatformName !== "darwin") return;
  const identity = process.env.CSC_NAME;
  if (!identity) {
    console.log("sign-sidecar: CSC_NAME is not set; skipping sidecar signing");
    return;
  }
  const appName = context.packager.appInfo.productFilename;
  const resources = path.join(context.appOutDir, `${appName}.app`, "Contents", "Resources", "backend");
  if (!fs.existsSync(resources)) return;
  const entitlements = path.join(__dirname, "..", "resources", "entitlements.mac.plist");
  const files = machOFiles(resources);
  const main = files.find((file) => path.basename(file) === "ezchain-api");
  for (const file of files.filter((file) => file !== main)) {
    execFileSync("codesign", ["--force", "--options", "runtime", "--timestamp", "--sign", identity, file], {
      stdio: "inherit",
    });
  }
  if (main) {
    execFileSync(
      "codesign",
      ["--force", "--options", "runtime", "--timestamp", "--entitlements", entitlements, "--sign", identity, main],
      { stdio: "inherit" },
    );
  }
}

module.exports = signSidecar;
module.exports.isMachO = isMachO;
module.exports.machOFiles = machOFiles;
