// SPDX-License-Identifier: AGPL-3.0-or-later
// Map the API's quote cost preview into the shared cost sheet's typed view.
//
// The server computed every number; this module only formats and labels it.
// A value the venue did not report stays null, which the sheet prints as an em
// dash with its reason - never zero.

import type { CostSheetView } from "@ezchain/ui";
import type { Quote } from "./api";
import { DASH, ageLabelSpaced, formatAmount, formatUsd, sourceLabel } from "./live-format";

export function costSheetView(quote: Quote, symbol: string, now?: number): CostSheetView | null {
	const preview = quote.cost_preview;
	if (!preview) return null;
	const sourceAge = `${sourceLabel(preview.source.name)} · ${ageLabelSpaced(preview.source.observed_at, now)}`;
	const worstCase =
		preview.worst_case_out === null
			? DASH
			: quote.side === "buy"
				? `${formatAmount(preview.worst_case_out)} ${symbol}`
				: formatUsd(preview.worst_case_out);

	return {
		sourceAge,
		paperMark: quote.kind === "paper_mark",
		platformFee: "0",
		venueFee: formatUsd(preview.venue_fee_usd),
		networkFee: null,
		impact: preview.price_impact_pct ? `${preview.price_impact_pct}%` : null,
		slippage:
			preview.slippage_bps === null ? null : `±${(preview.slippage_bps / 100).toFixed(2)}%`,
		worstCase: preview.worst_case_out === null ? null : worstCase,
		fillFee: formatUsd(preview.fill_fee_usd),
	};
}
