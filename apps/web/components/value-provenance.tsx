// SPDX-License-Identifier: AGPL-3.0-or-later
// One shared provenance label for a displayed number: mode, source and observation age.
//
// The board writes a sourced value as `<span data-src title="DexScreener · 4 s ago">` and an
// unknown one as an em dash with its reason. This component is that convention, typed: the
// visible badge names the mode, the source and the age, the data attributes let a route-wide
// test prove no number was rendered without them, and an unknown value keeps its taxonomy
// reason instead of becoming a zero.

import { Badge } from "@/components/ui";
import { ageLabel, sourceLabel } from "@/lib/live-format";

export type ProvenanceMode = "paper" | "live" | "fixture" | "unknown";
export type ProvenanceStatus = "fresh" | "stale" | "unknown" | "future";

export interface ValueProvenanceProps {
	mode?: ProvenanceMode;
	source?: string | null;
	observedAt?: string | null;
	ageSeconds?: number | null;
	/** A server-formatted age. It wins over a timestamp because the server owns freshness. */
	age?: string | null;
	status?: ProvenanceStatus;
	/** The taxonomy code shown when the value is unknown. */
	reason?: string | null;
	now?: number;
	className?: string;
}

// Seconds as the same short label the API's age formatter uses. Negative or unparsable
// input is unknown, never "0s": an age the server did not send is not an age of zero.
export function formatAgeSeconds(seconds: number | null | undefined): string | null {
	if (seconds === null || seconds === undefined) return null;
	if (!Number.isFinite(seconds) || seconds < 0) return null;
	const whole = Math.floor(seconds);
	if (whole < 60) return `${whole}s`;
	const minutes = Math.floor(whole / 60);
	if (minutes < 60) return `${minutes}m`;
	const hours = Math.floor(minutes / 60);
	if (hours < 24) return `${hours}h`;
	const days = Math.floor(hours / 24);
	if (days < 365) return `${days}d`;
	return `${Math.floor(days / 365)}y`;
}

export function ageText({
	age,
	ageSeconds,
	observedAt,
	now,
}: Pick<ValueProvenanceProps, "age" | "ageSeconds" | "observedAt" | "now">): string | null {
	if (age) return age;
	const fromSeconds = formatAgeSeconds(ageSeconds);
	if (fromSeconds) return fromSeconds;
	if (!observedAt) return null;
	const fromTimestamp = ageLabel(observedAt, now);
	return fromTimestamp === "—" ? null : fromTimestamp;
}

export function ValueProvenance({
	mode = "unknown",
	source,
	observedAt,
	ageSeconds,
	age,
	status = "fresh",
	reason,
	now,
	className,
}: ValueProvenanceProps) {
	const text = status === "unknown" ? null : ageText({ age, ageSeconds, observedAt, now });
	const known = Boolean(text);
	const sourceText = source ? sourceLabel(source) : "source unknown";
	const duration = text !== null && /^\d+[smhdy]$/.test(text);
	// The board separates the unit from the number in an observation age ("4 s ago");
	// a pair age is the unspaced listing age and never matches this duration shape.
	const visibleAge = duration ? `${text.replace(/^(\d+)([smhdy])$/, "$1 $2")} ago` : text;
	const statusWord = status === "stale" ? "stale · " : status === "future" ? "future · " : "";
	const unknownLabel = reason === "POSITION_MARK_UNKNOWN" ? "unknown mark" : "unknown";
	const label = known
		? `${mode.toUpperCase()} · ${statusWord}${sourceText} · ${visibleAge}`
		: `${unknownLabel}${reason ? ` · ${reason}` : ""}`;
	const tone = known && status === "fresh" ? "ghost" : "warn";
	return (
		<span
			className={className}
			data-testid="value-provenance"
			data-src={label}
			data-mode={mode}
			data-source={source ?? "unknown"}
			data-age={text ?? "unknown"}
			data-status={status}
			title={`${mode.toUpperCase()} · ${sourceText} · ${visibleAge ?? "no observation"}`}
		>
			<Badge tone={tone}>{label}</Badge>
		</span>
	);
}
