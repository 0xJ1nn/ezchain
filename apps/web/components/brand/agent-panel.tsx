// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { KillSwitchControl, useKillSwitchState } from "@/app/risk/kill-switch";
import { AgentApprovalCard } from "@/components/agent/agent-approval";
import { Icon } from "@/components/brand/icon";
import { Orb } from "@/components/brand/orb";
import {
	AGENT_VIEW_STATES,
	orbStateFor,
	panelState,
	stateLabel,
	traceRow,
	type AgentViewState,
	type TraceEnvelope,
} from "@/lib/agent-state";
import { setAgentPermissionMode, useAgentStream } from "@/lib/agent-stream";
import type { AgentApproval, AgentPermission } from "@/lib/agent-types";
import type { KillSwitchState } from "@/lib/paper-api";

const PERMISSION_LABELS: Record<string, string> = {
	ask: "Ask",
	auto: "Auto",
	read_only: "Read-only",
};

function permissionNote(permission: AgentPermission | null): string {
	if (!permission) return "Permission mode unknown: the API did not answer. Nothing is assumed.";
	switch (permission.mode) {
		case "auto":
			return permission.max_order_usd
				? `Auto: orders up to $${permission.max_order_usd} go through without asking; anything above waits for you.`
				: "Auto: small orders inside the limit go through; larger ones wait for you.";
		case "read_only":
			return "Read-only: the agent proposes, never writes. Approvals still need you.";
		default:
			return "Ask: every order waits for you.";
	}
}

function stateNote(
	state: AgentViewState,
	options: { unavailable: string | null; armed: boolean; connection: string },
): string | null {
	switch (state) {
		case "unavailable":
			return options.unavailable ?? "Model offline. Approvals and the kill switch still work.";
		case "error":
			return "The session failed. The trace below keeps the server's reason.";
		case "budget":
			return "The session, daily or team budget is used up. Nothing new runs until it resets.";
		case "blocked":
			return options.armed
				? "Kill switch armed. Every write control here is disabled."
				: "The agent is blocked: a read-only mode or an out-of-scope tool. Nothing was written.";
		case "approval":
			// No banner: the shared approval card itself carries the decision.
			return null;
		case "streaming":
			return options.connection === "error"
				? "The stream dropped. The browser keeps retrying from the last event it saw."
				: "Working. The trace updates as the session runs.";
		default:
			return null;
	}
}

export interface AgentPanelProps {
	approvals: AgentApproval[];
	permission: AgentPermission | null;
	killSwitch: KillSwitchState | null;
	killSwitchError: string | null;
	unavailable: string | null;
	mode: string;
	fixture: boolean;
	fixtureTrace: TraceEnvelope[];
}

/**
 * The docked agent panel: real approval queue, the session trace, the kill
 * switch and the permission mode, in the board's third column.
 *
 * It is a client component because it tails the streaming gateway and decides
 * approvals, but it computes nothing: states come from agent-state.ts, and every
 * number is a string the server sent. Keyboard: Meta+J toggles the panel from the
 * shell, Escape closes it from inside, `a` focuses the first approval's hold
 * button and `r` opens its rejection reason.
 */
export function AgentPanel({
	approvals,
	permission,
	killSwitch,
	killSwitchError,
	unavailable,
	mode,
	fixture,
	fixtureTrace,
}: AgentPanelProps) {
	const closeRef = useRef<HTMLButtonElement>(null);
	const [rows, setRows] = useState<AgentApproval[]>(approvals);
	const [perm, setPerm] = useState<AgentPermission | null>(permission);
	const [permError, setPermError] = useState<string | null>(null);
	const [permPending, setPermPending] = useState(false);
	const [sessionId, setSessionId] = useState<string | null>(null);
	const [fixtureState, setFixtureState] = useState<AgentViewState | null>(null);
	const kill = useKillSwitchState(killSwitch);
	const armed = kill?.active === true;

	// The URL names the session to tail and, in a fixture build, may pin a state for
	// a browser test. Read after mount: the href is not a secret and the panel is
	// the same server-rendered markup either way.
	useEffect(() => {
		const params = new URLSearchParams(window.location.search);
		const session = params.get("agent_session");
		if (session) setSessionId(session);
		if (fixture) {
			const pinned = params.get("agent_state");
			if (pinned && (AGENT_VIEW_STATES as readonly string[]).includes(pinned)) {
				setFixtureState(pinned as AgentViewState);
			}
		}
	}, [fixture]);

	const pending = useMemo(() => rows.filter((row) => row.status === "pending"), [rows]);
	const stream = useAgentStream({
		sessionId,
		pendingApprovals: pending.length,
		killSwitchArmed: armed,
		apiReachable: unavailable === null,
		fixtureEvents: fixtureTrace,
	});
	const state = fixtureState ?? panelState({
		pendingApprovals: pending.length,
		killSwitchArmed: armed,
		apiReachable: unavailable === null,
		streamError: stream.connection === "error",
		lastEvent: stream.lastEvent,
	});
	const note = stateNote(state, { unavailable, armed, connection: stream.connection });

	const onDecided = useCallback((next: AgentApproval) => {
		setRows((current) => current.map((row) => (row.id === next.id ? next : row)));
	}, []);

	function close() {
		closeRef.current?.click();
	}

	function onKeyDown(event: React.KeyboardEvent<HTMLElement>) {
		const target = event.target as HTMLElement;
		if (target.closest("input, textarea, select, [contenteditable='true']")) return;
		if (event.key === "Escape") {
			event.preventDefault();
			close();
			return;
		}
		if (pending.length === 0) return;
		const card = target.closest<HTMLElement>("[data-approval-id]");
		const id = card?.dataset.approvalId ?? pending[0].id;
		const key = event.key.toLowerCase();
		if (key === "a") {
			event.preventDefault();
			document.querySelector<HTMLElement>(`[data-approval-id='${id}'] [data-testid="approval-confirm"]`)?.focus();
		} else if (key === "r") {
			event.preventDefault();
			const scope = document.querySelector<HTMLElement>(`[data-approval-id='${id}']`);
			Array.from(scope?.querySelectorAll<HTMLButtonElement>("button") ?? []).find(
				(button) => button.textContent?.trim() === "Reject",
			)?.click();
		}
	}

	async function chooseMode(next: "ask" | "auto" | "read_only") {
		if (armed || permPending || perm?.mode === next) return;
		setPermPending(true);
		setPermError(null);
		try {
			setPerm(await setAgentPermissionMode(next));
		} catch (caught) {
			const typed = caught as { code?: string; message?: string };
			setPermError(`${typed.code ?? "PERMISSION_FAILED"}: ${typed.message ?? "the mode change failed"}`);
		} finally {
			setPermPending(false);
		}
	}

	return (
		<aside
			className="panel"
			data-testid="agent-panel"
			data-state={state}
			aria-label="Agent"
			onKeyDown={onKeyDown}
		>
			<div className="hd">
				<Orb
					state={orbStateFor(state, armed)}
					size={36}
					label={`Agent: ${stateLabel(state)}`}
				/>
				<div>
					<b>Agent</b>
					<span id="astate" data-testid="agent-state">
						{stateLabel(state)} · {mode.toUpperCase()}
					</span>
				</div>
				<span className="ses">
					<button type="button" className="btn ghost icon sm" aria-label="Past chats" disabled>
						<Icon name="time" size={16} />
					</button>
					<button type="button" className="btn ghost icon sm" aria-label="New chat" disabled>
						<Icon name="add" size={16} />
					</button>
					<button
						ref={closeRef}
						type="button"
						className="btn ghost icon sm"
						data-action="agent"
						aria-label="Close agent panel"
					>
						<Icon name="close" size={16} />
					</button>
				</span>
			</div>

			{armed && (
				<div className="bypassbar" role="alert">
					<Icon name="power" size={16} />
					Kill switch armed: the agent is stopped and every write control is disabled.
				</div>
			)}

			<div className="body" id="thread">
				{note && (
					<p className={`agent-note ${state === "unavailable" || state === "error" || state === "blocked" ? "err" : state === "budget" || state === "approval" ? "warn" : "info"}`}>
						{note}
					</p>
				)}

				{pending.length === 0 && rows.length > 0 && (
					<p className="pnote">No approval is pending. The last decisions are below.</p>
				)}

				{rows
					.filter((row) => row.status === "pending")
					.map((row) => (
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
							onDecided={onDecided}
						/>
					))}

				{rows.filter((row) => row.status !== "pending").length > 0 && (
					<section className="agent-trace" aria-label="Decided approvals">
						<div className="hd2">
							<h3>Decided</h3>
						</div>
						{rows
							.filter((row) => row.status !== "pending")
							.map((row) => (
								<div className="row-line" key={row.id}>
									<span className={`lamp ${row.status === "rejected" || row.status === "failed" ? "err" : "ok"}`} />
									<span>
										{row.intent.side} ${row.intent.amount_usd} · {row.intent.chain}
									</span>
									<span className="m">{row.status}</span>
								</div>
							))}
					</section>
				)}

				<section className="agent-trace" aria-label="Trace" data-testid="agent-trace">
					<div className="hd2">
						<h3>Trace</h3>
						<span>{stream.events.length} steps</span>
					</div>
					{stream.events.length === 0 && (
						<p className="pnote">
							No trace yet. {sessionId ? "The stream is connecting." : "Open a session with ?agent_session=<id>."}
						</p>
					)}
					{stream.events.map((event, index) => {
						const row = traceRow(event);
						return (
							<div className={`tool ${row.status}`} key={`${event.id}-${index}`}>
								<span className={row.status === "err" ? "bad" : row.status === "wait" ? "wait" : "ok"}>
									{row.status === "wait" ? (
										<span className="spinner" aria-hidden="true" />
									) : (
										<Icon name={row.status === "err" ? "alert-circle" : "checkmark"} size={13} />
									)}
								</span>
								<span>
									<b>{row.label}</b> {row.detail && <span className="m">· {row.detail}</span>}
								</span>
								<span className="m">{event.at.slice(11, 19)}</span>
							</div>
						);
					})}
				</section>

				<section className="agent-kill" aria-label="Kill switch">
					<KillSwitchControl initial={killSwitch} initialError={killSwitchError} />
				</section>
			</div>

			<div className="foot">
				<div className="composer">
					<Orb state="listening" size={20} />
					<input
						placeholder="Ask anything, or tell it what to set up"
						aria-label="Ask the agent"
						disabled
					/>
					<button type="button" className="btn sm primary icon" aria-label="Send" disabled>
						<Icon name="send" size={16} />
					</button>
				</div>
				<div className="ptools">
					<div className="seg" id="amode" role="group" aria-label="Agent permission">
						{(["ask", "auto", "read_only"] as const).map((value) => (
							<button
								key={value}
								type="button"
								className={perm?.mode === value ? "on" : undefined}
								aria-pressed={perm?.mode === value}
								disabled={armed || permPending}
								onClick={() => chooseMode(value)}
							>
								{PERMISSION_LABELS[value]}
							</button>
						))}
					</div>
				</div>
				<div className={`pnote ${perm?.mode === "auto" ? "auto" : perm?.mode === "read_only" ? "bypass" : ""}`}>
					{permError ?? permissionNote(perm)}
				</div>
			</div>
		</aside>
	);
}
