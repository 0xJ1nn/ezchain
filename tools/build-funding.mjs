// SPDX-License-Identifier: AGPL-3.0-or-later
// Generate .github/FUNDING.yml and apps/web/lib/funding.generated.ts from
// config/funding.json. The JSON is the single source: the Donate popover, the
// repository funding file and the documents all read the same entries. An empty
// entry stays empty here too; no address is ever filled in by this script.
// Usage: node tools/build-funding.mjs [--check]
import { readFileSync, writeFileSync, mkdirSync, existsSync } from "node:fs";
import { dirname, join } from "node:path";

const root = new URL("..", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1");
const check = process.argv.includes("--check");
const config = JSON.parse(readFileSync(join(root, "config/funding.json"), "utf8"));

const github = typeof config.github === "string" ? config.github.trim() : "";
const wallets = config.wallets ?? {};
for (const [key, entry] of Object.entries(wallets)) {
	if (typeof entry?.address !== "string" || typeof entry?.qr !== "string") {
		console.error(`funding.json: wallets.${key} needs string address and qr fields`);
		process.exit(1);
	}
	if (entry.qr && !entry.address) {
		console.error(`funding.json: wallets.${key} has a QR but no address`);
		process.exit(1);
	}
}

// GitHub reads this file for the repository's sponsor button. Crypto addresses
// are not a GitHub funding link, so they stay in the config and the popover;
// only the GitHub Sponsors account can appear here.
const fundingYml = `# Generated from config/funding.json by tools/build-funding.mjs. Do not edit.
${github ? `github: ${github}\n` : "# No official funding account is set yet; every entry in the config is empty.\n"}`;

const generatedTs = `// SPDX-License-Identifier: AGPL-3.0-or-later
// Generated from config/funding.json by tools/build-funding.mjs. Do not edit.
import type { FundingConfig } from "./funding";

export const funding: FundingConfig = ${JSON.stringify(
	{ github, wallets: Object.fromEntries(Object.entries(wallets).map(([key, entry]) => [key, { address: entry.address, qr: entry.qr }])) },
	null,
	"\t",
)};
`;

const targets = [
	[".github/FUNDING.yml", fundingYml],
	["apps/web/lib/funding.generated.ts", generatedTs],
];

// The Donate popover, the repository funding file and the documents must all
// point at the same config, so a document that stops naming it fails here.
const documents = ["README.md", "docs/FUNDING.md", "docs/RELEASES.md"];
let failed = false;
for (const rel of documents) {
	if (!readFileSync(join(root, rel), "utf8").includes("config/funding.json")) {
		console.error(`funding: ${rel} does not name config/funding.json`);
		failed = true;
	}
}

for (const [rel, content] of targets) {
	const file = join(root, rel);
	if (check) {
		if (!existsSync(file) || readFileSync(file, "utf8") !== content) {
			console.error(`stale funding file: ${rel}`);
			failed = true;
		}
	} else {
		mkdirSync(dirname(file), { recursive: true });
		writeFileSync(file, content);
		console.log(`wrote ${rel}`);
	}
}

if (check) {
	if (failed) {
		console.error("Run: node tools/build-funding.mjs");
		process.exit(1);
	}
	console.log("funding: ok");
}
