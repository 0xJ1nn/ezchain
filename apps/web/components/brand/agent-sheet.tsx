// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useEffect, useState } from "react";
import { KillSwitchControl, useKillSwitchState } from "@/app/risk/kill-switch";
import { AgentApprovalCard } from "@/components/agent/agent-approval";
import { Icon } from "@/components/brand/icon";
import { Orb } from "@/components/brand/orb";
import type { AgentApproval } from "@/lib/agent-types";
import type { KillSwitchState } from "@/lib/paper-api";

/** The shell controller asks the sheet to open; the sheet owns its own state. */
export const AGENT_SHEET_EVENT = "ezchain:agent-sheet";

/**
 * The phone's agent surface: the approval queue and the kill switch in a bottom
 * sheet reached from the top bar's agent control.
 *
 * It is a direct child of `.app` with the board's `.panel` class, so it belongs
 * to the shell chrome exactly like the docked panel: a page without write
 * authority still exposes no product write control of its own. Approve and
 * reject are at least 44 px in both axes and no more than two taps from any
 * bottom-nav page: the agent control opens the sheet, the card's hold decides.
 */
export function AgentSheet({
	approvals: initial,
	killSwitch,
	killSwitchError,
	unavailable,
	mode,
}: {
	approvals: AgentApproval[];
	killSwitch: KillSwitchState | null;
	killSwitchError: string | null;
	unavailable: string | null;
	mode: string;
}) {
	const [open, setOpen] = useState(false);
	const [rows, setRows] = useState(initial);
	const kill = useKillSwitchState(killSwitch);
	const armed = kill?.active === true;
	const pending = rows.filter((row) => row.status === "pending");

	useEffect(() => {
		function onToggle(event: Event) {
			const detail = (event as CustomEvent<{ open?: boolean }>).detail ?? {};
			setOpen((current) => detail.open ?? !current);
		}
		window.addEventListener(AGENT_SHEET_EVENT, onToggle);
		return () => window.removeEventListener(AGENT_SHEET_EVENT, onToggle);
	}, []);

	useEffect(() => {
		if (!open) return;
		function onKey(event: KeyboardEvent) {
			if (event.key !== "Escape") return;
			event.preventDefault();
			setOpen(false);
		}
		document.addEventListener("keydown", onKey);
		return () => document.removeEventListener("keydown", onKey);
	}, [open]);

	if (!open) return null;

	return (
		<>
			<div
				className="scrim agent-scrim"
				data-testid="agent-sheet-scrim"
				onClick={() => setOpen(false)}
				aria-hidden="true"
			/>
			<section
				className="panel agent-sheet"
				data-testid="agent-sheet"
				role="dialog"
				aria-modal="true"
				aria-label="Agent approvals"
			>
				<header className="hd">
					<Orb
						state={armed ? "killed" : pending.length > 0 ? "approval" : "idle"}
						size={36}
						label={armed ? "Agent: kill switch armed" : "Agent"}
					/>
					<div>
						<b>Agent</b>
						<span>
							{armed
								? "Stopped · kill switch"
								: pending.length > 0
									? "Waiting for you"
									: "No approval waiting"}{" "}
							· {mode.toUpperCase()}
						</span>
					</div>
					<span className="ses">
						<button
							type="button"
							className="btn ghost icon sm"
							aria-label="Close agent approvals"
							onClick={() => setOpen(false)}
						>
							<Icon name="close" size={16} />
						</button>
					</span>
				</header>
				<div className="body">
					{unavailable && (
						<p className="agent-note err">
							{unavailable} Approvals and the kill switch stay visible; decisions are disabled
							until the API answers.
						</p>
					)}
					{pending.length === 0 && (
						<p className="pnote">No approval is waiting. The kill switch is below.</p>
					)}
					{pending.map((row) => (
						<AgentApprovalCard
							key={row.id}
							approval={row}
							disabled={armed || unavailable !== null}
							disabledReason={
								armed
									? "Kill switch armed: approve and reject are disabled."
									: unavailable !== null
										? "The API did not answer: decisions are disabled rather than guessed."
										: undefined
							}
							onDecided={(next) =>
								setRows((current) => current.map((item) => (item.id === next.id ? next : item)))
							}
						/>
					))}
					<div className="agent-kill">
						<KillSwitchControl initial={killSwitch} initialError={killSwitchError} />
					</div>
				</div>
			</section>
		</>
	);
}
