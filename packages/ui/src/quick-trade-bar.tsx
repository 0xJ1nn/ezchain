// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";
// The preset-driven quick-trade bar, shared by every trade surface.
//
// The bar owns its browser state (presets, the local side/amount mirror, the
// idempotency key, the submit result) and renders typed data. It performs no
// I/O itself: preview, submit and arm arrive as callbacks, and every formatter
// is injected, so a second renderer can host it with its own router and API.
// Presets stay browser-local; a preview is always explicit; a failed quote
// prints the API reason without inventing a price or a fill.

import { useEffect, useRef, useState } from "react";
import { Badge } from "./primitives";
import { CostSheet, type CostSheetView } from "./cost-sheet";
import styles from "./quick-trade.module.css";

export type QuickTradeSide = "buy" | "sell";

/** One quote as display data. The server computed every value. */
export interface QuickTradeQuote {
	side: QuickTradeSide;
	amountIn: string;
	amountOut: string;
	tokenOut: string;
	price: string;
	kind: string;
	route: string | null;
	sourceName: string;
	sourceObservedAt: string;
}

/** One paper order as the API returned it. */
export interface QuickTradeOrder {
	id: string;
	status: string;
	side: string;
	amountUsd: string;
	quoteKind?: string | null;
	filledAt?: string | null;
	createdAt: string;
}

export type QuickTradeResult =
	| { kind: "accepted"; order: QuickTradeOrder }
	| { kind: "rejected"; order: QuickTradeOrder; message: string }
	| { kind: "error"; code: string; message: string; retryable: boolean };

export interface QuickTradeReason {
	code: string;
	message: string;
}

export interface QuickTradeFormatters {
	amount: (value: string | null) => string;
	price: (value: string | null) => string;
	usd: (value: string | null) => string;
	quoteKind: (kind: string) => string;
	source: (name: string) => string;
	age: (iso: string, now?: number) => string;
}

type TicketState =
	| { kind: "idle" }
	| { kind: "submitting" }
	| { kind: "accepted"; order: QuickTradeOrder }
	| { kind: "rejected"; order: QuickTradeOrder; message: string }
	| { kind: "error"; code: string; message: string; retryable: boolean };

function newIdempotencyKey(): string {
	if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
		return crypto.randomUUID();
	}
	return `web-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

function sameAmount(a: string, b: string): boolean {
	const left = Number(a);
	const right = Number(b);
	return Number.isFinite(left) && Number.isFinite(right) && left === right;
}

const PRESET_STORAGE_KEY = "ezchain.quickTradePresets";
const DEFAULT_PRESETS = [50, 100, 250];
const MAX_PRESETS = 6;

function normalizePresets(value: unknown): number[] {
	if (!Array.isArray(value)) return DEFAULT_PRESETS;
	const values = value
		.map((entry) => Number(entry))
		.filter((entry) => Number.isFinite(entry) && entry > 0);
	return values.length > 0 ? Array.from(new Set(values)).slice(0, MAX_PRESETS) : DEFAULT_PRESETS;
}

function readPresets(): number[] {
	if (typeof window === "undefined") return DEFAULT_PRESETS;
	try {
		const raw = window.localStorage.getItem(PRESET_STORAGE_KEY);
		return raw ? normalizePresets(JSON.parse(raw)) : DEFAULT_PRESETS;
	} catch {
		return DEFAULT_PRESETS;
	}
}

function writePresets(values: number[]) {
	if (typeof window === "undefined") return;
	try {
		window.localStorage.setItem(PRESET_STORAGE_KEY, JSON.stringify(values));
	} catch {
		// Storage is best-effort; the current session still shows the preset.
	}
}

export function QuickTradeBar({
	symbol,
	side,
	amount,
	quote,
	quoteReason,
	now,
	format,
	costSheet,
	onPreview,
	onSubmit,
	onArmProtection,
}: {
	/** The token's display symbol, used only in the arm notice. */
	symbol: string;
	side: QuickTradeSide;
	amount: string;
	quote: QuickTradeQuote | null;
	quoteReason: QuickTradeReason | null;
	/** Server render time, so the client hydrates the same age text. */
	now: number;
	format: QuickTradeFormatters;
	/** The cost sheet for the matching quote, or null when it is not shown. */
	costSheet: CostSheetView | null;
	onPreview: (next: { side: QuickTradeSide; amount: string }) => void;
	onSubmit: (input: {
		side: QuickTradeSide;
		amount: string;
		idempotencyKey: string;
	}) => Promise<QuickTradeResult>;
	onArmProtection?: (input: { lossPct: string }) => Promise<{ label: string }>;
}) {
	const [localSide, setLocalSide] = useState<QuickTradeSide>(side);
	const [localAmount, setLocalAmount] = useState(amount);
	const [formError, setFormError] = useState<string | null>(null);
	const [state, setState] = useState<TicketState>({ kind: "idle" });
	const [idempotencyKey, setIdempotencyKey] = useState<string | null>(null);
	const [presets, setPresets] = useState<number[]>(DEFAULT_PRESETS);
	const [customMode, setCustomMode] = useState(false);
	const [protectOpen, setProtectOpen] = useState(false);
	const [protectPct, setProtectPct] = useState("8");
	const [protectBusy, setProtectBusy] = useState(false);
	const [protectNotice, setProtectNotice] = useState<{ tone: "ok" | "err"; text: string } | null>(null);
	const [protectArmed, setProtectArmed] = useState(false);
	const inputRef = useRef<HTMLInputElement | null>(null);

	useEffect(() => {
		setPresets(readPresets());
	}, []);

	// The server selection is the source of truth. Back/forward and shared links must
	// move the controls with the URL, not leave them matching a quote the page no longer
	// renders.
	useEffect(() => {
		setLocalSide(side);
		setLocalAmount(amount);
	}, [side, amount]);

	const quoteIdentity = quote
		? `${quote.side}|${quote.amountIn}|${quote.tokenOut}|${quote.sourceObservedAt}`
		: `no-quote|${side}|${amount}`;

	useEffect(() => {
		setIdempotencyKey(newIdempotencyKey());
		setState({ kind: "idle" });
		// A new quote is a new trade. Never carry an armed notice, an open protect form,
		// a validation error or the custom highlight across from the previous fill.
		setProtectOpen(false);
		setProtectArmed(false);
		setProtectNotice(null);
		setFormError(null);
		setCustomMode(false);
	}, [quoteIdentity]);

	const quoteUsd = quote?.side === "buy" ? quote.amountIn : amount;
	const matches = quote !== null && quote.side === localSide && sameAmount(localAmount, quoteUsd);

	function previewWith(nextSide: QuickTradeSide, nextAmount: string) {
		if (!/^\d+(\.\d{1,2})?$/.test(nextAmount.trim()) || Number(nextAmount) <= 0) {
			setFormError("Enter a positive USD amount with at most 2 decimals.");
			return;
		}
		setFormError(null);
		setCustomMode(false);
		const remembered = Number(nextAmount);
		if (!presets.includes(remembered)) {
			const next = [...presets, remembered].slice(-MAX_PRESETS);
			setPresets(next);
			writePresets(next);
		}
		onPreview({ side: nextSide, amount: nextAmount.trim() });
	}

	function choosePreset(value: number) {
		const text = String(value);
		setLocalAmount(text);
		setCustomMode(false);
		setFormError(null);
		previewWith(localSide, text);
	}

	function chooseSide(next: QuickTradeSide) {
		setLocalSide(next);
		setFormError(null);
		previewWith(next, localAmount);
	}

	async function confirm() {
		if (!quote || !matches || !idempotencyKey) return;
		setState({ kind: "submitting" });
		const result = await onSubmit({
			side: quote.side === "sell" ? "sell" : "buy",
			amount: localAmount,
			idempotencyKey,
		});
		setState(result);
	}

	const submitting = state.kind === "submitting";
	const accepted = state.kind === "accepted";
	const disabled = !quote || !matches || !idempotencyKey || submitting || accepted;
	const blockReason = quoteReason
		? `${quoteReason.code}: ${quoteReason.message}`
		: !quote
			? "No quote has been rendered yet. Preview a quote first."
			: !matches
				? `The quote on this page is for ${quote.side} ${format.usd(quoteUsd ?? amount)}. Preview at the current amount first.`
				: null;

	async function armProtection() {
		const lossPct = protectPct.trim();
		if (!/^\d+(\.\d{1,2})?$/.test(lossPct) || Number(lossPct) <= 0) {
			setProtectNotice({ tone: "err", text: "Enter a positive stop-loss percent." });
			return;
		}
		if (!onArmProtection) return;
		setProtectBusy(true);
		setProtectNotice(null);
		try {
			const arm = await onArmProtection({ lossPct });
			setProtectNotice({ tone: "ok", text: `Armed ${arm.label} for ${symbol}.` });
			setProtectArmed(true);
		} catch (error) {
			setProtectNotice({
				tone: "err",
				text: error instanceof Error ? error.message : "The arm could not be created.",
			});
		} finally {
			setProtectBusy(false);
		}
	}

	const showProtect = accepted && (state.kind === "accepted" ? state.order.side === "buy" : false);

	return (
		<div className="stack-sm" data-testid="quick-trade-bar">
			{/* Board ticket order: side, amount, quick-buy presets, quote, hold button. */}
			<div className="seg side block" role="group" aria-label="Quick trade side">
				{(["buy", "sell"] as QuickTradeSide[]).map((option) => (
					<button
						key={option}
						type="button"
						className={localSide === option ? (option === "buy" ? "on-buy" : "on-sell") : undefined}
						aria-pressed={localSide === option}
						onClick={() => chooseSide(option)}
					>
						{option === "buy" ? "Buy" : "Sell"}
					</button>
				))}
			</div>

			<form
				className="row"
				style={{ alignItems: "flex-end", gap: 8 }}
				onSubmit={(event) => {
					event.preventDefault();
					previewWith(localSide, localAmount);
				}}
			>
				<label className="field" style={{ flex: 1 }}>
					<span>Amount USD · PAPER</span>
					<input
						ref={inputRef}
						className="input mono"
						name="quick-trade-amount"
						type="text"
						inputMode="decimal"
						value={localAmount}
						onChange={(event) => {
							setLocalAmount(event.target.value);
							setFormError(null);
						}}
						aria-label="Quick trade amount in USD"
						autoComplete="off"
					/>
				</label>
				<button
					className="btn"
					type="submit"
					data-testid="quick-trade-preview"
					aria-label="Preview quick trade quote"
				>
					Preview
				</button>
			</form>

			{formError && <span className="small err">{formError}</span>}

			<div className={styles.lbl}>
				<span>Quick buy</span>
			</div>
			<div className="chips" role="group" aria-label="Quick trade presets">
				{presets.map((value) => (
					<button
						key={value}
						type="button"
						className={sameAmount(localAmount, String(value)) ? "on" : undefined}
						onClick={() => choosePreset(value)}
						aria-pressed={sameAmount(localAmount, String(value))}
						data-testid={`quick-trade-preset-${value}`}
					>
						{value}
					</button>
				))}
				<button
					type="button"
					className={customMode ? "on" : undefined}
					onClick={() => {
						setCustomMode(true);
						setTimeout(() => inputRef.current?.focus(), 0);
					}}
					aria-pressed={customMode}
					data-testid="quick-trade-preset-custom"
				>
					Custom
				</button>
			</div>

			<div className={`note${quoteReason ? " err" : ""}`}>
				{quoteReason ? (
					<>
						<Badge tone="err">{quoteReason.code}</Badge> {quoteReason.message}
					</>
				) : quote && matches ? (
					<span className="stack-sm">
						<span className="row">
							<span className="micro">{quote.side === "buy" ? "Expected out" : "Expected USD out"}</span>
							<span className="spacer" style={{ flex: 1 }} />
							<Badge tone="ghost">PAPER</Badge>
							<span className="mono">
								{quote.side === "buy"
									? `${format.amount(quote.amountOut)} ${quote.tokenOut}`
									: format.usd(quote.amountOut)}
							</span>
						</span>
						<span className="row">
							<span className="micro">Price</span>
							<span className="spacer" style={{ flex: 1 }} />
							<Badge tone="ghost">PAPER</Badge>
							<span className="mono">{format.price(quote.price)}</span>
						</span>
						<span className="row">
							<span className="micro">Route · source · age</span>
							<span className="spacer" style={{ flex: 1 }} />
							<Badge tone="warn">{format.quoteKind(quote.kind)}</Badge>
							<span className="mono small">
								{quote.route ?? "no route reported"} · {format.source(quote.sourceName)} ·{" "}
								{format.age(quote.sourceObservedAt, now)}
							</span>
						</span>
					</span>
				) : (
					<span>{blockReason}</span>
				)}
			</div>

			{quote && matches && costSheet && <CostSheet view={costSheet} />}

			<div className="row">
				<button
					className={`btn lg ${disabled ? "ghost" : "primary"}`}
					type="button"
					style={{ flex: 1 }}
					disabled={disabled}
					onClick={confirm}
					data-testid="quick-trade-submit"
					aria-label="Confirm paper order"
				>
					{submitting ? "Submitting…" : accepted ? "Order submitted" : "Confirm paper order"}
				</button>
				<Badge tone="ghost">PAPER</Badge>
			</div>

			<div className="small muted">
				{blockReason}
				{idempotencyKey && (
					<span className={`mono ${styles.idem}`}>idem {idempotencyKey.slice(0, 8)}…</span>
				)}
			</div>

			{state.kind === "accepted" && (
				<div className={`note ${styles.ticketResult}`}>
					<div className="row mb-8">
						<Badge tone="ok">PAPER FILL</Badge>
						<span className="mono">{state.order.id}</span>
						<Badge tone="ghost">{state.order.status}</Badge>
					</div>
					<div className="small">
						{state.order.side.toUpperCase()} {format.usd(state.order.amountUsd)} ·{" "}
						{state.order.quoteKind ? format.quoteKind(state.order.quoteKind) : "PAPER"} ·{" "}
						{state.order.filledAt
							? `filled ${state.order.filledAt}`
							: `created ${state.order.createdAt}`}
					</div>
					<div className="small muted mt-8">
						The API accepted this paper order. No funds moved and no transaction was signed.
					</div>
					{showProtect && onArmProtection && (
						<div className="row mt-8">
							<button
								className="btn"
								type="button"
								onClick={() => setProtectOpen((value) => !value)}
								data-testid="quick-trade-protect"
								aria-label="Protect this position"
							>
								Protect this position
							</button>
						</div>
					)}
				</div>
			)}

			{protectOpen && (
				<div className="stack-sm" data-testid="quick-trade-protect-form">
					<div className="row mb-8">
						<Badge tone="ghost">PAPER</Badge>
						<span className="micro">Protect this position · stop-loss percent preset</span>
					</div>
					<label className="field">
						<span>Loss (%)</span>
						<input
							className="input mono"
							type="text"
							value={protectPct}
							onChange={(event) => setProtectPct(event.target.value)}
							aria-label="Loss (%)"
							autoComplete="off"
						/>
					</label>
					<div className="row">
						<button
							className="btn primary"
							type="button"
							disabled={protectBusy}
							onClick={armProtection}
							data-testid="quick-trade-arm"
							aria-label="Arm protection"
						>
							{protectBusy ? "Arming…" : "Arm protection"}
						</button>
					</div>
					{protectNotice && (
						<div className={`note ${protectNotice.tone === "ok" ? "ok" : "err"} mb-12`} role="status">
							{protectNotice.text}
						</div>
					)}
					{protectArmed && (
						<div className="small muted">Armed confirmation recorded. Unknown triggers stay —, never 0.</div>
					)}
				</div>
			)}

			{state.kind === "rejected" && (
				<div className={`note err ${styles.ticketResult}`}>
					<div className="row mb-8">
						<Badge tone="err">ORDER_REJECTED</Badge>
						<span className="mono">{state.order.id}</span>
					</div>
					<div className="small">{state.message}</div>
					<div className="small muted mt-8">Nothing was filled. The API reason is printed unchanged.</div>
				</div>
			)}

			{state.kind === "error" && (
				<div className={`note err ${styles.ticketResult}`}>
					<div className="row mb-8">
						<Badge tone="err">{state.code}</Badge>
						{state.retryable && <Badge tone="warn">retryable</Badge>}
					</div>
					<div className="small">{state.message}</div>
					<div className="small muted mt-8">
						Nothing was filled. Retrying keeps the same idempotency key, so the API can deduplicate.
					</div>
				</div>
			)}
		</div>
	);
}
