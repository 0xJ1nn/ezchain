// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

// The person's PIN control, as the board's Security row: the label and its one
// line of help on the left, the On/Off badge and the Change / Set a PIN button
// on the right. The state is the API's answer, the dialog is the board's held
// key, and the PIN itself lives only in the dialog while it is open.

import { useCallback, useEffect, useState } from "react";
import { AgentPinDialog, type PinDialogReason } from "@/components/agent-pin-dialog";
import { Badge } from "@/components/ui";
import { agentReason, getPinStatus, setPin } from "@/lib/agent-api";
import styles from "./pin-form.module.css";

export function PinSettingsForm() {
	const [pinSet, setPinSet] = useState<boolean | null>(null);
	const [readError, setReadError] = useState<PinDialogReason | null>(null);
	const [asking, setAsking] = useState(false);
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
			<div className={styles.row}>
				<div>
					<b>PIN</b>
					<span>Asked on approvals, Bypass and real-mode actions. Off by default.</span>
				</div>
				<div className={styles.ctl}>
					<span data-testid="pin-state">
						<Badge
							tone={pinSet === null ? "warn" : pinSet ? "ok" : "ghost"}
							title={pinSet === null ? "The API did not answer" : undefined}
						>
							{pinSet === null
								? readError
									? "Unavailable"
									: "Reading…"
								: pinSet
									? "On"
									: "Off"}
						</Badge>
					</span>
					{pinSet !== null && (
						<button type="button" className="btn sm" onClick={() => setAsking(true)}>
							{pinSet ? "Change" : "Set a PIN"}
						</button>
					)}
				</div>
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
					title="Set a PIN"
					intro={
						<p>Four to six digits. Asked on approvals, Bypass and real-mode actions.</p>
					}
					pinLabel="New PIN"
					action="Hold to save PIN"
					variant="primary"
					onConfirm={async (pin) => {
						try {
							const result = await setPin(pin);
							setPinSet(result.set);
							setNotice(
								"PIN set. It is asked on approvals, Bypass and real-mode actions.",
							);
							setAsking(false);
							return null;
						} catch (error) {
							return agentReason(error);
						}
					}}
					onClose={() => setAsking(false)}
				/>
			)}
		</div>
	);
}
