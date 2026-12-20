// SPDX-License-Identifier: AGPL-3.0-or-later
import { Badge } from "@/components/ui";
import { ValueProvenance } from "@/components/value-provenance";
import { isLiveMode } from "./api";

/**
 * Page-level data-source banner. The shell banner is shared and lead-owned; this row is
 * the page's own claim about where its numbers came from. Live says LIVE, fixture says
 * FIXTURE — there is no in-between state.
 *
 * The live source and observation age go through the one shared provenance label, so a
 * page cannot print a number here without saying where it came from and how old it is.
 */
export function ModeBanner({
	source,
	observedAt,
	stale = false,
	detail,
}: {
	source?: string | null;
	observedAt?: string | null;
	stale?: boolean;
	detail?: string;
}) {
	const live = isLiveMode();
	return (
		<div className="row mb-12" role="status" aria-label="Data mode">
			<Badge tone={live ? "ok" : "ghost"}>{live ? "LIVE" : "FIXTURE"}</Badge>
			{stale && <Badge tone="warn">STALE</Badge>}
			<span className="small muted">
				{live ? (
					<ValueProvenance
						mode="live"
						source={source}
						observedAt={observedAt}
						status={stale ? "stale" : "fresh"}
					/>
				) : (
					"local sample data · no API request · not a live feed"
				)}
				{live && stale ? " · the API marked this snapshot stale" : ""}
			</span>
			{detail && <span className="small muted">· {detail}</span>}
		</div>
	);
}
