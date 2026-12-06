"use client";

import { useKillSwitchState } from "@/app/risk/kill-switch";
import { Badge } from "@/components/ui";
import type { KillSwitchState } from "@/lib/paper-api";

// The board's Risk card shows the switch. The topbar can arm it from the same page, so the
// first paint is the server snapshot and a mutation from any control publishes its answer
// here. Without a state the card says unknown; it never guesses.
export function HomeKillSwitch({ initial }: { initial: KillSwitchState | null }) {
	const state = useKillSwitchState(initial);
	const armed = state?.active === true;
	return (
		<div className="rr2">
			<span className={`ic ${armed ? "warn" : "ok"}`}>
				<svg className="ion" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
					<path d="M12 3 20 7v5c0 5-3.5 7.5-8 9-4.5-1.5-8-4-8-9V7l8-4Z" />
				</svg>
			</span>
			<span>
				<b>Kill switch</b>
				<span style={{ display: "block" }}>Blocks new entries when armed</span>
			</span>
			<Badge tone={armed ? "warn" : "ok"}>
				{state ? (armed ? "Armed" : "Off") : "—"}
			</Badge>
		</div>
	);
}
