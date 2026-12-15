// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";
/* Exported board marks are served as plain files; next/image is not needed. */
/* eslint-disable @next/next/no-img-element */
import { Icon } from "./icon";
import { donateRows, sponsorsEntry } from "@/lib/funding";
import { funding } from "@/lib/funding.generated";

// The board's Donate rows (design/brand/app.html): one row per chain family,
// with the marks the funding config covers. The address and QR come from
// config/funding.json; nothing here invents one.
const rows = [
	{ key: "solana", label: "Solana", hint: "SOL and SPL tokens", icon: "/brand/chains/solana.svg", more: [] as string[] },
	{
		key: "evm",
		label: "EVM",
		hint: "Ethereum, Base, BNB Chain, Arbitrum",
		icon: "/brand/chains/ethereum.svg",
		more: ["/brand/chains/base.svg", "/brand/chains/bnb.svg", "/brand/chains/arbitrum.svg"],
	},
	{ key: "bitcoin", label: "Bitcoin", hint: "BTC", icon: "/brand/chains/bitcoin.svg", more: [] as string[] },
];

export function Donate() {
	const entries = new Map(donateRows(funding).map((entry) => [entry.key, entry]));
	const sponsors = sponsorsEntry(funding);
	return (
		<>
			<button
				type="button"
				className="donate"
				data-action="popover"
				data-popover="donate-popover"
				aria-label="Donate"
				aria-expanded="false"
				aria-controls="donate-popover"
			>
				<Icon name="heart" size={16} />
				<span>Donate</span>
			</button>
			<div className="menu dpop" id="donate-popover" aria-label="Donate" hidden={false}>
				<div className="dh">
					<b>Support ezCHAIN</b>
					<span>Donations go only to the addresses in the official repository&apos;s funding file. Check that an address matches it before you send.</span>
				</div>
				{rows.map((row) => {
					const entry = entries.get(row.key);
					const label = entry?.label ?? "Not set yet";
					const copyDisabled = entry?.copyDisabled ?? true;
					const qr = entry?.qr ?? "";
					const qrDisabled = entry?.qrDisabled ?? true;
					return (
						<div className="drow" key={row.key}>
							<span className="ics">
								<img src={row.icon} alt="" width={20} height={20} />
								{row.more.map((icon) => (
									<img key={icon} src={icon} alt="" width={20} height={20} />
								))}
							</span>
							<span>
								<b>{row.label}</b>
								<small title={row.hint}>{label}</small>
							</span>
							<span className="acts">
								<button
									type="button"
									className="btn sm icon"
									disabled={copyDisabled}
									aria-label="Copy address"
									onClick={() => {
										if (entry?.address) void navigator.clipboard?.writeText(entry.address);
									}}
								>
									<Icon name="copy" size={16} />
								</button>
								{qrDisabled ? (
									<button type="button" className="btn sm" disabled aria-label={`${row.label} QR code`}>
										QR
									</button>
								) : (
									<a className="btn sm" href={qr} target="_blank" rel="noreferrer" aria-label={`${row.label} QR code`}>
										QR
									</a>
								)}
							</span>
						</div>
					);
				})}
				<div className="drow">
					<span className="ics" style={{ color: "var(--red)" }}>
						<Icon name="heart" size={20} />
					</span>
					<span>
						<b>GitHub Sponsors</b>
						<small>{sponsors.label}</small>
					</span>
					<span className="acts">
						{sponsors.openDisabled ? (
							<button type="button" className="btn sm" disabled aria-label="Open GitHub Sponsors">
								Open
							</button>
						) : (
							<a className="btn sm" href={sponsors.url} target="_blank" rel="noreferrer" aria-label="Open GitHub Sponsors">
								Open
							</a>
						)}
					</span>
				</div>
				<div className="df">
					<Icon name="shield-checkmark" size={16} />
					<span>Forks may change these addresses. Only builds from the official repository, signed with its release key, show <b style={{ color: "var(--text-2)" }}>Official build</b> in Settings.</span>
				</div>
			</div>
		</>
	);
}
