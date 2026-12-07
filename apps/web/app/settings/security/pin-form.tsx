// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

// The person's PIN control. The state is the API's answer ("On" / "Off"), the
// dialog is the board's held key, and the PIN itself lives only in the dialog
// while it is open.

import { useCallback, useEffect, useState } from "react";
import { AgentPinDialog, type PinDialogReason } from "@/components/agent-pin-dialog";
import { Badge } from "@/components/ui";
import { agentReason, clearPin, getPinStatus, setPin } from "@/lib/agent-api";

type Asking = "set" | "clear" | null;

export function PinSettingsForm() {
	const [pinSet, setPinSet] = useState<boolean | null>(null);
	const [readError, setReadError] = useState<PinDialogReason | null>(null);
	const [asking, setAsking] = useState<Asking>(null);
	const [notice, setNotice] = useState<string | null>(null);

	const load = useCallback(async () => {
		setReadError(null);
		try {
			const status = await getPinStatus();
			setPinSet(status.set);
		} catch (error) {
			setPinSet(null);
			setReadError(agentReason(error));
		}
	}, []);

	useEffect(() => {
		void load();
	}, [load]);

	return (
		<div>
			<div className="list-row">
				<span data-testid="pin-state">
					<Badge
						tone={pinSet === null ? "warn" : pinSet ? "ok" : "ghost"}
						title={pinSet === null ? "The API did not answer" : undefined}
					>
						{pinSet === null ? (readError ? "Unavailable" : "Reading…") : pinSet ? "On" : "Off"}
					</Badge>
				</span>
				<span className="grow">
					<span className="title">PIN</span>
					<span className="sub">
						Asked on approvals, Bypass and real-mode actions. Off by default.
					</span>
				</span>
				{pinSet !== null &&
					(pinSet ? (
						<div className="row">
							<button type="button" className="btn sm" onClick={() => setAsking("set")}>
								Change
							</button>
							<button
								type="button"
								className="btn sm danger"
								onClick={() => setAsking("clear")}
							>
								Clear
							</button>
						</div>
					) : (
						<button type="button" className="btn sm" onClick={() => setAsking("set")}>
							Set a PIN
						</button>
					))}
			</div>

			{readError && (
				<div className="note err mt-12" role="alert">
					{readError.code}: {readError.message}{" "}
					<button type="button" className="btn sm" onClick={() => void load()}>
						Retry
					</button>
				</div>
			)}
			{notice && (
				<div className="note mt-12" role="status">
					{notice}
				</div>
			)}

			{asking && (
				<AgentPinDialog
					title={asking === "set" ? "Set a PIN" : "Clear PIN"}
					warn={asking === "clear"}
					intro={
						asking === "set" ? (
							<p>
								Four to six digits. Asked on approvals, Bypass and real-mode actions. It is
								stored hashed and never shown again.
							</p>
						) : (
							<p>
								Enter the PIN you set. It is removed from this account, and holds alone gate
								your actions again.
							</p>
						)
					}
					pinLabel={asking === "set" ? "New PIN" : "Current PIN"}
					action={asking === "set" ? "Hold to save PIN" : "Hold to clear PIN"}
					variant={asking === "set" ? "primary" : "sell"}
					onConfirm={async (pin) => {
						try {
							const result = asking === "set" ? await setPin(pin) : await clearPin(pin);
							setPinSet(result.set);
							setNotice(
								result.set
									? "PIN set. It is asked on approvals, Bypass and real-mode actions."
									: "PIN cleared. Holds alone gate your actions again.",
							);
							setAsking(null);
							return null;
						} catch (error) {
							return agentReason(error);
						}
					}}
					onClose={() => setAsking(null)}
				/>
			)}
		</div>
	);
}
