// SPDX-License-Identifier: AGPL-3.0-or-later
import type { CSSProperties } from "react";

/**
 * The agent orb from design/brand (orb.js markup, orb.css frames), in the shared
 * package so the web app and the panel draw the same sphere.
 *
 * The twelve board states are the source of every frame. The panel names two more
 * states than the board drew, so they reuse the board's own frame instead of a new
 * invented one: `streaming` answers like `speaking`, and `blocked` wears the
 * kill-switch frame because the write controls are off. A dedicated drawn frame for
 * either is an open question for the owner, not something this component invents.
 *
 * There is no timer here: the caller supplies the state and, for the voice states,
 * the bar levels. Animation lives in orb.css and respects prefers-reduced-motion.
 */

export type BoardOrbState =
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

/** The two states the panel names that the board study did not draw. */
export type PanelOnlyOrbState = "streaming" | "blocked";

export type OrbState = BoardOrbState | PanelOnlyOrbState;

/** The panel's runtime states (#518); each one is driven by the server, not a timer. */
export type PanelState =
	| "idle"
	| "streaming"
	| "approval"
	| "error"
	| "budget"
	| "unavailable"
	| "blocked";

/** The drawn frame used for every state, including the two the board did not draw. */
export const ORB_FRAME: Record<OrbState, BoardOrbState> = {
	idle: "idle",
	listening: "listening",
	speaking: "speaking",
	thinking: "thinking",
	working: "working",
	approval: "approval",
	done: "done",
	stopped: "stopped",
	killed: "killed",
	error: "error",
	budget: "budget",
	unavailable: "unavailable",
	streaming: "speaking",
	blocked: "killed",
};

/** The panel state is already the orb state; this is the one place that says so. */
export function orbStateForPanel(state: PanelState): OrbState {
	return state;
}

export function Orb({
	state = "idle",
	size,
	label,
	voice,
}: {
	state?: OrbState;
	size?: number;
	label?: string;
	/** Voice levels for the 72 bars, 0–1. Omitted, the bars keep the board's resting level. */
	voice?: readonly number[];
}) {
	const bars = Array.from({ length: 72 }, (_, index) => (
		<i
			key={index}
			style={
				{
					"--a": `${index * 5}deg`,
					...(voice && voice[index] !== undefined ? { "--v": voice[index] } : {}),
				} as CSSProperties
			}
		/>
	));
	return (
		<span
			className={size && size <= 48 ? "orb sm" : "orb"}
			data-state={ORB_FRAME[state]}
			data-orb-state={state}
			role="img"
			aria-label={label ?? `Agent ${state}`}
			style={size ? ({ "--size": `${size}px` } as CSSProperties) : undefined}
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
