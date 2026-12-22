// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui";
import { ValueProvenance, type ProvenanceMode } from "@/components/value-provenance";
import type { PaperOrder, Quote, Reason, SellShare, Side } from "@/lib/api";
import {
	formatAmount,
	formatRatioPercent,
	formatUsd,
	formatUsdPrice,
	quoteKindLabel,
} from "@/lib/live-format";
import {
	PRIORITY_OPTIONS,
	SLIPPAGE_OPTIONS,
	defaultExitsLabel,
	useTicketTradeSettings,
} from "@/lib/trading-prefs";
import { ConfirmButton } from "./confirm/confirm-button";
import { WarningList, type WarningReason } from "./warning";
import styles from "./ticket.module.css";

const SELL_SHARES: readonly SellShare[] = ["25", "50", "75", "100", "initials"];
const AMOUNT_PATTERN = /^\d+(\.\d{1,2})?$/;

function selectedLabel(
	options: readonly { value: string; label: string; ticketLabel?: string }[],
	value: string,
): string {
	const option = options.find((o) => o.value === value);
	return option?.ticketLabel ?? option?.label ?? value;
}

function unknown(title: string) {
	return <b title={title}>—</b>;
}

/** The one ticket: presets, price settings, a quote and one held buy or sell key. */
export function Ticket({
	symbol,
	side,
	amount,
	quote,
	quoteReason,
	fill,
	ticketError,
	submitting,
	canSend,
	mode,
	warnings = [],
	onSide,
	onAmount,
	onConfirm,
}: {
	symbol: string;
	side: Side;
	amount: string;
	quote: Quote | null;
	quoteReason: Reason | null;
	fill: PaperOrder | null;
	ticketError: { code: string; message: string } | null;
	submitting: boolean;
	canSend: boolean;
	/** The data mode of the quote this ticket shows; never assumed live. */
	mode: ProvenanceMode;
	/** The server's choice findings for this size. They never widen what is sent. */
	warnings?: readonly WarningReason[];
	onSide: (next: Side) => void;
	onAmount: (next: string) => void;
	onConfirm: (amountUsd?: string, share?: SellShare) => void | Promise<void>;
}) {
	const { prefs, setSlippage, setPriority } = useTicketTradeSettings();
	// A sell can name a part of the position. The server sizes it from what is held, so
	// the quote on screen, which is for a dollar amount, does not describe it.
	const [share, setShare] = useState<SellShare | null>(null);
	const [amountText, setAmountText] = useState(() =>
		Number.isFinite(Number(amount)) ? Number(amount).toFixed(2) : amount,
	);
	// Auto profiles are a separate capability. Until one reaches the web read models,
	// the ticket prints an em dash with the reason instead of assuming an exit profile.
	const profileReason = "The API does not publish an auto profile for this coin, so no exit profile is assumed.";
	const exitsReason = {
		smart: "Smart picks the exit profile per coin.",
		standard: "Standard exits are the default.",
		none: "No default exits are set.",
	}[prefs.defaultExits];

	useEffect(() => {
		const n = Number(amount);
		setAmountText(Number.isFinite(n) ? n.toFixed(2) : amount);
	}, [amount]);

	// Changing the side or the dollar size drops the share, so a hold sends what it names.
	useEffect(() => setShare(null), [side, amount]);

	function readField(): string | null {
		const next = amountText.trim();
		if (!AMOUNT_PATTERN.test(next) || !(Number(next) > 0)) return null;
		const formatted = Number(next).toFixed(2);
		setAmountText(formatted);
		return formatted;
	}

	function commitAmount() {
		const formatted = readField();
		if (formatted !== null) onAmount(formatted);
		else setAmountText(Number(Number(amount)).toFixed(2));
	}

	// A hold's pointerdown is prevented so the key keeps focus and the field never
	// blurs. A hold may only send the size the server checked: if the field holds a
	// different number than the committed amount, this hold commits it instead (the
	// preview re-runs for the new size, with its warnings) and sends nothing, so the
	// person holds again against findings that describe what will be sent.
	async function holdConfirm() {
		if (share !== null) {
			await onConfirm(undefined, share);
			return;
		}
		const formatted = readField();
		if (formatted === null) {
			setAmountText(Number(Number(amount)).toFixed(2));
			await onConfirm(amount);
			return;
		}
		if (Number(formatted) !== Number(amount)) {
			onAmount(formatted);
			return;
		}
		await onConfirm(amount);
	}

	const blockReason = share !== null ? null : quoteReason
		? `${quoteReason.code}: ${quoteReason.message}`
		: !quote
			? "No quote is rendered yet. Nothing can be sent."
			: null;
	const holdLabel =
		share === null
			? `Hold to ${side} $${Number(amount).toFixed(2)} of ${symbol}`
			: share === "initials"
				? `Hold to sell your initials from ${symbol}`
				: `Hold to sell ${share}% of your ${symbol}`;
	const shareReason = "The server sizes and prices this sell from your position when you send it.";
	const priced = share === null ? quote : null;
	const unpriced = share === null ? "No quote is available at this size." : shareReason;
	// The server checked the committed size. While the field holds a different number,
	// its findings do not describe what the hold would send, so they are not shown.
	const shownWarnings = Number(amountText) === Number(amount) ? warnings : [];
	const slippageLabel = selectedLabel(SLIPPAGE_OPTIONS, prefs.slippage);
	const priorityLabel = selectedLabel(PRIORITY_OPTIONS, prefs.priority);

	return (
		<div className={`layer-2 ${styles.ticket}`} data-testid="trade-ticket">
			<div className={`${styles.seg} ${styles.side}`} role="group" aria-label="Ticket side">
				{(["buy", "sell"] as Side[]).map((option) => (
					<button
						key={option}
						type="button"
						className={side === option ? (option === "buy" ? styles.onBuy : styles.onSell) : undefined}
						aria-pressed={side === option}
						data-testid={`trade-side-${option}`}
						onClick={() => onSide(option)}
					>
						{option === "buy" ? "Buy" : "Sell"}
						<span className={styles.kbd} aria-hidden="true">{option === "buy" ? "B" : "S"}</span>
					</button>
				))}
			</div>

			<div className={styles.seg} role="group" aria-label="Order type">
				<button type="button" className={styles.on} aria-pressed="true">Market</button>
				<button type="button" disabled title="Limit orders are not available in this build">Limit</button>
				<button type="button" disabled title="Stop orders are not available in this build">Stop</button>
			</div>

			<label className={styles.field}>
				<input
					aria-label="Amount in USD"
					data-testid="ticket-amount"
					inputMode="decimal"
					value={amountText}
					onChange={(event) => {
						setShare(null);
						setAmountText(event.target.value);
					}}
					onBlur={commitAmount}
					onKeyDown={(event) => {
						if (event.key === "Enter") {
							event.preventDefault();
							(event.target as HTMLInputElement).blur();
						}
					}}
				/>
				<span className={styles.unit}>USD</span>
			</label>

			<div className={styles.lbl} data-testid="quick-buy-label">
				<span>Quick buy</span>
				<Link href="/settings/trading">Edit</Link>
			</div>
			<div className={styles.chips} role="group" aria-label="Quick buy amounts">
				{prefs.presets.map((value) => (
					<button
						key={value}
						type="button"
						className={Number(amount) === value ? styles.on : undefined}
						aria-pressed={Number(amount) === value}
						data-testid={`ticket-preset-${value}`}
						onClick={() => onAmount(String(value))}
					>
						${value}
					</button>
				))}
			</div>

			{side === "sell" && (
				<>
					<div className={styles.lbl}>
						<span>Sell part of the position</span>
					</div>
					<div className={styles.chips} role="group" aria-label="Sell part of the position">
						{SELL_SHARES.map((value) => (
							<button
								key={value}
								type="button"
								className={share === value ? styles.on : undefined}
								aria-pressed={share === value}
								data-testid={`ticket-share-${value}`}
								title={value === "initials" ? "Sell just enough to take out what the position cost" : undefined}
								onClick={() => setShare(share === value ? null : value)}
							>
								{value === "initials" ? "Initials" : `${value}%`}
							</button>
						))}
					</div>
				</>
			)}

			<div className={styles.lbl}>
				<span>Pay with</span>
			</div>
			<div className={styles.payw} data-testid="ticket-pay-with">
				<button type="button" className={styles.paybtn} aria-label="Pay with Paper wallet">
					<span className="mode paper">
						<span className="dot" />
						PAPER
					</span>
					<span>Paper wallet</span>
					<svg className={styles.chev} aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="m6 9 6 6 6-6"/></svg>
				</button>
			</div>

			<div className={styles.tset}>
				<label>
					<span>Slippage</span>
					<b className={styles.selValue}>
						<span aria-hidden="true">{slippageLabel}</span>
						<select
							aria-label="Slippage"
							data-testid="ticket-slippage"
							value={prefs.slippage}
							onChange={(event) => setSlippage(event.target.value as typeof prefs.slippage)}
						>
							{SLIPPAGE_OPTIONS.map((option) => (
								<option key={option.value} value={option.value}>{("ticketLabel" in option ? option.ticketLabel : option.label)}</option>
							))}
						</select>
						<svg className={styles.selChev} aria-hidden="true" viewBox="0 0 512 512" fill="currentColor"><path fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="48" d="M112 184l144 144 144-144"/></svg>
					</b>
				</label>
				<label>
					<span>Priority fee</span>
					<b className={styles.selValue}>
						<span aria-hidden="true">{priorityLabel}</span>
						<select
							aria-label="Priority fee"
							data-testid="ticket-priority"
							value={prefs.priority}
							onChange={(event) => setPriority(event.target.value as typeof prefs.priority)}
						>
							{PRIORITY_OPTIONS.map((option) => (
								<option key={option.value} value={option.value}>{("ticketLabel" in option ? option.ticketLabel : option.label)}</option>
							))}
						</select>
						<svg className={styles.selChev} aria-hidden="true" viewBox="0 0 512 512" fill="currentColor"><path fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="48" d="M112 184l144 144 144-144"/></svg>
					</b>
				</label>
			</div>

			<div className={styles.quote} data-testid="ticket-quote">
				<div className={styles.kv}>
					<span>You get</span>
					{priced ? (
						<b>≈ {side === "sell" ? formatUsd(priced.amount_out) : `${formatAmount(priced.amount_out)} ${symbol}`}</b>
					) : (
						unknown(unpriced)
					)}
				</div>
				<div className={styles.kv}>
					<span>Price</span>
					{quote ? <b>{formatUsdPrice(quote.price)}</b> : unknown("No quote is available at this size.")}
				</div>
				<div className={styles.kv}>
					<span>Price impact</span>
					{priced?.price_impact_pct ? (
						<b>{formatRatioPercent(priced.price_impact_pct)}</b>
					) : (
						unknown(share === null ? "The venue did not report a price impact" : shareReason)
					)}
				</div>
				<div className={styles.kv}>
					<span>Simulated fee</span>
					{priced ? <b>{formatUsd(priced.fee_usd)}</b> : unknown(unpriced)}
				</div>
				<div className={styles.kv}>
					<span>Quote</span>
					{quote ? (
						<ValueProvenance
							mode={mode}
							source={quote.source.name}
							observedAt={quote.source.observed_at}
						/>
					) : (
						unknown(quoteReason ? `${quoteReason.code}: ${quoteReason.message}` : "No quote was requested")
					)}
				</div>
			</div>

			<div className={styles.prof} data-testid="ticket-profile">
				<svg className={styles.spark} width="14" height="14" aria-hidden="true" viewBox="0 0 512 512" fill="currentColor">
					<path d="M259.92 262.91L216.4 149.77a9 9 0 00-16.8 0l-43.52 113.14a9 9 0 01-5.17 5.17L37.77 311.6a9 9 0 000 16.8l113.14 43.52a9 9 0 015.17 5.17l43.52 113.14a9 9 0 0016.8 0l43.52-113.14a9 9 0 015.17-5.17l113.14-43.52a9 9 0 000-16.8l-113.14-43.52a9 9 0 01-5.17-5.17zM108 68L88 16 68 68 16 88l52 20 20 52 20-52 52-20-52-20zM426.67 117.33L400 48l-26.67 69.33L304 144l69.33 26.67L400 240l26.67-69.33L496 144l-69.33-26.67z" fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="32" />
				</svg>
				<span>Profile: <b title={profileReason}>—</b> · exits: <b title={exitsReason}>{defaultExitsLabel(prefs.defaultExits)}</b></span>
			</div>

			{shownWarnings.length > 0 && (
				<div data-testid="ticket-warnings">
					<WarningList reasons={[...shownWarnings]} />
				</div>
			)}

			<ConfirmButton
				label={holdLabel}
				className={styles.holdKey}
				side={side}
				disabled={(share === null ? !canSend : fill !== null) || submitting}
				onConfirm={holdConfirm}
			/>

			<div className={styles.foot}>
				<span className="mode paper">
					<span className="dot" />
					PAPER
				</span>
				Paper-filled at the live mark. Slippage and priority fee apply in real mode.
			</div>

			{blockReason && <div className="note err">{blockReason}</div>}
			{submitting && <div className="small muted">Sending the paper order…</div>}

			{ticketError && (
				<div className="note err" data-testid="trade-ticket-error" role="status">
					<Badge tone="err">{ticketError.code}</Badge>{" "}
					<span className="small">{ticketError.message}</span>
					<div className="small muted mt-8">Nothing was filled. Retrying keeps the same idempotency key.</div>
				</div>
			)}

			{fill && (
				<div className="note ok" data-testid="fill-stamp" role="status">
					<div className="row mb-8">
						<Badge tone="ok">PAPER FILL</Badge>
						<span className="mono">{fill.id}</span>
						<Badge tone="ghost">{fill.status}</Badge>
					</div>
					<div className="small">
						Paper-filled at the mark · {fill.side.toUpperCase()} {formatUsd(fill.amount_usd)} ·{" "}
						{fill.quote_kind ? quoteKindLabel(fill.quote_kind) : "PAPER"} ·{" "}
						{fill.filled_at ? `filled ${fill.filled_at}` : `created ${fill.created_at}`}
					</div>
					<div className="small muted mt-8">
						The API accepted this paper order. No funds moved and no transaction was signed.
					</div>
				</div>
			)}


		</div>
	);
}
