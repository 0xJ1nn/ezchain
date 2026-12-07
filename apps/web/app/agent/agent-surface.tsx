// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { KillSwitchControl, useKillSwitchState } from "@/app/risk/kill-switch";
import { AgentApprovalCard } from "@/components/agent/agent-approval";
import { Icon } from "@/components/brand/icon";
import { Orb } from "@/components/brand/orb";
import {
	orbStateFor,
	stateLabel,
	shortId,
	traceRow,
	type TraceEnvelope,
} from "@/lib/agent-state";
import { useAgentStream } from "@/lib/agent-stream";
import { copyText } from "@/lib/clipboard";
import type {
	AgentApproval,
	AgentBuckets,
	AgentCapabilities,
	AgentKey,
	AgentModels,
	AgentPermission,
	ProviderKey,
} from "@/lib/agent-types";
import type { KillSwitchState } from "@/lib/paper-api";
import { AgentKeys } from "./agent-keys";
import { AgentSettings } from "./agent-settings";

export interface AgentSurfaceProps {
	mode: string;
	fixture: boolean;
	fixtureTrace: TraceEnvelope[];
	initialSession: string | null;
	initialApprovals: AgentApproval[];
	initialPermission: AgentPermission | null;
	initialModels: AgentModels | null;
	initialKeys: AgentKey[];
	initialBuckets: AgentBuckets | null;
	initialCapabilities: AgentCapabilities | null;
	initialProviderKeys: ProviderKey[];
	killSwitch: KillSwitchState | null;
	killSwitchError: string | null;
	unavailable: string | null;
}

function clock(at: string | null | undefined): string {
	if (!at) return "—";
	const date = new Date(at);
	if (Number.isNaN(date.getTime())) return at;
	return date.toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", hour12: false });
}

/**
 * Copy through the clipboard API, falling back to the one selection the browser
 * still allows. The text is the caller's; nothing is transformed.
 */

export function AgentSurface({
	mode,
	fixture,
	fixtureTrace,
	initialSession,
	initialApprovals,
	initialPermission,
	initialModels,
	initialKeys,
	initialBuckets,
	initialCapabilities,
	initialProviderKeys,
	killSwitch,
	killSwitchError,
	unavailable,
}: AgentSurfaceProps) {
	const kill = useKillSwitchState(killSwitch);
	const armed = kill?.active === true;
	const [approvals, setApprovals] = useState(initialApprovals);
	const [sessionId, setSessionId] = useState<string | null>(initialSession);
	const [draftSession, setDraftSession] = useState(initialSession ?? "");
	const [filter, setFilter] = useState<"pending" | "decided" | "all">("pending");
	const [events, setEvents] = useState<TraceEnvelope[]>(fixture ? fixtureTrace : []);
	const [openTrace, setOpenTrace] = useState<Set<string>>(new Set());
	const [copied, setCopied] = useState<string | null>(null);

	const pending = useMemo(
		() => approvals.filter((row) => row.status === "pending"),
		[approvals],
	);
	const stream = useAgentStream({
		sessionId,
		pendingApprovals: pending.length,
		killSwitchArmed: armed,
		apiReachable: unavailable === null,
		fixtureEvents: fixtureTrace,
	});

	// The hook owns the live tail; the page also keeps the fixture rows, and any
	// event the hook appends is merged once so expand/copy sees the same list.
	useEffect(() => {
		if (stream.events.length === 0) return;
		setEvents((current) => {
			const seen = new Set(current.map((event) => event.id));
			const next = stream.events.filter((event) => !seen.has(event.id));
			return next.length === 0 ? current : [...current, ...next];
		});
	}, [stream.events]);

	const onDecided = useCallback((next: AgentApproval) => {
		setApprovals((current) => current.map((row) => (row.id === next.id ? next : row)));
	}, []);

	const viewState = armed ? "blocked" : pending.length > 0 ? "approval" : stream.state;
	const orbState = orbStateFor(
		armed ? "blocked" : pending.length > 0 ? "approval" : stream.state,
		armed,
	);

	function attach(event: React.FormEvent<HTMLFormElement>) {
		event.preventDefault();
		setSessionId(draftSession.trim() || null);
	}

	const shown =
		filter === "pending"
			? pending
			: filter === "decided"
				? approvals.filter((row) => row.status !== "pending")
				: approvals;

	return (
		<div className="agent-page">
			<div className="col">
				<section className="card sess" aria-label="Session">
					<div className="card-hd">
						<b>Session</b>
						<span className="muted end">{sessionId ? shortId(sessionId) : "none attached"}</span>
					</div>
					<form className="row attach" onSubmit={attach}>
						<input
							aria-label="Session id"
							placeholder="Attach a session id"
							value={draftSession}
							onChange={(event) => setDraftSession(event.target.value)}
							maxLength={200}
						/>
						<button type="submit" className="btn sm">
							Attach
						</button>
					</form>
					{sessionId ? (
						<div className="r on" data-testid="session-row">
							<Orb state={orbState} size={26} label={`Agent: ${stateLabel(stream.state)}`} />
							<div className="t">
								<b>Session {shortId(sessionId)}</b>
								<span className="m">
									streaming gateway · {stream.connection === "error" ? "reconnecting" : "PAPER"}
								</span>
							</div>
							<span className={`badge ${stream.connection === "error" ? "red" : "blue"}`}>
								{stream.connection === "error" ? "Reconnecting" : stateLabel(stream.state)}
							</span>
						</div>
					) : (
						<p className="muted">
							The API exposes no session index, so a session is listed here once its id is
							attached. Approvals below need no session.
						</p>
					)}
					{pending.map((row) => (
						<div className="r" key={row.id}>
							<Orb state="approval" size={26} label="Agent: waiting for you" />
							<div className="t">
								<b>
									{row.intent.side} ${row.intent.amount_usd} {row.intent.chain}
								</b>
								<span className="m">
									{row.mode} · strategy {row.intent.strategy_id ?? "none"}
								</span>
							</div>
							<span className="badge amber">Waiting for you</span>
							<span className="num muted">{clock(row.expires_at)}</span>
						</div>
					))}
				</section>

				<section className="card" aria-label="Approval queue">
					<div className="card-hd">
						<b>Approvals</b>
						<span className="muted end">
							{pending.length} pending · {approvals.length} total
						</span>
					</div>
					<div className="tabs" role="tablist" aria-label="Approval filter">
						{(["pending", "decided", "all"] as const).map((value) => (
							<button
								key={value}
								type="button"
								role="tab"
								aria-selected={filter === value}
								className={filter === value ? "on" : undefined}
								onClick={() => setFilter(value)}
							>
								{value[0].toUpperCase() + value.slice(1)}
							</button>
						))}
					</div>
					{shown.length === 0 && <p className="muted">Nothing in this part of the queue.</p>}
					{shown.map((row) => (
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
				</section>

				<AgentKeys initial={initialKeys} />
			</div>

			<div className="col">
				<section className="card trace" aria-label="Trace" data-testid="agent-trace">
					<div className="hd">
						<h3>Trace</h3>
						<span>
							{events.length} steps · {fixture ? "fixture session" : sessionId ? "live" : "no session"}
						</span>
						{events.length > 0 && (
							<button
								type="button"
								className="btn ghost icon sm"
								aria-label="Copy the whole trace"
								onClick={async () => {
									const ok = await copyText(events.map((event) => JSON.stringify(event)).join("\n"));
									setCopied(ok ? "all" : null);
								}}
							>
								<Icon name="copy" size={16} />
							</button>
						)}
					</div>
					{events.length === 0 && (
						<p className="muted">
							No trace rows. Attach a session above to tail the streaming gateway.
						</p>
					)}
					{events.map((event, index) => {
						const row = traceRow(event);
						const open = openTrace.has(event.id);
						return (
							<div className="wf-wrap" key={`${event.id}-${index}`}>
								<div className="wf">
									<span className="n">{index + 1}</span>
									<span className="k">{row.label}</span>
									<span className="d">{row.detail}</span>
									<span className="at">{clock(event.at)}</span>
									<button
										type="button"
										className="btn ghost icon sm"
										aria-expanded={open}
										aria-label={`${open ? "Collapse" : "Expand"} ${row.label}`}
										onClick={() =>
											setOpenTrace((current) => {
												const next = new Set(current);
												if (next.has(event.id)) next.delete(event.id);
												else next.add(event.id);
												return next;
											})
										}
									>
										<Icon name="chevron-down" size={16} />
									</button>
									<button
										type="button"
										className="btn ghost icon sm"
										aria-label={`Copy ${row.label}`}
										onClick={async () => {
											const ok = await copyText(JSON.stringify(event, null, 2));
											setCopied(ok ? event.id : null);
										}}
									>
										<Icon name="copy" size={16} />
									</button>
								</div>
								{open && (
									<pre className="wf-json" aria-label={`${row.label} envelope`}>
										{JSON.stringify(event, null, 2)}
									</pre>
								)}
								{copied === event.id && (
									<span className="sr-only" role="status">
										Copied {row.label}
									</span>
								)}
							</div>
						);
					})}
					{copied === "all" && (
						<span className="sr-only" role="status">
							Copied the whole trace
						</span>
					)}
				</section>

				<section className="card killcard" aria-label="Kill switch">
					<div className="card-hd">
						<b>Kill switch</b>
						<span className="muted end">{mode.toUpperCase()}</span>
					</div>
					<KillSwitchControl initial={killSwitch} initialError={killSwitchError} />
				</section>

				<section className="card" aria-label="View state">
					<div className="card-hd">
						<b>View state</b>
						<span className="muted end">one table</span>
					</div>
					<div className="row state-line" data-testid="agent-view-state" data-state={viewState}>
						<Orb state={orbState} size={28} label={`Agent: ${stateLabel(stream.state)}`} />
						<div>
							<b>{stateLabel(stream.state)}</b>
							<span className="muted">
								{armed
									? "kill switch armed"
									: pending.length > 0
										? `${pending.length} waiting for you`
										: stream.connection === "error"
											? "the stream is reconnecting"
											: "no pending approval"}
							</span>
						</div>
					</div>
					<p className="muted">
						The orb frames come from the board&apos;s twelve states. This page paints the seven
						product states through one table; no number is computed here.
					</p>
				</section>
			</div>

			<AgentSettings
				initialPermission={initialPermission}
				initialModels={initialModels}
				initialBuckets={initialBuckets}
				initialCapabilities={initialCapabilities}
				initialProviderKeys={initialProviderKeys}
				armed={armed}
			/>
		</div>
	);
}
