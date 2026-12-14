// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { KillSwitchControl, useKillSwitchState } from "@/app/risk/kill-switch";
import { AgentApprovalCard } from "@/components/agent/agent-approval";
import { Orb } from "@/components/brand/orb";
import {
	orbStateFor,
	stateLabel,
	shortId,
	traceRow,
	type TraceEnvelope,
} from "@/lib/agent-state";
import { fetchAgentApprovals, useAgentStream } from "@/lib/agent-stream";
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

function latencyMs(event: TraceEnvelope): number | null {
	const latency = event.fields?.latency_ms;
	return typeof latency === "number" && latency >= 0 ? latency : null;
}

/**
 * The trace span the board's timing lanes are drawn on: the first event's time
 * to the last event's end. Lanes position each step by its own recorded time
 * and latency; no duration is invented for a step that recorded none.
 */
function traceSpan(events: TraceEnvelope[]): { start: number; end: number } {
	let start = Number.POSITIVE_INFINITY;
	let end = Number.NEGATIVE_INFINITY;
	for (const event of events) {
		const at = Date.parse(event.at);
		if (Number.isNaN(at)) continue;
		start = Math.min(start, at);
		end = Math.max(end, at + (latencyMs(event) ?? 0));
	}
	if (!Number.isFinite(start) || end <= start) return { start: 0, end: 1 };
	return { start, end };
}

function lane(event: TraceEnvelope, span: { start: number; end: number }): string {
	const at = Date.parse(event.at);
	const latency = latencyMs(event);
	if (Number.isNaN(at) || latency === null) return "0% 0%";
	const total = span.end - span.start;
	const left = Math.max(0, Math.min(100, ((at - span.start) / total) * 100));
	const width = Math.max(0, Math.min(100 - left, (latency / total) * 100));
	return `${left}% ${width}%`;
}

function durationText(event: TraceEnvelope): string {
	const latency = latencyMs(event);
	if (latency === null) return "—";
	return latency >= 1000 ? `${(latency / 1000).toFixed(1)} s` : `${latency} ms`;
}

function laneColor(event: TraceEnvelope, status: string): string {
	if (status === "wait") return "var(--amber)";
	if (status === "err") return "var(--red)";
	switch (event.kind) {
		case "outcome":
			return "var(--green)";
		case "turn":
		case "session_start":
			return "var(--violet)";
		default:
			return "var(--blue)";
	}
}

export function AgentSurface({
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
	const [sessionId] = useState<string | null>(initialSession);
	const [filter, setFilter] = useState<"pending" | "decided" | "all">("pending");
	const [events, setEvents] = useState<TraceEnvelope[]>(fixture ? fixtureTrace : []);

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
	// event the hook appends is merged once into the same trace list.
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

	// Re-read the queue while the page is open, paused while the tab is hidden;
	// rows are keyed by id, so a re-read never drops a hold in progress. A
	// failed re-read keeps the rows already on screen.
	useEffect(() => {
		let live = true;
		async function refresh() {
			if (document.visibilityState === "hidden") return;
			try {
				const next = await fetchAgentApprovals();
				if (live) setApprovals(next);
			} catch {
				// Keep the rows on screen.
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

	const orbState = orbStateFor(
		armed ? "blocked" : pending.length > 0 ? "approval" : stream.state,
		armed,
	);

	// The one session this page can name: the URL's, or the fixture trace's.
	// The API has no session index, so the board's sessions list shows that one
	// row rather than inventing names, sources or costs for others.
	const knownSessionId = sessionId ?? events[0]?.session_id ?? null;
	const sessionName = knownSessionId ? shortId(knownSessionId) : null;
	const sessionStart = events.find((event) => event.kind === "session_start");
	const span = traceSpan(events);

	const shown =
		filter === "pending"
			? pending
			: filter === "decided"
				? approvals.filter((row) => row.status !== "pending")
				: approvals;

	return (
		<div className="agent-page">
			<div className="col">
				<section className="card sess" aria-label="Sessions">
					{knownSessionId ? (
						<div className="r on" data-testid="session-row">
							<Orb state={orbState} size={26} label={`Agent: ${stateLabel(stream.state)}`} />
							<div className="t">
								<b>Session {sessionName}</b>
								<span className="m">
									{sessionStart ? traceRow(sessionStart).detail : "streaming gateway"}
								</span>
							</div>
							<span className={`badge ${stream.connection === "error" ? "red" : "blue"}`}>
								{stream.connection === "error" ? "Reconnecting" : stateLabel(stream.state)}
							</span>
						</div>
					) : (
						<p className="muted">No session is attached.</p>
					)}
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
					{shown.map((row) => {
						const reduceOnly = row.intent.reduce_only === true;
						return (
							<AgentApprovalCard
								key={row.id}
								approval={row}
								approveDisabled={unavailable !== null || (armed && !reduceOnly)}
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
				</section>

				<AgentKeys initial={initialKeys} />
			</div>

			<div className="col">
				<section className="card trace" aria-label="Trace" data-testid="agent-trace">
					<div className="hd">
						<h3>Trace{sessionName ? ` \u00b7 ${sessionName}` : ""}</h3>
						<span>{events.length} steps</span>
					</div>
					{events.length === 0 && <p className="muted">No trace rows.</p>}
					{events.map((event, index) => {
						const row = traceRow(event);
						const [left, width] = lane(event, span).split(" ");
						const detail = row.detail.replace(/\s*\u00b7\s*\d+\s*ms$/, "");
						return (
							<div className={`wf${row.status === "wait" ? " wait" : ""}`} key={`${event.id}-${index}`}>
								<span className="n">{index + 1}</span>
								<span className="k" title={detail ? `${row.label} \u00b7 ${detail}` : row.label}>
									{row.label}
									{detail && <span className="m"> \u00b7 {detail}</span>}
								</span>
								<span className="lane">
									<i
										style={{
											left,
											width,
											background: laneColor(event, row.status),
											opacity: row.status === "wait" ? 0.5 : undefined,
											animationDelay: `${index * 90}ms`,
										}}
									/>
								</span>
								<span className="d">{durationText(event)}</span>
							</div>
						);
					})}
				</section>

				<section className={`card ks${armed ? " armed" : ""}`} aria-label="Kill switch">
					<span className="label">Kill switch</span>
					<div className="st2">
						<span className="lamp" />
						{armed ? "Armed · all agents stopped" : kill ? "Released" : "State unknown"}
					</div>
					<KillSwitchControl initial={killSwitch} initialError={killSwitchError} />
				</section>
			</div>

			<AgentSettings
				initialPermission={initialPermission}
				initialModels={initialModels}
				initialBuckets={initialBuckets}
				initialCapabilities={initialCapabilities}
				initialProviderKeys={initialProviderKeys}
			/>
		</div>
	);
}
