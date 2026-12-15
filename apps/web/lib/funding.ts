// SPDX-License-Identifier: AGPL-3.0-or-later
/** The funding entries the Donate popover shows.

 * One config feeds every surface: `config/funding.json` is the source, and
 * `tools/build-funding.mjs` generates both `funding.generated.ts` for this app and
 * `.github/FUNDING.yml` for the repository. Nothing here invents an address: an
 * empty entry renders as "Not set yet" with copy and QR disabled.
 *
 * This module is deliberately self-contained, so it runs unchanged in the
 * browser bundle and in a plain Node test.
 */

export type FundingWallet = Readonly<{ address: string; qr: string }>;

export type FundingConfig = Readonly<{
	github?: string;
	wallets?: Readonly<Record<string, FundingWallet>>;
}>;

export type DonateRow = Readonly<{
	key: string;
	address: string;
	short: string;
	label: string;
	qr: string;
	copyDisabled: boolean;
	qrDisabled: boolean;
}>;

export type SponsorsEntry = Readonly<{
	account: string;
	url: string;
	label: string;
	openDisabled: boolean;
}>;

const EMPTY: FundingWallet = { address: "", qr: "" };

/** A short form for the popover: the ends of the address, never the middle. */
export function shortAddress(address: string): string {
	const value = address.trim();
	if (value.length <= 12) return value;
	return `${value.slice(0, 4)}…${value.slice(-4)}`;
}

export function donateRows(
	config: FundingConfig,
	keys: readonly string[] = ["solana", "evm", "bitcoin"],
): DonateRow[] {
	return keys.map((key) => {
		const entry = config.wallets?.[key] ?? EMPTY;
		const address = entry.address.trim();
		const qr = address ? entry.qr.trim() : "";
		return {
			key,
			address,
			short: address ? shortAddress(address) : "",
			label: address ? shortAddress(address) : "Not set yet",
			qr,
			copyDisabled: !address,
			qrDisabled: !qr,
		};
	});
}

export function sponsorsEntry(config: FundingConfig): SponsorsEntry {
	const account = (config.github ?? "").trim();
	return {
		account,
		url: account ? `https://github.com/sponsors/${account}` : "",
		label: account ? `@${account}` : "Not set up yet",
		openDisabled: !account,
	};
}
