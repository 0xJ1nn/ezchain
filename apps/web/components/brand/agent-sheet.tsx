// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useEffect, useState } from "react";
import { useKillSwitchState } from "@/app/risk/kill-switch";
import { AgentApprovalCard } from "@/components/agent/agent-approval";
import { Icon } from "@/components/brand/icon";
import { Orb } from "@/components/brand/orb";
import { executionModeLabel } from "@/lib/agent-state";
import { fetchAgentApprovals } from "@/lib/agent-stream";
import type { AgentApproval } from "@/lib/agent-types";
import type { KillSwitchState } from "@/lib/paper-api";

/** The shell controller asks the sheet to open; the sheet owns its own state. */
export const AGENT_SHEET_EVENT = "ezchain:agent-sheet";

function shortAddress(address: string): string {
	return address.length <= 12 ? address : `${address.slice(0, 6)}…${address.slice(-4)}`;
}

function capitalise(side: string): string {
	return side.charAt(0).toUpperCase() + side.slice(1).toLowerCase();
}

function clock(at: number): string {
	const safe = Math.max(0, Math.floor(at / 1000));
	return `${Math.floor(safe / 60)}:${String(safe % 60).padStart(2, "0")}`;
}

function countdown(expiresAt: string | null | undefined, now: number): string | null {
	if (!expiresAt) return null;
	const end = Date.parse(expiresAt);
	return Number.isNaN(end) ? null : clock(end - now);
}

function timeOfDay(at: string | null | undefined): string | null {
	if (!at) return null;
	const date = new Date(at);
	if (Number.isNaN(date.getTime())) return at;
	return date.toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", hour12: false });
}

/**
 * The phone's agent surface: the board's two phone screens (agent.html §33).
 * "Approvals" is the queue, newest first, each row with its countdown; opening
 * a row shows "Approve" with the same shared card as the desktop. It is a
 * direct child of `.app` with the board's `.panel` class, so it belongs to the
 * shell chrome exactly like the docked panel. Decisions stay at least 44 px.
 */
export function AgentSheet({
	approvals: initial,
	killSwitch,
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
	const [selectedId, setSelectedId] = useState<string | null>(null);
	const [now, setNow] = useState(() => Date.now());
	const kill = useKillSwitchState(killSwitch);
	const armed = kill?.active === true;
	const pending = rows.filter((row) => row.status === "pending");
	const decided = rows.filter((row) => row.status !== "pending");
	const selected = rows.find((row) => row.id === selectedId) ?? null;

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
		setNow(Date.now());
		const timer = window.setInterval(() => setNow(Date.now()), 1000);
		function onKey(event: KeyboardEvent) {
			if (event.key !== "Escape") return;
			event.preventDefault();
			setOpen(false);
		}
		document.addEventListener("keydown", onKey);
		return () => {
			window.clearInterval(timer);
			document.removeEventListener("keydown", onKey);
		};
	}, [open]);

	useEffect(() => {
		if (!open) setSelectedId(null);
	}, [open]);

	// Re-read the queue while the sheet is open, paused while the tab is
	// hidden, so an approval raised meanwhile appears and one decided
	// elsewhere leaves the pending list. Rows keep their ids, so the open
	// card's hold is not dropped.
	useEffect(() => {
		if (!open) return;
		let live = true;
		async function refresh() {
			if (document.visibilityState === "hidden") return;
			try {
				const next = await fetchAgentApprovals();
				if (live) setRows(next);
			} catch {
				// Keep the rows on screen.
			}
		}
		const timer = window.setInterval(() => {
			void refresh();
		}, 5_000);
		return () => {
			live = false;
			window.clearInterval(timer);
		};
	}, [open]);

	if (!open) return null;

	function onDecided(next: AgentApproval) {
		setRows((current) => current.map((item) => (item.id === next.id ? next : item)));
		setSelectedId(null);
	}

	const selectedReduceOnly = selected?.intent.reduce_only === true;
	const disabledReason =
		unavailable !== null
			? "The API did not answer: decisions are disabled rather than guessed."
			: armed && !selectedReduceOnly
				? "Kill switch armed: this order cannot be approved."
				: undefined;

	return (
		<>
			<div
				className="agent-scrim"
				data-testid="agent-sheet-scrim"
				onClick={() => setOpen(false)}
				aria-hidden="true"
			/>
			<section
				className="panel agent-sheet"
				data-testid="agent-sheet"
				role="dialog"
				aria-modal="true"
				aria-label={selected ? "Approve" : "Approvals"}
			>
				{selected ? (
					<>
						<header className="ph">
							<button
								type="button"
								className="btn ghost sm"
								aria-label="Back to approvals"
								onClick={() => setSelectedId(null)}
							>
								Back
							</button>
							<h3>Approve</h3>
							<button
								type="button"
								className="btn ghost icon sm"
								aria-label="Close agent approvals"
								onClick={() => setOpen(false)}
							>
								<Icon name="close" size={16} />
							</button>
						</header>
						<div className="body">
							<AgentApprovalCard
								approval={selected}
								approveDisabled={unavailable !== null || (armed && !selectedReduceOnly)}
								rejectDisabled={unavailable !== null}
								disabledReason={disabledReason}
								onDecided={onDecided}
							/>
						</div>
					</>
				) : (
					<>
						<header className="ph">
							<h3>Approvals</h3>
							<span className="badge amber">{pending.length} waiting</span>
							<span className="sr-only">· {executionModeLabel(mode)}</span>
							<button
								type="button"
								className="btn ghost icon sm"
								aria-label="Close agent approvals"
								onClick={() => setOpen(false)}
							>
								<Icon name="close" size={16} />
							</button>
						</header>
						<div className="body">
							{unavailable && <p className="agent-note err">{unavailable}</p>}
							{pending.map((row) => {
								const left = countdown(row.expires_at, now);
								return (
									<button
										type="button"
										className="card q"
										key={row.id}
										data-testid="phone-approval-row"
										data-approval-id={row.id}
										onClick={() => setSelectedId(row.id)}
									>
										<Orb state="approval" size={26} label="Agent: waiting for you" />
										<span className="t">
											<b>
												{capitalise(row.intent.side)} ${row.intent.amount_usd}
											</b>
											<span className="m">
												{row.intent.chain} · {shortAddress(row.intent.token_address)}
											</span>
										</span>
										{left && <span className="exp">{left}</span>}
									</button>
								);
							})}
							{decided.map((row) => {
								const at = timeOfDay(row.decided_at ?? row.executed_at);
								return (
									<div
										className="card q done"
										key={row.id}
										data-approval-id={row.id}
										style={{ opacity: 0.6 }}
									>
										<Orb state="done" size={26} label="Agent: done" />
										<span className="t">
											<b>
												{capitalise(row.intent.side)} ${row.intent.amount_usd}
											</b>
											<span className="m">
												{capitalise(row.status)}
												{at ? ` · ${at}` : ""}
											</span>
										</span>
										{row.status === "executed" ? (
											<span className="badge green">Filled</span>
										) : (
											<span className="badge">{capitalise(row.status)}</span>
										)}
									</div>
								);
							})}
							{rows.length === 0 && <p className="pnote">No approval is waiting.</p>}
						</div>
					</>
				)}
			</section>
		</>
	);
}
