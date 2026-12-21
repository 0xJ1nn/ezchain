// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { KillSwitchControl, useKillSwitchState } from "@/app/risk/kill-switch";
import { AgentPinDialog } from "@/components/agent-pin-dialog";
import { AgentApprovalCard } from "@/components/agent/agent-approval";
import {
	agentReason,
	getAgentModels,
	getPermissionMode,
	getPinStatus,
	getRiskRails,
	needsModelSetup,
	setPermissionMode,
	type AgentModeState,
	type RiskRails,
} from "@/lib/agent-api";
import {
	AGENT_VIEW_STATES,
	executionModeLabel,
	orbStateFor,
	panelState,
	stateLabel,
	traceRow,
	type AgentViewState,
	type TraceEnvelope,
} from "@/lib/agent-state";
import { fetchAgentApprovals, useAgentStream } from "@/lib/agent-stream";
import type { AgentApproval, AgentModels } from "@/lib/agent-types";
import type { KillSwitchState } from "@/lib/paper-api";

const KEY_SETUP_URL =
	"https://github.com/0xJ1nn/ezchain/blob/main/docs/PROVIDER-KEYS.md";
import { usd0 } from "@/lib/format";
import { Icon } from "./icon";
import { Orb } from "./orb";

// The board's mode notes (agent.html "Permission and think mode" and app.html
// #pnote): one line per mode. The Auto cap is the API's own order limit, never a
// number copied from the board. The mode control is #359's; this panel only
// adds the approval queue, the trace and the kill switch around it.
const MODES: Array<{ id: "ask" | "auto" | "bypass"; label: string }> = [
	{ id: "ask", label: "Ask" },
	{ id: "auto", label: "Auto · smart" },
	{ id: "bypass", label: "Bypass" },
];

const BYPASS_NOTE =
	"Bypass is on. The agent acts without asking, inside the hard risk rails.";

// A rail is named by the server's figure, or "unknown" when the read failed.
// Never a typed-in number and never zero for a value nobody sent.
function railMoney(value: string | null | undefined): string | null {
	if (!value) return null;
	const number = Number(value);
	return Number.isFinite(number) && number > 0 ? usd0(number) : null;
}

function bypassBody(rails: RiskRails | null, orderCap: string | null | undefined): string {
	const cap = railMoney(rails?.maxOrderUsd ?? orderCap);
	const daily = railMoney(rails?.maxDailyLossUsd);
	const capPhrase = cap ? `a ${cap} order cap` : "an unknown order cap";
	const dailyPhrase = daily ? `the ${daily} daily loss stop` : "the unknown daily loss stop";
	return `The agent stops asking. It still cannot pass the hard risk rails: ${capPhrase}, ${dailyPhrase} and your largest-position limit. The kill switch stops it at once.`;
}

function settledReason<T>(result: PromiseSettledResult<T>): unknown {
	return result.status === "rejected" ? result.reason : null;
}

function noteFor(permission: AgentModeState | null): { text: string; tone: string } | null {
	if (!permission) return null;
	if (permission.mode === "ask") {
		return { text: "Ask: asks before every change. Reading every screen is free.", tone: "" };
	}
	if (permission.mode === "auto") {
		const limit = Number(permission.max_order_usd);
		const cap =
			permission.max_order_usd && Number.isFinite(limit) ? `, orders up to ${usd0(limit)}` : "";
		return {
			text: `Auto · smart: acts inside your limits${cap}. Asks for anything new, paid or above the cap.`,
			tone: " auto",
		};
	}
	if (permission.mode === "bypass") {
		return {
			text: "Bypass: never asks. The hard risk rails still hold, and the kill switch stops it.",
			tone: " bypass",
		};
	}
	return { text: "Read only: the agent cannot configure or trade.", tone: "" };
}

// The panel's state note, in the board's own sentences (agent.html STATES).
// States the board does not give a sentence for, and the approval state whose
// card already carries the decision, print nothing.
function stateNote(
	state: AgentViewState,
	options: { unavailable: string | null; armed: boolean },
): string | null {
	switch (state) {
		case "unavailable":
			return options.unavailable ?? "No model to talk to. Approvals and the kill switch still work.";
		case "error":
			return "Provider or tool error.";
		case "budget":
			return "Session or daily budget used.";
		default:
			return null;
	}
}

export interface AgentPanelProps {
	approvals: AgentApproval[];
	killSwitch: KillSwitchState | null;
	killSwitchError: string | null;
	unavailable: string | null;
	/** The execution mode the server reported, or "unknown" when it did not answer. */
	executionMode: string;
	fixture: boolean;
	fixtureTrace: TraceEnvelope[];
}

/**
 * The docked agent panel: #359's permission mode control, with the real
 * approval queue, the session trace and the kill switch added around it.
 *
 * The mode control reads and writes the API's permission mode: Ask and Auto
 * are one immediate write, Bypass is a held confirmation with the PIN when one
 * is set. The banner, the note and the selected button always come from the
 * last server answer, never from what the click hoped would happen.
 *
 * The queue is re-read every 5 s while the panel is open (paused while the tab
 * is hidden); rows are keyed by id, so a re-read never drops a hold in
 * progress. An armed kill switch blocks approving a buy, with the reason
 * shown, but never blocks approving a reduce-only exit or rejecting an order:
 * the server allows reduce-only orders while armed, and an exit is never
 * blocked. Keyboard: Meta+J toggles the panel from the shell, Escape closes
 * it from inside, `a` focuses the first approval's hold button and `r` opens
 * its rejection reason.
 */
export function AgentPanel({
	approvals,
	killSwitch,
	killSwitchError,
	unavailable,
	executionMode,
	fixture,
	fixtureTrace,
}: AgentPanelProps) {
	const closeRef = useRef<HTMLButtonElement>(null);
	const panelRef = useRef<HTMLElement>(null);
	// Counts decisions, so a queue read that started before one is dropped.
	const decisions = useRef(0);
	const [rows, setRows] = useState<AgentApproval[]>(approvals);
	const [sessionId, setSessionId] = useState<string | null>(null);
	const [fixtureState, setFixtureState] = useState<AgentViewState | null>(null);
	const kill = useKillSwitchState(killSwitch);
	const armed = kill?.active === true;

	// #359's mode control state.
	const [permission, setPermission] = useState<AgentModeState | null>(null);
	const [pinSet, setPinSet] = useState(false);
	const [readError, setReadError] = useState<string | null>(null);
	const [writeError, setWriteError] = useState<string | null>(null);
	const [modePending, setModePending] = useState(false);
	const [asking, setAsking] = useState(false);
	const [rails, setRails] = useState<RiskRails | null>(null);
	// Key setup is a server-side step: the provider key is stored through the
	// provider-keys API and never entered in, or returned to, this app. The panel
	// links to the instructions instead of offering a key field.
	const [models, setModels] = useState<AgentModels | null>(null);
	useEffect(() => {
		let live = true;
		void getAgentModels().then((result) => {
			if (live && result.ok) setModels(result.data);
		});
		return () => {
			live = false;
		};
	}, []);
	const setup = needsModelSetup(models);

	// A GET that was already in flight when a write succeeded must not paint the
	// old mode back over the server's new answer.
	const wrote = useRef(false);
	const mode = permission?.mode ?? null;
	const note = noteFor(permission);

	useEffect(() => {
		let live = true;
		Promise.allSettled([getPermissionMode(), getPinStatus()]).then(
			([modeResult, pinResult]) => {
				if (!live || wrote.current) return;
				const modeState = modeResult.status === "fulfilled" ? modeResult.value : null;
				const pinState = pinResult.status === "fulfilled" ? pinResult.value : null;
				if (modeState) setPermission(modeState);
				if (typeof modeState?.pin_set === "boolean") {
					setPinSet(modeState.pin_set);
				} else if (pinState) {
					setPinSet(pinState.set);
				}
				const failed = !modeState
					? settledReason(modeResult)
					: !pinState && typeof modeState.pin_set !== "boolean"
						? settledReason(pinResult)
						: null;
				if (failed) {
					const reason = agentReason(failed);
					setReadError(`${reason.code}: ${reason.message}`);
				}
			},
		);
		return () => {
			live = false;
		};
	}, []);

	function apply(state: AgentModeState) {
		setPermission(state);
		if (typeof state.pin_set === "boolean") setPinSet(state.pin_set);
	}

	// The Bypass dialog names the hard rails; they are read when it opens, and a
	// failed read is shown as unknown rather than filled with a guess.
	useEffect(() => {
		if (!asking) return;
		let live = true;
		void getRiskRails().then((next) => {
			if (live) setRails(next);
		});
		return () => {
			live = false;
		};
	}, [asking]);

	async function choose(next: "ask" | "auto") {
		if (modePending) return;
		setModePending(true);
		setWriteError(null);
		try {
			apply(await setPermissionMode(next));
			wrote.current = true;
		} catch (error) {
			const reason = agentReason(error);
			setWriteError(`${reason.code}: ${reason.message}`);
		} finally {
			setModePending(false);
		}
	}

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

	// Re-read the queue while the panel is open, so an approval raised after
	// the page loaded appears and one decided elsewhere leaves the pending
	// set. A failed re-read keeps the rows already on screen; the next tick
	// tries again.
	useEffect(() => {
		let live = true;
		async function refresh() {
			// A closed panel is display: none, so it has no client rects.
			if (document.visibilityState === "hidden" || !panelRef.current?.getClientRects().length) return;
			const seen = decisions.current;
			try {
				const next = await fetchAgentApprovals();
				// An answer from before a decision would show the order as pending again.
				if (live && seen === decisions.current) setRows(next);
			} catch {
				// Keep the rows on screen; decisions stay disabled only when the
				// initial server read already failed (the `unavailable` prop).
			}
		}
		const timer = window.setInterval(() => {
			void refresh();
		}, 5_000);
		const onVisible = () => {
			if (document.visibilityState === "visible") void refresh();
		};
		document.addEventListener("visibilitychange", onVisible);
		return () => {
			live = false;
			window.clearInterval(timer);
			document.removeEventListener("visibilitychange", onVisible);
		};
	}, []);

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
	const panelNote = stateNote(state, { unavailable, armed });

	const onDecided = useCallback((next: AgentApproval) => {
		decisions.current += 1;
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

	return (
		<aside
			ref={panelRef}
			className="panel"
			data-testid="agent-panel"
			data-state={state}
			aria-label="Agent"
			onKeyDown={onKeyDown}
		>
			<div className="hd">
				<Orb
					state={setup ? "unavailable" : orbStateFor(state, armed)}
					size={36}
					label={setup ? "Agent: model not set up" : `Agent: ${stateLabel(state)}`}
				/>
				<div>
					<b>Agent</b>
					<span id="astate" data-testid="agent-state">
						{setup
							? `Set up your model · ${executionModeLabel(executionMode)}`
							: `${stateLabel(state)} · ${executionModeLabel(executionMode)}`}
					</span>
				</div>
				<span className="ses">
					<Link className="btn ghost icon sm" href="/agent" aria-label="Agent page">
						<Icon name="time" size={16} />
					</Link>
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
				<div className="bypassbar" role="alert" data-testid="kill-banner">
					<Icon name="power" size={16} />
					<span><b>Kill switch is on.</b></span>
				</div>
			)}
			{mode === "bypass" && (
				<div className="bypassbar" role="alert" data-testid="bypass-banner">
					<Icon name="warning" size={16} />
					<span>{BYPASS_NOTE}</span>
					<button type="button" onClick={() => choose("ask")} disabled={modePending}>
						Turn off
					</button>
				</div>
			)}
			<div className="body" id="thread">
				{setup && (
					<div className="note warn" role="status" data-testid="agent-model-setup">
						<strong>Set up your model.</strong> No model can answer yet: every provider
						either needs a key this workspace does not hold or is unavailable. Add the
						key on the server; it never enters this app.
						<div style={{ marginTop: 8 }}>
							<a
								className="btn sm primary"
								href={KEY_SETUP_URL}
								target="_blank"
								rel="noreferrer"
							>
								Key setup
							</a>
						</div>
					</div>
				)}
				{panelNote && (
					<p className={`agent-note ${state === "unavailable" || state === "error" ? "err" : state === "budget" ? "warn" : "info"}`}>
						{panelNote}
					</p>
				)}

				{pending.map((row) => {
					const reduceOnly = row.intent.reduce_only === true;
					const approveDisabled = unavailable !== null || (armed && !reduceOnly);
					return (
						<AgentApprovalCard
							key={row.id}
							approval={row}
							approveDisabled={approveDisabled}
							rejectDisabled={unavailable !== null}
							disabledReason={
								unavailable !== null
									? "The API did not answer: decisions are disabled rather than guessed."
									: armed && !reduceOnly
										? "Kill switch armed: this order cannot be approved."
										: undefined
							}
							onDecided={onDecided}
						/>
					);
				})}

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
									<span className="m">
										{row.execution_reason ? `${row.status} · ${row.execution_reason}` : row.status}
									</span>
								</div>
							))}
					</section>
				)}

				<section className="agent-trace" aria-label="Trace" data-testid="agent-trace">
					<div className="hd2">
						<h3>Trace</h3>
						<span>{stream.events.length} steps</span>
					</div>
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
				<div className="ctxs" id="ctxs" />
				<div className="composer">
					<Orb state="idle" size={20} />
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
						{MODES.map((item) => (
							<button
								key={item.id}
								type="button"
								className={mode === item.id ? "on" : undefined}
								data-m={item.id}
								aria-pressed={mode === item.id}
								disabled={modePending}
								onClick={() => (item.id === "bypass" ? setAsking(true) : choose(item.id))}
							>
								{item.label}
							</button>
						))}
					</div>
				</div>
				{note && <div className={`pnote${note.tone}`}>{note.text}</div>}
				{readError && (
					<div className="pnote" role="status">
						{readError}
					</div>
				)}
				{writeError && (
					<div className="note err mt-12" role="alert">
						{writeError}
					</div>
				)}
			</div>
			{asking && (
				<AgentPinDialog
					title="Turn on Bypass?"
					warn
					intro={<p>{bypassBody(rails, permission?.max_order_usd)}</p>}
					pinLabel="Enter your PIN"
					showPinLabel
					action="Hold to turn on Bypass"
					variant="sell"
					showPin={pinSet}
					onConfirm={async (pin) => {
						try {
							apply(await setPermissionMode("bypass", pin || undefined));
							wrote.current = true;
							setAsking(false);
							return null;
						} catch (error) {
							return agentReason(error);
						}
					}}
					onClose={() => setAsking(false)}
				/>
			)}
		</aside>
	);
}
