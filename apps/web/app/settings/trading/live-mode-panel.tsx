// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useEffect, useState } from "react";
import { ConfirmButton } from "@/components/confirm/confirm-button";
import { Badge } from "@/components/ui";
import {
	type LiveReadiness,
	type SwitchDecision,
	LiveApiError,
	requestLiveSwitch,
} from "./live-api";

const WALLET_NOTICE_KEY = "ezchain-live-wallet-notice";

/**
 * The live readiness list and the two directions of the switch. Every check comes from
 * the server; this component never decides that one passed. Going live needs the risk
 * acknowledgement and the 650 ms hold, and the server still refuses while any check
 * fails, naming the first one. Returning to paper is one press.
 */
export function LiveModePanel({ initial }: { initial: LiveReadiness }) {
	const [readiness, setReadiness] = useState(initial);
	const [acknowledged, setAcknowledged] = useState(false);
	// Shown once per browser, before the first switch. Until it is read, going live is off.
	const [walletNotice, setWalletNotice] = useState<"unread" | "read" | "loading">("loading");
	useEffect(() => {
		try {
			setWalletNotice(localStorage.getItem(WALLET_NOTICE_KEY) === "read" ? "read" : "unread");
		} catch {
			setWalletNotice("unread");
		}
	}, []);

	function readWalletNotice() {
		setWalletNotice("read");
		try {
			localStorage.setItem(WALLET_NOTICE_KEY, "read");
		} catch {
			// Without storage the notice returns on the next visit, which is the careful side.
		}
	}

	const [decision, setDecision] = useState<SwitchDecision | null>(null);
	const [error, setError] = useState<{ code: string; message: string } | null>(null);

	async function request(target: "paper" | "live") {
		setError(null);
		try {
			const result = await requestLiveSwitch(target, acknowledged);
			setDecision(result);
			setReadiness({
				mode: result.mode,
				ready: result.ready,
				failed_check: result.failed_check,
				checks: result.checks,
				limits: result.limits,
			});
			if (target === "paper") setAcknowledged(false);
		} catch (failure) {
			setDecision(null);
			setError(
				failure instanceof LiveApiError
					? { code: failure.code, message: failure.message }
					: { code: "API_UNREACHABLE", message: "the switch request could not be sent" },
			);
		}
	}

	const limitRows = Object.entries(readiness.limits);

	return (
		<div className="stack-sm">
			<div className="list">
				{readiness.checks.map((check) => (
					<div className="list-row" key={check.id}>
						<Badge tone={check.ok ? "ok" : "warn"}>
							{check.ok ? "ok" : (check.reason_code ?? "failed")}
						</Badge>
						<span className="grow">
							<span className="title">{check.label}</span>
							<span className="sub">{check.detail}</span>
						</span>
					</div>
				))}
			</div>

			<div className="stack-sm">
				<span className="title">Effective limits</span>
				{limitRows.map(([name, value]) => (
					<div className="row small" key={name}>
						<span className="mono">{name}</span>
						<span className="grow mono muted">
							{Array.isArray(value)
								? value.length === 0
									? "none"
									: value.join(", ")
								: (value ?? "unset")}
						</span>
					</div>
				))}
				<span className="sub muted">
					Limits are deployment settings, not browser values. Set them in the environment
					documented on the trade policy page; this page only prints what the server enforces.
				</span>
			</div>

			{walletNotice === "unread" && (
				<div className="note warn" data-testid="wallet-notice">
					<strong>Use a separate trading wallet, never your main one.</strong>
					<p className="small mt-8">
						Make a new wallet for this app and put in only what you can afford to lose. Anyone who
						gets into this machine while it is unlocked can spend what it holds.
					</p>
					<button type="button" className="btn sm mt-8" onClick={readWalletNotice}>
						I use a separate wallet
					</button>
				</div>
			)}

			<label className="row small">
				<input
					type="checkbox"
					checked={acknowledged}
					onChange={(event) => setAcknowledged(event.target.checked)}
				/>
				I have read the risk notice: live orders spend real funds and can lose them.
			</label>

			<div className="row">
				<ConfirmButton
					label="Hold to request live"
					variant="default"
					size="lg"
					block={false}
					disabled={!acknowledged || walletNotice !== "read" || readiness.mode === "live"}
					onConfirm={() => request("live")}
					testId="hold-live"
				/>
				<button type="button" className="btn" onClick={() => void request("paper")}>
					Return to paper
				</button>
			</div>

			{decision ? (
				<p className={`note ${decision.granted ? "" : "warn"}`}>
					<Badge tone={decision.granted ? "ok" : "warn"}>
						{decision.granted ? "granted" : (decision.reason_code ?? "refused")}
					</Badge>{" "}
					{decision.message}
					{decision.failed_check ? (
						<span className="mono"> (failed check: {decision.failed_check})</span>
					) : null}
				</p>
			) : null}
			{error ? (
				<p className="note warn">
					<Badge tone="err">{error.code}</Badge> {error.message}
				</p>
			) : null}
		</div>
	);
}
