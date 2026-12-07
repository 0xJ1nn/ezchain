// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useState, useTransition } from "react";
import {
	setExitProfilePolicy,
	type ExitProfilePolicy,
	type PaperApiMode,
} from "@/lib/protection-api";

/**
 * The one switch behind Smart exits: Ask keeps an agent's draft for the person,
 * Allow lets Auto save it. It is a person's setting, not the agent's.
 */
export function PolicyToggle({
	initial,
	mode,
}: {
	initial: ExitProfilePolicy;
	mode: PaperApiMode;
}) {
	const [policy, setPolicy] = useState<ExitProfilePolicy>(initial);
	const [error, setError] = useState<string | null>(null);
	const [pending, startTransition] = useTransition();
	const allow = policy === "allow";

	function flip() {
		const next: ExitProfilePolicy = allow ? "ask" : "allow";
		startTransition(async () => {
			try {
				setPolicy(await setExitProfilePolicy(next, mode));
				setError(null);
			} catch (caught) {
				setError(caught instanceof Error ? caught.message : "The policy was not saved.");
			}
		});
	}

	return (
		<div className="row" style={{ gap: 10, alignItems: "center" }}>
			<span className="small muted">
				{allow ? "Auto saves agent drafts" : "Asks before saving"}
			</span>
			<button
				type="button"
				role="switch"
				aria-checked={allow}
				aria-label="Auto-save agent exit-profile drafts"
				className={`toggle${allow ? " on" : ""}`}
				style={{ padding: 0 }}
				onClick={flip}
				disabled={pending}
			/>
			{error && <span className="small err" role="status">{error}</span>}
		</div>
	);
}
