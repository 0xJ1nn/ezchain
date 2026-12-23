// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { AgentPinDialog } from "@/components/agent-pin-dialog";
import { ConfirmButton } from "@/components/confirm/confirm-button";
import { Badge } from "@/components/ui";
import type { Side } from "@/lib/api";
import { formatAmount, formatUsd, formatUsdPrice } from "@/lib/live-format";
import {
	LiveOrderError,
	placeLiveOrder,
	provesNothingSent,
	readLiveExecution,
	requestLiveQuote,
	type LiveExecution,
	type LiveQuote,
	type LiveTrade,
} from "@/lib/live-book";

type Failure = { code: string; message: string };

const POLL_MS = 4_000;

function asFailure(error: unknown): Failure {
	return error instanceof LiveOrderError
		? { code: error.code, message: error.message }
		: { code: "API_UNREACHABLE", message: "The request got no answer." };
}

/** Prices real money, shows what will be signed for, and sends only what was held for. */
export function LiveTicket({
	chain,
	tokenAddress,
	symbol,
	side,
	amount,
	onSide,
	onAmount,
}: {
	chain: string;
	tokenAddress: string;
	symbol: string;
	side: Side;
	amount: string;
	onSide: (next: Side) => void;
	onAmount: (next: string) => void;
}) {
	const [amountText, setAmountText] = useState(amount);
	const [quote, setQuote] = useState<LiveQuote | null>(null);
	const [secondsLeft, setSecondsLeft] = useState(0);
	const [busy, setBusy] = useState(false);
	const [failure, setFailure] = useState<Failure | null>(null);
	const [execution, setExecution] = useState<LiveExecution | null>(null);
	const [askingPin, setAskingPin] = useState(false);
	// One key per confirmed quote. A lost answer is looked up by this key, never re-sent.
	const orderKey = useRef("");

	// A new side, size or token is a different trade: the old quote cannot confirm it.
	useEffect(() => {
		setAmountText(amount);
		setQuote(null);
		setFailure(null);
		setAskingPin(false);
	}, [amount, side, chain, tokenAddress]);

	useEffect(() => {
		if (!quote) return;
		const tick = () => {
			const left = Math.ceil((Date.parse(quote.expires_at) - Date.now()) / 1000);
			setSecondsLeft(Math.max(0, left));
			if (!(left > 0)) {
				setQuote(null);
				setAskingPin(false);
				setFailure({ code: "QUOTE_EXPIRED", message: "The price is too old to confirm. Get a new one." });
			}
		};
		tick();
		const timer = window.setInterval(tick, 1_000);
		return () => window.clearInterval(timer);
	}, [quote]);

	const waiting = execution?.status === "pending" || execution?.status === "unknown";
	const orderId = execution?.order_id;
	const check = useCallback(async () => {
		if (!orderId) return;
		try {
			setExecution(await readLiveExecution(orderId));
		} catch {
			// The last known state stays on screen; the next check asks again.
		}
	}, [orderId]);
	useEffect(() => {
		if (!waiting) return;
		const timer = window.setInterval(() => void check(), POLL_MS);
		return () => window.clearInterval(timer);
	}, [waiting, check]);

	const trade: LiveTrade = {
		chain,
		token_address: tokenAddress,
		side,
		...(side === "buy" ? { amount_usd: amount } : {}),
	};
	const committed = side === "sell" || Number(amountText) === Number(amount);

	async function price() {
		setBusy(true);
		setFailure(null);
		setExecution(null);
		try {
			orderKey.current = crypto.randomUUID();
			setQuote(await requestLiveQuote(trade));
		} catch (error) {
			setQuote(null);
			setFailure(asFailure(error));
		} finally {
			setBusy(false);
		}
	}

	async function send(pin?: string): Promise<Failure | null> {
		if (!quote || busy) return null;
		setBusy(true);
		setFailure(null);
		try {
			const result = await placeLiveOrder(trade, quote.confirm_token, orderKey.current, pin);
			setAskingPin(false);
			setQuote(null);
			setExecution(result);
			return null;
		} catch (error) {
			const typed = asFailure(error);
			if (typed.code === "PERMISSION_PIN_REQUIRED" && !pin) {
				setAskingPin(true);
				return null;
			}
			if (typed.code.startsWith("PERMISSION_PIN_")) return typed;
			setAskingPin(false);
			setQuote(null);
			// An order whose fate is open is looked up by its key, never offered again.
			if (provesNothingSent(error)) setFailure(typed);
			else {
				setExecution({
					order_id: `order:${orderKey.current}`,
					mode: "live",
					status: "unknown",
					transaction_hash: null,
					reason: null,
				});
			}
			return null;
		} finally {
			setBusy(false);
		}
	}

	function commitAmount() {
		const next = amountText.trim();
		if (/^\d+(\.\d{1,2})?$/.test(next) && Number(next) > 0) {
			if (Number(next) !== Number(amount)) onAmount(next);
		} else setAmountText(amount);
	}

	const rows: [string, string][] = quote
		? [
				["You pay", side === "buy" ? formatUsd(quote.amount_in) : `${formatAmount(quote.amount_in)} ${symbol}`],
				["You get about", side === "buy" ? `${formatAmount(quote.amount_out)} ${symbol}` : formatUsd(quote.amount_out)],
				["You get at least", side === "buy" ? `${formatAmount(quote.min_amount_out)} ${symbol}` : formatUsd(quote.min_amount_out)],
				["Price", formatUsdPrice(quote.price_usd)],
				["Network fee", quote.network_fee_usd === null ? "—" : formatUsdPrice(quote.network_fee_usd)],
				["Priority fee, at most", `${formatAmount(String(quote.max_priority_fee_lamports))} lamports`],
				["Price holds for", `${secondsLeft} s`],
			]
		: [];

	return (
		<div className="stack-sm" data-testid="live-ticket">
			<p className="note warn">
				<Badge tone="err">LIVE</Badge> This spends real money from your trading wallet.
			</p>
			<div className="seg side block" role="group" aria-label="Live ticket side">
				{(["buy", "sell"] as Side[]).map((option) => (
					<button
						key={option}
						type="button"
						className={side === option ? `on-${option}` : undefined}
						aria-pressed={side === option}
						disabled={busy || waiting}
						onClick={() => onSide(option)}
					>
						{option === "buy" ? "Buy" : "Sell"}
					</button>
				))}
			</div>

			{side === "buy" ? (
				<label className="field">
					<span>Amount in USD</span>
					<input
						className="input mono"
						inputMode="decimal"
						value={amountText}
						disabled={busy || waiting}
						onChange={(event) => setAmountText(event.target.value)}
						onBlur={commitAmount}
						onKeyDown={(event) => event.key === "Enter" && commitAmount()}
					/>
				</label>
			) : (
				<p className="small muted">A live sell closes your whole {symbol} position.</p>
			)}

			{quote && committed ? (
				<div className="stack-sm" data-testid="live-confirm">
					{rows.map(([name, value]) => (
						<div className="row small" key={name} style={{ justifyContent: "space-between" }}>
							<span className="muted">{name}</span>
							<span className="mono">{value}</span>
						</div>
					))}
					{quote.warnings?.map((warning) => (
						<p className="note warn small" key={warning.code} data-testid="live-warning">
							{warning.message}
						</p>
					))}
					<ConfirmButton
						label={side === "buy" ? `Hold to buy ${symbol} with real money` : `Hold to sell all ${symbol}`}
						side={side}
						size="lg"
						disabled={busy}
						testId="hold-live-order"
						onConfirm={async () => {
							await send();
						}}
					/>
				</div>
			) : (
				<button
					type="button"
					className="btn lg"
					data-testid="live-quote"
					disabled={busy || waiting || !committed}
					onClick={() => void price()}
				>
					{busy ? "Working…" : "Get a live price"}
				</button>
			)}

			{failure && (
				<p className="note err" role="alert">
					{failure.code}: {failure.message}
				</p>
			)}
			{execution && (
				<div className={`note ${execution.status === "filled" ? "ok" : "warn"}`} role="status" data-testid="live-result" data-status={execution.status}>
					<p>
						{execution.status === "filled" && "Filled. The trade is in your live account."}
						{execution.status === "pending" && "Sent. Waiting for the network to confirm it."}
						{execution.status === "unknown" &&
							"No answer yet. The order may have been sent, so do not place it again. If this does not settle, check your live account first."}
						{execution.status === "refused" && `Refused before anything was sent: ${execution.reason ?? "no reason given"}`}
						{execution.status === "failed" && `The trade did not complete: ${execution.reason ?? "no reason given"}`}
					</p>
					{execution.transaction_hash && (
						<p className="small mono" style={{ overflowWrap: "anywhere" }}>{execution.transaction_hash}</p>
					)}
					{waiting && (
						<button type="button" className="btn sm mt-8" onClick={() => void check()}>
							Check now
						</button>
					)}
					{execution.status === "filled" && <Link href="/portfolio?book=live">Open the live account</Link>}
				</div>
			)}
			{askingPin && (
				<AgentPinDialog
					title="Send this live order?"
					warn
					intro={<p>Your PIN is set, so a real-money order needs it.</p>}
					pinLabel="Enter your PIN"
					showPinLabel
					action="Hold to send"
					onConfirm={(pin) => send(pin)}
					onClose={() => setAskingPin(false)}
				/>
			)}
		</div>
	);
}
