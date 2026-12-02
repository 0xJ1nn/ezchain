export function ShortcutsRow() {
	return (
		<div className="between">
			<div>
				<div className="strong">Keyboard shortcuts</div>
				<div className="small muted">
					B buy · S sell · 1–4 quick-buy presets · E exits · ⌘K search · ⌘J agent · ⇧⌘K kill switch
				</div>
			</div>
			<span className="kbd" data-testid="settings-shortcuts">?</span>
		</div>
	);
}
