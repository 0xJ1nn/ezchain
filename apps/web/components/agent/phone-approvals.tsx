// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useEffect, useRef, useState } from "react";

import { ConfirmButton } from "@/components/confirm/confirm-button";
import { Orb } from "@/components/brand/orb";
import { WarningList } from "@/components/warning";
import {
	approveApproval,
	getPendingApprovals,
	PHONE_APPROVALS_EVENT,
	rejectApproval,
	type Approval,
} from "@/lib/approvals-api";
import { getKillSwitch, setKillSwitch, type KillSwitchState } from "@/lib/paper-api";

/** A whole m:ss left before the server's expiry, or null when the server sent none. */
function countdown(expiresAt: string | null | undefined, now: number | null): string | null {
	if (!expiresAt || now === null) return null;
	const end = Date.parse(expiresAt);
	if (Number.isNaN(end)) return null;
	const left = Math.max(0, Math.floor((end - now) / 1000));
	return `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
}

/**
 * The phone's approval surface: the pending queue and the kill switch in one sheet,
 * reached from the top bar's agent control (one tap from any bottom-nav page), with
 * the first approval opened so approve or reject is the second tap.
 *
 * It reads the same server routes as the desktop panel and writes only through the
 * approval decision and the kill switch. Every control is at least 44 px.
 */
export function PhoneApprovals() {
	const [open, setOpen] = useState(false);
	const [rows, setRows] = useState<Approval[] | null>(null);
	const [error, setError] = useState<{ code: string; message: string } | null>(null);
	const [selectedId, setSelectedId] = useState<string | null>(null);
	const [kill, setKill] = useState<KillSwitchState | null>(null);
	const [killReason, setKillReason] = useState("");
	const [arming, setArming] = useState(false);
	const [busy, setBusy] = useState(false);
	const [rejecting, setRejecting] = useState(false);
	const [rejectNote, setRejectNote] = useState("");
	const [announcement, setAnnouncement] = useState("");
	const [now, setNow] = useState<number | null>(null);
	const sheet = useRef<HTMLElement | null>(null);
	const returnFocus = useRef<HTMLElement | null>(null);

	useEffect(() => {
		function onOpen() {
			returnFocus.current = document.activeElement as HTMLElement | null;
			setOpen(true);
		}
		window.addEventListener(PHONE_APPROVALS_EVENT, onOpen);
		return () => window.removeEventListener(PHONE_APPROVALS_EVENT, onOpen);
	}, []);

	useEffect(() => {
		if (!open) return;
		sheet.current?.focus();
		setNow(Date.now());
		const timer = window.setInterval(() => setNow(Date.now()), 1000);
		function onKey(event: KeyboardEvent) {
			if (event.key !== "Escape") return;
			event.preventDefault();
			close();
		}
		document.addEventListener("keydown", onKey);
		return () => {
			document.removeEventListener("keydown", onKey);
			window.clearInterval(timer);
		};
		// close is stable enough for this listener; it only touches state setters.
		// eslint-disable-next-line react-hooks/exhaustive-deps
	}, [open]);

	useEffect(() => {
		if (!open) return;
		let cancelled = false;
		setRows(null);
		setError(null);
		void getPendingApprovals().then((result) => {
			if (cancelled) return;
			if (result.ok) {
				setRows(result.data);
				setSelectedId(result.data[0]?.id ?? null);
			} else {
				setError(result.error);
			}
		});
		void getKillSwitch().then((result) => {
			if (!cancelled && result.ok) setKill(result.data);
		});
		return () => {
			cancelled = true;
		};
	}, [open]);

	function close() {
		setOpen(false);
		setSelectedId(null);
		setRejecting(false);
		setRejectNote("");
		setArming(false);
		returnFocus.current?.focus();
	}

	function replace(next: Approval) {
		setRows((current) => (current ?? []).map((row) => (row.id === next.id ? next : row)));
	}

	async function approve(row: Approval) {
		if (busy) return;
		setBusy(true);
		setAnnouncement("Approving the stored order…");
		const result = await approveApproval(row.id);
		setBusy(false);
		if (result.ok) {
			replace(result.data);
			setAnnouncement(
				result.data.status === "executed"
					? "Approved and executed by the server."
					: `Approved. The server reports ${result.data.status}.`,
			);
		} else {
			setAnnouncement(`${result.error.code}: ${result.error.message}`);
		}
	}

	async function reject(row: Approval) {
		const note = rejectNote.trim();
		if (!note || busy) return;
		setBusy(true);
		const result = await rejectApproval(row.id, note);
		setBusy(false);
		if (result.ok) {
			replace(result.data);
			setRejecting(false);
			setRejectNote("");
			setAnnouncement("Rejected with your reason.");
		} else {
			setAnnouncement(`${result.error.code}: ${result.error.message}`);
		}
	}

	async function toggleKill() {
		if (busy) return;
		const next = kill?.active !== true;
		if (next && !killReason.trim()) {
			setAnnouncement("A reason is required to arm the kill switch.");
			return;
		}
		setBusy(true);
		try {
			const updated = await setKillSwitch(next, killReason.trim() || null);
			setKill(updated);
			setKillReason("");
			setArming(false);
			setAnnouncement(updated.active ? "Kill switch armed. Every agent stops." : "Kill switch released.");
		} catch (caught) {
			const code = (caught as { code?: unknown })?.code;
			setAnnouncement(
				`${typeof code === "string" ? code : "WEB_ERROR"}: ${
					caught instanceof Error ? caught.message : "the switch request failed"
				}`,
			);
		} finally {
			setBusy(false);
		}
	}

	const selected = rows?.find((row) => row.id === selectedId) ?? null;
	const waiting = rows?.filter((row) => row.status === "pending").length ?? 0;

	// Mounted only while open: a closed sheet leaves no dialog or write control in the
	// document for a keyboard or screen reader to wander into.
	if (!open) return null;

	return (
			<div className="phone-agent" data-testid="phone-approvals">
			<div className="phone-agent-scrim" onClick={close} aria-hidden="true" />
			<section
				ref={sheet}
				tabIndex={-1}
				role="dialog"
				aria-modal="true"
				aria-label="Approvals and kill switch"
				className="phone-agent-sheet"
			>
				<header className="phone-agent-hd">
					{selected ? (
						<button type="button" className="btn ghost phone-target" onClick={() => setSelectedId(null)}>
							Back
						</button>
					) : (
						<Orb state="approval" size={26} label="Approvals waiting" />
					)}
					<h2>{selected ? "Approve" : "Approvals"}</h2>
					<span className="badge amber">{selected ? selected.intent.side.toUpperCase() : `${waiting} waiting`}</span>
					<button type="button" className="btn ghost phone-target" onClick={close} aria-label="Close approvals">
						Close
					</button>
				</header>

				<div className="phone-agent-kill">
					<div>
						<b>Kill switch</b>
						<span className="small muted">
							{kill ? (kill.active ? "ARMED · all agents stopped" : "Released") : "State unknown"}
						</span>
					</div>
					{arming ? (
						<div className="phone-agent-kill-form">
							<label className="field">
								<span>Why arm it?</span>
								<input
									className="input"
									value={killReason}
									onChange={(event) => setKillReason(event.target.value)}
									maxLength={200}
									autoFocus
								/>
							</label>
							<button type="button" className="btn danger phone-target" onClick={toggleKill} disabled={busy}>
								Arm now
							</button>
							<button type="button" className="btn ghost phone-target" onClick={() => setArming(false)}>
								Keep it released
							</button>
						</div>
					) : (
						<button
							type="button"
							className={`btn phone-target ${kill?.active ? "primary" : "danger"}`}
							onClick={() => (kill?.active ? toggleKill() : setArming(true))}
							disabled={busy}
						>
							{kill?.active ? "Release" : "Arm"}
						</button>
					)}
				</div>

				<div className="phone-agent-body">
					{error && (
						<div className="note err" role="alert">
							{error.code}: {error.message}
						</div>
					)}
					{rows === null && !error && <div className="small muted">Reading the queue…</div>}
					{rows !== null && rows.length === 0 && (
						<div className="small muted">Nothing is waiting for you.</div>
					)}

					{selected ? (
						<div className="phone-agent-card" data-testid="phone-approval">
							<div className="between">
								<b>
									{selected.intent.side === "buy" ? "Buy" : "Sell"} ${selected.intent.amount_usd}
								</b>
								<span className="mono small">
									{countdown(selected.expires_at, now) ?? "no expiry reported"}
								</span>
							</div>
							<div className="small muted mono">
								{selected.intent.chain} · {selected.intent.token_address}
							</div>
							{selected.risk_decision.reasons.length > 0 && (
								<div data-testid="phone-approval-reasons">
									<WarningList reasons={selected.risk_decision.reasons} />
								</div>
							)}
							{selected.risk_decision.warnings.length > 0 && (
								<div data-testid="phone-approval-warnings">
									<WarningList reasons={selected.risk_decision.warnings} />
								</div>
							)}
							<ConfirmButton
								label={`Hold to approve ${selected.intent.side}`}
								variant="agent"
								size="lg"
								block
								testId="phone-approval-confirm"
								disabled={busy || selected.next_action !== "approve_or_reject"}
								onConfirm={() => approve(selected)}
							/>
							{rejecting ? (
								<div className="stack-sm">
									<label className="field">
										<span>Why reject this order?</span>
										<textarea
											className="input"
											value={rejectNote}
											onChange={(event) => setRejectNote(event.target.value)}
											maxLength={1000}
											autoFocus
										/>
									</label>
									<div className="row">
										<button type="button" className="btn" onClick={() => setRejecting(false)}>
											Cancel
										</button>
										<button
											type="button"
											className="btn danger phone-target"
											onClick={() => reject(selected)}
											disabled={!rejectNote.trim() || busy}
										>
											Reject order
										</button>
									</div>
								</div>
							) : (
								<button
									type="button"
									className="btn phone-target"
									onClick={() => setRejecting(true)}
									disabled={busy || selected.next_action !== "approve_or_reject"}
								>
									Reject
								</button>
							)}
						</div>
					) : (
						rows?.map((row) => (
							<button
								key={row.id}
								type="button"
								className="phone-agent-row"
								onClick={() => setSelectedId(row.id)}
								data-testid={`phone-approval-row-${row.id}`}
							>
								<Orb state="approval" size={26} label="Approval waiting" />
								<span className="grow">
									<b>
										{row.intent.side === "buy" ? "Buy" : "Sell"} ${row.intent.amount_usd}
									</b>
									<span className="small muted">
										{row.intent.chain} · {row.risk_decision.warnings.length} warning
										{row.risk_decision.warnings.length === 1 ? "" : "s"}
									</span>
								</span>
								<span className="mono small">{countdown(row.expires_at, now) ?? "—"}</span>
							</button>
						))
					)}
				</div>

				<p className="sr-only" role="status" aria-live="polite" data-testid="phone-announcement">
					{announcement}
				</p>
			</section>
		</div>
	);
}
