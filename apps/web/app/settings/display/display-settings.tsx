// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

// The board's Display pane (design/brand/app.html PANES.display): one row per data
// section with what it shows, a link to its Customize and a reset, plus a reset for all.
// It reads the same browser-local keys the section controls write, so the two views can
// never disagree.

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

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

	// The board's pane is a flush card of .srow rows with no heading of its own
	// (app.html PANES.display): the page's sentence already says the choices stay
	// on this device, so no badge repeats it here.
	return (
		<div className="card flush-card" aria-label="Display fields" data-testid="display-settings">
			{SECTIONS.map((section) => {
				const fields = shown[section.id] ?? new Set<string>();
				const labels = section.fields
					.filter((field) => fields.has(field.key))
					.map((field) => field.label);
				return (
					<div key={section.id} className="srow" data-testid={`display-${section.id}`}>
						<div>
							<b>
								{section.name}{" "}
								<span className="muted" style={{ fontWeight: 400 }}>
									· {section.where}
								</span>
							</b>
							<span>
								{ready ? (labels.length > 0 ? labels.join(", ") : "Nothing shown") : "Reading this browser…"}
							</span>
						</div>
						<div className="ctl">
							<Link className="btn sm" href={section.href}>
								Customize
							</Link>
							<button type="button" className="btn sm ghost" onClick={() => reset(section.id)}>
								Reset
							</button>
						</div>
					</div>
				);
			})}
			<div className="srow">
				<div>
					<b>All sections</b>
					<span>Back to the defaults everywhere</span>
				</div>
				<div className="ctl">
					<button type="button" className="btn sm" onClick={resetAll}>
						Reset all
					</button>
				</div>
			</div>
		</div>
	);
}
