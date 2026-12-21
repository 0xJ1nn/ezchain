// SPDX-License-Identifier: AGPL-3.0-or-later
// The two cells only the launch feed can fill (board frame 43): bonding progress and the
// feed's own safety checks. A value the source did not answer is an em dash, never a
// zero or a pass.
import { Badge } from "@/components/ui";
import type { DiscoveryBonding, DiscoverySafety } from "@/lib/api";
import { parseDecimal } from "@/lib/live-format";

/** A progress bar, the Migrated badge, or an em dash. */
export function BondingCell({ bonding }: { bonding: DiscoveryBonding }) {
	if (bonding.migration_state === "migrated") {
		return <span className="badge green">Migrated</span>;
	}
	if (!bonding.progress_known || bonding.progress_pct === null) {
		return (
			<span className="unk" title="The source does not provide a migration state">
				—
			</span>
		);
	}
	const pct = Math.max(0, Math.min(100, Number(bonding.progress_pct)));
	return (
		<div className="progress" style={{ width: 120 }}>
			<div className="track">
				<div className="fill" style={{ width: `${pct}%` }} />
			</div>
			<div className="meta">
				<span>Bonding</span>
				<span>{pct}%</span>
			</div>
		</div>
	);
}

/** Sort value for bonding: migrated sorts above any progress; unknown is null. */
export function bondingSortValue(bonding: DiscoveryBonding): number | null {
	if (bonding.migration_state === "migrated") return 101;
	return bonding.progress_known ? parseDecimal(bonding.progress_pct) : null;
}

/**
 * Verified count over the named checks, unknown counted as unknown and never as a pass.
 * Without named checks the aggregate status stands alone, and an unknown status is an
 * em dash.
 */
export function LaunchChecksCell({ safety }: { safety: DiscoverySafety }) {
	const checks = safety.checks;
	if (checks.length === 0) {
		if (safety.status === "unknown") {
			return (
				<span className="unk" title={safety.reason}>
					—
				</span>
			);
		}
		return (
			<Badge tone={safety.status === "verified" ? "ok" : "err"} title={safety.reason}>
				{safety.status}
			</Badge>
		);
	}
	const verified = checks.filter((check) => check.status === "verified").length;
	const unknown = checks.filter((check) => check.status === "unknown").length;
	const tone =
		verified === checks.length
			? "green"
			: unknown > 0 || verified * 7 >= checks.length * 5
				? "amber"
				: "red";
	const title = checks.map((check) => `${check.name.replaceAll("_", " ")}: ${check.status}`).join(" · ");
	return (
		<span className={`badge ${tone}`} title={title}>
			{verified} of {checks.length}
			{unknown > 0 ? ` · ${unknown} unknown` : ""}
		</span>
	);
}
