// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useEffect, type ReactNode } from "react";
import { ConfirmButton } from "@/components/confirm/confirm-button";
import { useConfirmMode, useHoldMs } from "@/components/confirm/use-confirm";
import type { ButtonVariant } from "@/components/ui-hold";
import { CONFIRM_MODE_LABEL } from "@/lib/confirm-mode";
import { CONSENT_KEYS, hasCurrentConsent, recordConsent } from "@/lib/consent";
import {
	BYPASS_CONSENT,
	DISCLAIMER_VERSION,
	FIRST_RUN_INTRO,
	FIRST_RUN_POINTS,
	RISK_INTRO,
	RISK_NOTICE_POINTS,
	STRATEGY_CONSENT,
} from "@/lib/disclaimer";
import { Icon } from "./icon";
import { PnlShareDialog } from "./pnl-card";

function close(id: string) {
	document.getElementById(`dialog-${id}`)?.setAttribute("hidden", "");
}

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

function Points({ points }: { points: readonly string[] }) {
	return (
		<ul>
			{points.map((point) => (
				<li key={point}>{point}</li>
			))}
		</ul>
	);
}

interface Dialog {
	id: string;
	title: string;
	warn: boolean;
	body: ReactNode;
	hold?: { label: string; variant?: ButtonVariant; confirm: () => void };
}

const dialogs: Dialog[] = [
	{
		id: "risk",
		title: "Risk notice",
		warn: false,
		body: (
			<>
				<p>{RISK_INTRO}</p>
				<Points points={RISK_NOTICE_POINTS} />
			</>
		),
	},
	{
		id: "firstrun",
		title: "Before you start",
		warn: false,
		body: (
			<>
				<p>{FIRST_RUN_INTRO}</p>
				<Points points={FIRST_RUN_POINTS} />
			</>
		),
		hold: {
			label: "Hold to continue",
			variant: "primary",
			confirm: () => {
				if (recordConsent(CONSENT_KEYS.firstRun, DISCLAIMER_VERSION)) close("firstrun");
			},
		},
	},
	{
		id: "strategy",
		title: "Strategy consent",
		warn: false,
		body: (
			<>
				<p>{STRATEGY_CONSENT}</p>
			</>
		),
		hold: {
			label: "Hold to accept",
			variant: "primary",
			// The consent is recorded before the dialog closes; if storage refuses
			// it, the dialog stays open rather than dropping the record.
			confirm: () => {
				if (recordConsent(CONSENT_KEYS.strategy, DISCLAIMER_VERSION)) close("strategy");
			},
		},
	},
	{
		id: "bypass",
		title: "Bypass confirmation",
		warn: true,
		body: (
			<>
				<p>{BYPASS_CONSENT}</p>
				<BypassBody />
			</>
		),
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
		let opened = false;
		for (const id of ["risk", "firstrun", "strategy", "pin"]) {
			if (!params.has(id)) continue;
			document.getElementById(`dialog-${id}`)?.removeAttribute("hidden");
			opened = true;
		}
		if (params.has("donate")) {
			document.getElementById("donate-popover")?.classList.add("on");
			opened = true;
		}
		// The first-run notice is the one notice shown without being asked for, and only
		// until this browser records the current version. A requested dialog wins so two
		// scrims never stack.
		if (!opened && !hasCurrentConsent(CONSENT_KEYS.firstRun, DISCLAIMER_VERSION)) {
			document.getElementById("dialog-firstrun")?.removeAttribute("hidden");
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
							{dialog.id !== "firstrun" ? (
								<button type="button" className="btn" data-action="close-dialog">
									Close
								</button>
							) : null}
							{dialog.id === "bypass" ? (
								<ConfirmButton
									label="Hold to confirm"
									variant="danger"
									size="sm"
									block={false}
									testId="bypass-confirm"
									onConfirm={() => undefined}
								/>
							) : dialog.hold ? (
								<ConfirmButton
									label={dialog.hold.label}
									variant={dialog.hold.variant}
									size="sm"
									block={false}
									testId={`${dialog.id}-confirm`}
									onConfirm={dialog.hold.confirm}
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
