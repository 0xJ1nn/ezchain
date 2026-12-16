// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ReactNode } from "react";
import { ValueProvenance, type ProvenanceMode } from "@/components/value-provenance";

const MODES: ProvenanceMode[] = ["paper", "live", "fixture"];

function asMode(mode: string): ProvenanceMode {
	const normalized = mode.toLowerCase();
	return MODES.find((known) => known === normalized) ?? "unknown";
}

// One home for a displayed number's provenance. Unknown is an em dash, never 0.
// The mode, the source and the source's age are visible under the value and in the DOM
// for tests; a caller that has no observation says so instead of passing an em dash age.
export function Value({
	label,
	value,
	mode,
	source,
	age,
	observedAt,
	ageSeconds,
	status = "fresh",
	reason,
	children,
}: {
	label: string;
	value: ReactNode;
	mode: string;
	source: string;
	age?: string;
	observedAt?: string | null;
	ageSeconds?: number | null;
	status?: "fresh" | "stale" | "unknown" | "future";
	reason?: string | null;
	children?: ReactNode;
}) {
	const unknown = value === null || value === undefined || value === "";
	const sourceKnown = source !== "" && source !== "unavailable";
	const ageKnown = age !== undefined && age !== "" && age !== "—" && age !== "age not reported";
	return (
		<div
			className="kv"
			data-testid="valued-cell"
			data-mode={mode}
			data-source={source}
			data-age={age ?? observedAt ?? (ageSeconds ?? "unknown")}
			title={`${mode} · ${source} · ${age ?? observedAt ?? "age unknown"}`}
		>
			<span className="label">{label}</span>
			<span className="v mono">{unknown ? "—" : value}</span>
			<span className="sub">
				<ValueProvenance
					mode={asMode(mode)}
					source={sourceKnown ? source : null}
					age={ageKnown ? age : null}
					observedAt={observedAt}
					ageSeconds={ageSeconds}
					status={status}
					reason={reason}
				/>
			</span>
			{children && <span className="sub">{children}</span>}
		</div>
	);
}
