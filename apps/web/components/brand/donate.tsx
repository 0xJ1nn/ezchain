// SPDX-License-Identifier: AGPL-3.0-or-later
/* Exported board marks are served as plain files; next/image is not needed. */
/* eslint-disable @next/next/no-img-element */
import { Icon } from "./icon";

// No official address exists yet. Every row says so, and copy and QR stay
// disabled: no address is invented and no button pretends to work.
const rows = [
	{ label: "Solana", icon: "/brand/chains/solana.svg" },
	{
		label: "EVM · Ethereum, Base, BNB Chain, Arbitrum",
		icon: "/brand/chains/ethereum.svg",
		more: ["/brand/chains/base.svg", "/brand/chains/bnb.svg", "/brand/chains/arbitrum.svg"],
	},
	{ label: "Bitcoin", icon: "/brand/chains/bitcoin.svg" },
];

export function Donate() {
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
					<span>No official address exists yet. Nothing here can be copied or scanned.</span>
				</div>
				{rows.map((row) => (
					<div className="drow" key={row.label}>
						<span className="ics">
							<img src={row.icon} alt="" width={20} height={20} />
							{row.more?.map((icon) => (
								<img key={icon} src={icon} alt="" width={20} height={20} />
							))}
						</span>
						<span>
							<b>{row.label}</b>
							<small>Not set yet</small>
						</span>
						<span className="acts">
							<button type="button" className="btn sm" disabled aria-label={`Copy ${row.label} address`}>
								Copy
							</button>
							<button type="button" className="btn sm" disabled aria-label={`${row.label} QR code`}>
								QR
							</button>
						</span>
					</div>
				))}
				<div className="drow">
					<span className="ics">
						<Icon name="heart" size={20} />
					</span>
					<span>
						<b>GitHub Sponsors</b>
						<small>Not set yet</small>
					</span>
					<span className="acts">
						<button type="button" className="btn sm" disabled aria-label="Copy GitHub Sponsors address">
							Copy
						</button>
					</span>
				</div>
				<div className="df">
					<Icon name="information-circle" size={16} />
					<span>Addresses will come from one signed funding config, shared with the repository funding file and its documentation.</span>
				</div>
			</div>
		</>
	);
}
