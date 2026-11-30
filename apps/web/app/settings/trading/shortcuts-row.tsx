"use client";

import { openShortcuts } from "@/lib/shortcuts";

export function ShortcutsRow() {
	return (
		<div className="between">
			<div>
				<div className="strong">Keyboard shortcuts</div>
				<div className="small muted">
					B buy · S sell · 1–4 quick-buy presets · E exits · ⌘K search · ⌘J agent · ⇧⌘K kill switch
				</div>
			</div>
			<button
				type="button"
				className="btn sm"
				data-testid="settings-shortcuts"
				aria-label="Open keyboard shortcuts"
				onClick={openShortcuts}
			>
				<kbd>?</kbd>
			</button>
		</div>
	);
}
