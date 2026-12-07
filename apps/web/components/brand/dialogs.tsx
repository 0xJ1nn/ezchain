// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useEffect, type ReactNode } from "react";
import { HoldButton, type ButtonVariant } from "@/components/ui-hold";
import { CONSENT_KEYS, hasCurrentConsent, recordConsent } from "@/lib/consent";
import {
	BYPASS_CONSENT,
	DISCLAIMER_VERSION,
	FIRST_RUN_INTRO,
	REVIEW_MARKER,
	RISK_INTRO,
	RISK_NOTICE_POINTS,
	STRATEGY_CONSENT,
} from "@/lib/disclaimer";

function close(id: string) {
	document.getElementById(`dialog-${id}`)?.setAttribute("hidden", "");
}

function Points() {
	return (
		<ul>
			{RISK_NOTICE_POINTS.map((point) => (
				<li key={point}>{point}</li>
			))}
		</ul>
	);
}

function Marker() {
	return <p className="small muted">{REVIEW_MARKER}</p>;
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
				<Points />
				<Marker />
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
				<Points />
				<Marker />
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
				<Marker />
			</>
		),
		hold: {
			label: "Hold to accept",
			variant: "primary",
			confirm: () => close("strategy"),
		},
	},
	{
		id: "bypass",
		title: "Bypass confirmation",
		warn: true,
		body: (
			<>
				<p>{BYPASS_CONSENT}</p>
				<Marker />
			</>
		),
		hold: {
			label: "Hold to confirm",
			variant: "danger",
			confirm: () => close("bypass"),
		},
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
				<p>Share cards are not enabled. This preview never publishes a number, an address or a screenshot.</p>
			</>
		),
	},
];

export function DialogLayer() {
	useEffect(() => {
		const params = new URLSearchParams(window.location.search);
		let opened = false;
		for (const id of ["risk", "firstrun", "strategy", "bypass", "pin"]) {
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
							{dialog.hold ? (
								<HoldButton
									variant={dialog.hold.variant}
									size="sm"
									onConfirm={dialog.hold.confirm}
								>
									{dialog.hold.label}
								</HoldButton>
							) : (
								<button type="button" className="btn" data-action="close-dialog">
									Close
								</button>
							)}
						</footer>
					</section>
				</div>
			))}
		</>
	);
}
