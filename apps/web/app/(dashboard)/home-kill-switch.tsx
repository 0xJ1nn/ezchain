// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useKillSwitchState } from "@/app/risk/kill-switch";
import { Icon } from "@/components/brand/icon";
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
				<Icon name="shield-checkmark" size={16} />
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
