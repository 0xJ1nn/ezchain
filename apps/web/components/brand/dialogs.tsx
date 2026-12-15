// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useEffect } from "react";
import { ConfirmButton } from "@/components/confirm/confirm-button";
import { useConfirmMode, useHoldMs } from "@/components/confirm/use-confirm";
import { CONFIRM_MODE_LABEL } from "@/lib/confirm-mode";
import { Icon } from "./icon";
import { PnlShareDialog } from "./pnl-card";

// The bypass copy follows the one confirm setting, like the key beside it.
function BypassBody() {
	const mode = useConfirmMode();
	const holdMs = useHoldMs();
	return (
		<>
			<p>Bypass removes the smart approval checks for an agent action. The kill switch still stops every path.</p>
			<p>
				Confirming follows your Confirm with setting: {CONFIRM_MODE_LABEL[mode]}
				{mode === "hold" ? ` (${holdMs} ms)` : ""}. No key or signing capability is present in the browser.
			</p>
		</>
	);
}

const dialogs = [
	{
		id: "risk",
		title: "Risk notice",
		warn: true,
		body: (
			<>
				<p>ezCHAIN runs in paper mode. Orders, fills and balances shown here are simulated and do not reach a venue.</p>
				<p>Trading crypto carries risk. Research an asset before you trade; past performance does not predict a future result. Strategies are external plugins and run at your own risk.</p>
			</>
		),
	},
	{
		id: "firstrun",
		title: "Welcome to ezCHAIN",
		warn: false,
		body: (
			<>
				<p>This workstation starts with paper execution, live market browsing and no keys in the browser.</p>
				<p>Set your display fields and shortcuts in Settings. The risk notice stays available from the menu footer.</p>
			</>
		),
	},
	{
		id: "strategy",
		title: "Strategy consent",
		warn: true,
		body: (
			<>
				<p>Strategies are external plugins. ezCHAIN does not audit their code or guarantee a result.</p>
				<p>Enable one only when you understand what it does and have read its manifest and permissions.</p>
			</>
		),
	},
	{
		id: "bypass",
		title: "Bypass confirmation",
		warn: true,
		body: <BypassBody />,
	},
	{
		id: "pin",
		title: "Optional PIN",
		warn: false,
		body: (
			<>
				<p>A PIN can gate held approvals. No PIN is stored in the browser in this build, so there is nothing to save here.</p>
				<p>Set one in the operator surface before relying on it for approvals.</p>
			</>
		),
	},
	{
		id: "pnl",
		title: "Share a P&L card",
		warn: false,
		body: (
			<>
				<p>A card is made from a real row: open a position tile or a closed trade and use its share button.</p>
				<p>The image prints the mode and the server&apos;s P&L. It carries no address, balance or wallet label.</p>
			</>
		),
	},
];

export function DialogLayer() {
	useEffect(() => {
		const params = new URLSearchParams(window.location.search);
		for (const id of ["risk", "firstrun", "strategy", "pin"]) {
			if (!params.has(id)) continue;
			document.getElementById(`dialog-${id}`)?.removeAttribute("hidden");
		}
		if (params.has("donate")) {
			document.getElementById("donate-popover")?.classList.add("on");
		}
	}, []);

	return (
		<>
			<PnlShareDialog />
			{dialogs.map((dialog) => (
				<div className="scrim" id={`dialog-${dialog.id}`} hidden key={dialog.id}>
					<section
						className={`dlg${dialog.warn ? " warn" : ""}`}
						role="dialog"
						aria-modal="true"
						aria-labelledby={`dialog-title-${dialog.id}`}
					>
						<header className="dh">
							<h2 id={`dialog-title-${dialog.id}`}>{dialog.title}</h2>
						</header>
						<div className="db">{dialog.body}</div>
						<footer className="df">
							<button type="button" className="btn" data-action="close-dialog">
								Close
							</button>
							{dialog.id === "bypass" ? (
								<ConfirmButton
									label="Hold to confirm"
									variant="danger"
									size="sm"
									block={false}
									testId="bypass-confirm"
									onConfirm={() => undefined}
								/>
							) : (
								<button type="button" className="btn primary" disabled title="This dialog is informational in this build">
									<Icon name="checkmark" size={16} />
									Understood
								</button>
							)}
						</footer>
					</section>
				</div>
			))}
		</>
	);
}
