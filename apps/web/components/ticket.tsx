"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui";
import type { PaperOrder, Quote, Reason, Side } from "@/lib/api";
import {
	ageLabelSpaced,
	formatAmount,
	formatUsd,
	formatUsdPrice,
	quoteKindLabel,
	sourceLabel,
} from "@/lib/live-format";
import {
	PRIORITY_OPTIONS,
	SLIPPAGE_OPTIONS,
	useTicketTradeSettings,
} from "@/lib/trading-prefs";
import { HoldButton } from "./trade/hold-button";
import styles from "./ticket.module.css";

const AMOUNT_PATTERN = /^\d+(\.\d{1,2})?$/;

function unknown(title: string) {
	return <b title={title}>—</b>;
}

/** The one ticket: presets, price settings, a quote and one held buy or sell key. */
export function Ticket({
	chain,
	tokenAddress,
	symbol,
	side,
	amount,
	quote,
	quoteReason,
	fill,
	ticketError,
	idem,
	submitting,
	canSend,
	onSide,
	onAmount,
	onConfirm,
}: {
	chain: string;
	tokenAddress: string;
	symbol: string;
	side: Side;
	amount: string;
	quote: Quote | null;
	quoteReason: Reason | null;
	fill: PaperOrder | null;
	ticketError: { code: string; message: string } | null;
	idem: string;
	submitting: boolean;
	canSend: boolean;
	onSide: (next: Side) => void;
	onAmount: (next: string) => void;
	onConfirm: () => void | Promise<void>;
}) {
	const { prefs, setSlippage, setPriority } = useTicketTradeSettings();
	const [amountText, setAmountText] = useState(() =>
		Number.isFinite(Number(amount)) ? Number(amount).toFixed(2) : amount,
	);
	// Auto profiles are a separate capability. Until one reaches the web read models,
	// the ticket prints an em dash with the reason instead of assuming an exit profile.
	const profileReason = "The API does not publish an auto profile for this coin, so no exit profile is assumed.";

	useEffect(() => {
		const n = Number(amount);
		setAmountText(Number.isFinite(n) ? n.toFixed(2) : amount);
	}, [amount]);

	function commitAmount() {
		const next = amountText.trim();
		if (AMOUNT_PATTERN.test(next) && Number(next) > 0) onAmount(next);
		else setAmountText(amount);
	}

	const blockReason = quoteReason
		? `${quoteReason.code}: ${quoteReason.message}`
		: !quote
			? "No quote is rendered yet. Nothing can be sent."
			: null;
	const holdLabel = `Hold to ${side} $${Number(amount).toFixed(2)} of ${symbol}`;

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
					onChange={(event) => setAmountText(event.target.value)}
					onBlur={() => {
						const next = amountText.trim();
						if (AMOUNT_PATTERN.test(next) && Number(next) > 0) {
							const formatted = Number(next).toFixed(2);
							setAmountText(formatted);
							onAmount(formatted);
						} else {
							setAmountText(Number(Number(amount)).toFixed(2));
						}
					}}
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
				</label>
				<label>
					<span>Priority fee</span>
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
				</label>
			</div>

			<div className={styles.quote} data-testid="ticket-quote">
				<div className={styles.kv}>
					<span>You get</span>
					{quote ? <b>≈ {formatAmount(quote.amount_out)} {symbol}</b> : unknown("No quote is available at this size.")}
				</div>
				<div className={styles.kv}>
					<span>Price</span>
					{quote ? <b>{formatUsdPrice(quote.price)}</b> : unknown("No quote is available at this size.")}
				</div>
				<div className={styles.kv}>
					<span>Price impact</span>
					{quote?.price_impact_pct ? (
						<b>{quote.price_impact_pct}%</b>
					) : (
						unknown("The venue did not report a price impact")
					)}
				</div>
				<div className={styles.kv}>
					<span>Simulated fee</span>
					{quote ? <b>{formatUsd(quote.fee_usd)}</b> : unknown("No quote is available at this size.")}
				</div>
				<div className={styles.kv}>
					<span>Quote</span>
					{quote ? (
						<b title={`${sourceLabel(quote.source.name)} · ${ageLabelSpaced(quote.source.observed_at)} ago`}>
							{sourceLabel(quote.source.name)} · {ageLabelSpaced(quote.source.observed_at)} ago
						</b>
					) : (
						unknown(quoteReason ? `${quoteReason.code}: ${quoteReason.message}` : "No quote was requested")
					)}
				</div>
			</div>

			<div className={styles.prof} data-testid="ticket-profile">
				<svg className={styles.spark} aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8L12 3Z"/><path d="M19 15l.8 2.2 2.2.8-2.2.8L19 21l-.8-2.2-2.2-.8 2.2-.8.8-2.2Z"/></svg>
				<span>Profile: <b title={profileReason}>—</b> · exits: <b title={profileReason}>—</b></span>
			</div>

			<HoldButton
				label={holdLabel}
				className={styles.holdKey}
				side={side}
				disabled={!canSend || submitting}
				onConfirm={onConfirm}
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
