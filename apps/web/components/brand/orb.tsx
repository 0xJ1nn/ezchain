// SPDX-License-Identifier: AGPL-3.0-or-later
import type { CSSProperties } from "react";

// Markup ported verbatim from design/brand/orb.js. The state is supplied by
// the caller; no animation or geometry is invented in the app.
export type OrbState =
	| "idle"
	| "listening"
	| "speaking"
	| "thinking"
	| "working"
	| "approval"
	| "done"
	| "stopped"
	| "killed"
	| "error"
	| "budget"
	| "unavailable";

export function Orb({
	state = "idle",
	size,
	label,
}: {
	state?: OrbState;
	size?: number;
	label?: string;
}) {
	const bars = Array.from({ length: 72 }, (_, index) => (
		<i key={index} style={{ "--a": `${index * 5}deg` } as CSSProperties} />
	));
	return (
		<span
			className={size && size <= 48 ? "orb sm" : "orb"}
			data-state={state}
			role="img"
			aria-label={label ?? `Agent ${state}`}
			style={size ? ({ width: size, height: size } as CSSProperties) : undefined}
		>
			<div className="aura" />
			<svg viewBox="0 0 200 200" aria-hidden="true">
				<circle className="ticks" cx="100" cy="100" r="96" />
				<circle className="a1" cx="100" cy="100" r="86" />
				<circle className="a2" cx="100" cy="100" r="86" />
				<circle className="a3" cx="100" cy="100" r="76" />
				<circle className="count" cx="100" cy="100" r="86" />
			</svg>
			<div className="burst" />
			<div className="core" />
			<div className="voice">{bars}</div>
		</span>
	);
}
