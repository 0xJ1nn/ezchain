// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

// The application's quick-trade container: it supplies the Next router, the
// paper order endpoint and the protection client to the shared bar, which owns
// the markup, browser presets and every displayed state.

import { usePathname, useRouter } from "next/navigation";
import { useTransition } from "react";
import {
	QuickTradeBar as SharedQuickTradeBar,
	type QuickTradeQuote,
	type QuickTradeResult,
} from "@ezchain/ui";
import { ApiError, postPaperOrder, type Quote, type Reason, type Side } from "@/lib/api";
import {
	armLabel,
	createProtectionArm,
	type PaperApiMode,
	webMode,
} from "@/lib/protection-api";
import {
	ageLabelSpaced,
	formatAmount,
	formatPrice,
	formatUsd,
	quoteKindLabel,
	sourceLabel,
} from "@/lib/live-format";
import { costSheetView } from "@/lib/cost-sheet-view";

export function QuickTradeBar({
	mode: modeProp,
	chain,
	tokenAddress,
	symbol,
	side,
	amount,
	quote,
	quoteReason,
	now,
}: {
	mode?: PaperApiMode;
	chain: string;
	tokenAddress: string;
	symbol: string;
	side: Side;
	amount: string;
	quote: Quote | null;
	quoteReason: Reason | null;
	/** Server render time, so the client hydrates the same age text. */
	now: number;
}) {
	const mode = modeProp ?? webMode();
	const router = useRouter();
	const pathname = usePathname();
	const [, startTransition] = useTransition();

	const quoteView: QuickTradeQuote | null = quote
		? {
				side: quote.side === "sell" ? "sell" : "buy",
				amountIn: quote.amount_in,
				amountOut: quote.amount_out,
				tokenOut: symbol,
				price: quote.price,
				kind: quote.kind,
				route: quote.route,
				sourceName: quote.source.name,
				sourceObservedAt: quote.source.observed_at,
			}
		: null;

	async function submit(input: {
		side: Side;
		amount: string;
		idempotencyKey: string;
	}): Promise<QuickTradeResult> {
		try {
			const order = await postPaperOrder({
				chain,
				token_address: tokenAddress,
				side: input.side,
				amount_usd: input.amount,
				idempotency_key: input.idempotencyKey,
			});
			const mapped = {
				id: order.id,
				status: order.status,
				side: order.side,
				amountUsd: order.amount_usd,
				quoteKind: order.quote_kind,
				filledAt: order.filled_at,
				createdAt: order.created_at,
			};
			if (order.status === "rejected" || order.status === "cancelled") {
				return {
					kind: "rejected",
					order: mapped,
					message: order.reason ?? "the API returned no reason",
				};
			}
			return { kind: "accepted", order: mapped };
		} catch (error) {
			const apiError = error instanceof ApiError ? error : null;
			return {
				kind: "error",
				code: apiError?.code ?? "WEB_ERROR",
				message: error instanceof Error ? error.message : String(error),
				retryable: apiError?.retryable ?? false,
			};
		}
	}

	return (
		<SharedQuickTradeBar
			symbol={symbol}
			side={side}
			amount={amount}
			quote={quoteView}
			quoteReason={
				quoteReason ? { code: quoteReason.code, message: quoteReason.message } : null
			}
			now={now}
			format={{
				amount: formatAmount,
				price: formatPrice,
				usd: formatUsd,
				quoteKind: quoteKindLabel,
				source: sourceLabel,
				age: ageLabelSpaced,
			}}
			costSheet={quote ? costSheetView(quote, symbol, now) : null}
			onPreview={({ side: nextSide, amount: nextAmount }) => {
				const query = new URLSearchParams({ side: nextSide, amount: nextAmount });
				startTransition(() => {
					router.push(`${pathname}?${query.toString()}`);
				});
			}}
			onSubmit={submit}
			onArmProtection={async ({ lossPct }) => {
				const arm = await createProtectionArm(
					{
						chain,
						token_address: tokenAddress,
						token_symbol: symbol,
						kind: "stop_loss",
						params: { loss_pct: lossPct },
					},
					mode,
				);
				return { label: armLabel(arm.kind) };
			}}
		/>
	);
}
