// SPDX-License-Identifier: AGPL-3.0-or-later
// The pre-trade cost sheet, shared by every trade surface.
//
// It renders one typed view: every value is already formatted by the
// application from the server's cost preview, and this component computes
// nothing. Unknown is an em dash with its reason, never zero.

import { Badge } from "./primitives";

const DASH = "\u2014";

/** One quote's known costs and unknowns, already formatted. */
export interface CostSheetView {
	/** Source and age, already formatted, e.g. "Fixture · 1s". */
	sourceAge: string;
	/** True when the quote is a paper mark rather than a venue quote. */
	paperMark: boolean;
	/** The self-hosted platform fee is a known zero. */
	platformFee: string;
	venueFee: string;
	/** null when the venue reported no network or priority fee. */
	networkFee: string | null;
	/** null when the venue reported no price impact. */
	impact: string | null;
	/** null when no venue slippage window was available. */
	slippage: string | null;
	/** null when the venue reported no worst case. */
	worstCase: string | null;
	fillFee: string;
}

/**
 * The full pre-trade cost sheet for one quote: one line each, with source and age,
 * so the trade is previewed - all of its known costs, and its unknowns as em
 * dashes - before the click.
 */
export function CostSheet({ view }: { view: CostSheetView | null }) {
	if (!view) return null;
	return (
		<section data-testid="cost-sheet" aria-label="Pre-trade cost sheet">
			<div className="row mb-8">
				<span className="micro">Pre-trade cost sheet</span>
				<span style={{ flex: 1 }} />
				<Badge tone="ghost">PAPER</Badge>
			</div>
			<table className="table compact mb-12">
				<tbody>
					<tr>
						<td className="muted">Platform fee</td>
						<td className="right">
							<span className="mono">{view.platformFee}</span>
							<span className="sub"> self-hosted · {view.sourceAge}</span>
						</td>
					</tr>
					<tr>
						<td className="muted">Venue fee</td>
						<td className="right">
							<span className="mono">{view.venueFee}</span>
							<span className="sub">
								{" "}
								{view.paperMark ? `paper mark · ${view.sourceAge}` : view.sourceAge}
							</span>
						</td>
					</tr>
					<tr>
						<td className="muted">Network / priority fee</td>
						<td className="right">
							<span className="mono">{view.networkFee ?? DASH}</span>
							<span className="sub"> not reported by the venue</span>
						</td>
					</tr>
					<tr>
						<td className="muted">Estimated impact</td>
						<td className="right">
							<span className="mono">{view.impact ?? DASH}</span>
							<span className="sub">{view.impact ? " venue reported" : " not reported"}</span>
						</td>
					</tr>
					<tr>
						<td className="muted">Slippage window</td>
						<td className="right">
							<span className="mono">{view.slippage ?? DASH}</span>
							<span className="sub">
								{view.slippage ? " requested at quote" : " no venue available"}
							</span>
						</td>
					</tr>
					<tr>
						<td className="muted">Receiver&apos;s worst case</td>
						<td className="right">
							<span className="mono">{view.worstCase ?? DASH}</span>
							<span className="sub">
								{view.worstCase ? " minimum out inside the window" : " no venue slippage"}
							</span>
						</td>
					</tr>
					<tr>
						<td className="muted">Fill fee (journal)</td>
						<td className="right">
							<span className="mono">{view.fillFee}</span>
							<span className="sub"> max(paper fee, venue fee) · preview = journal</span>
						</td>
					</tr>
				</tbody>
			</table>
		</section>
	);
}
