// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

// The board's Display pane (design/brand/app.html PANES.display): one row per data
// section with what it shows, a link to its Customize and a reset, plus a reset for all.
// It reads the same browser-local keys the section controls write, so the two views can
// never disagree.

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { Badge } from "@/components/ui";
import {
	SECTIONS,
	readSectionFields,
	resetAllSectionFields,
	resetSectionFields,
	type SectionId,
} from "@/lib/section-fields";

// Stores that belong to a section but are not its field list: the watchlist's sort and
// filter chips. A reset of the section resets them too, as the board's pane does.
const RELATED_STORES: Partial<Record<SectionId, string[]>> = {
	watchlist: ["ez-sort:watchlist", "ez-filters:watchlist"],
};

function clearStores(keys: readonly string[]): void {
	for (const key of keys) {
		try {
			localStorage.removeItem(key);
		} catch {
			// A blocked store has nothing to clear.
		}
	}
}

export function DisplaySettings() {
	const [shown, setShown] = useState<Record<string, Set<string>>>({});
	const [ready, setReady] = useState(false);

	// The one read path: the mount effect and both resets call this, so a change to
	// what the pane shows can never land in one place and miss the other.
	const read = useCallback(() => {
		const next: Record<string, Set<string>> = {};
		for (const section of SECTIONS) next[section.id] = readSectionFields(section.id);
		setShown(next);
		setReady(true);
	}, []);

	useEffect(() => {
		read();
	}, [read]);

	const reset = (id: SectionId) => {
		resetSectionFields(id);
		clearStores(RELATED_STORES[id] ?? []);
		read();
	};

	const resetAll = () => {
		resetAllSectionFields();
		clearStores(Object.values(RELATED_STORES).flat());
		read();
	};

	return (
		<div className="card" aria-label="Display fields" data-testid="display-settings">
			<div className="card-hd">
				<h3>Data sections</h3>
				<span className="end">
					<Badge tone="ghost">BROWSER-LOCAL</Badge>
				</span>
			</div>
			<div className="stack-sm">
				{SECTIONS.map((section) => {
					const fields = shown[section.id] ?? new Set<string>();
					const labels = section.fields
						.filter((field) => fields.has(field.key))
						.map((field) => field.label);
					return (
						<div
							key={section.id}
							className="row"
							style={{
								alignItems: "center",
								gap: 8,
								padding: "8px 0",
								borderBottom: "1px solid var(--line-1)",
								flexWrap: "wrap",
							}}
							data-testid={`display-${section.id}`}
						>
							<div style={{ flex: "1 1 320px", minWidth: 0 }}>
								<b>
									{section.name}{" "}
									<span className="muted" style={{ fontWeight: 400 }}>
										· {section.where}
									</span>
								</b>
								<span className="small muted" style={{ display: "block" }}>
									{ready ? (labels.length > 0 ? labels.join(", ") : "Nothing shown") : "Reading this browser…"}
								</span>
							</div>
							<Link className="btn sm" href={section.href}>
								Customize
							</Link>
							<button type="button" className="btn sm ghost" onClick={() => reset(section.id)}>
								Reset
							</button>
						</div>
					);
				})}
				<div className="row" style={{ alignItems: "center", gap: 8, padding: "8px 0" }}>
					<div style={{ flex: "1 1 320px" }}>
						<b>All sections</b>
						<span className="small muted" style={{ display: "block" }}>
							Back to the defaults everywhere
						</span>
					</div>
					<button type="button" className="btn sm" onClick={resetAll}>
						Reset all
					</button>
				</div>
			</div>
		</div>
	);
}
