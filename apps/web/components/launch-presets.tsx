// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { ConfirmButton } from "@/components/confirm/confirm-button";
import {
	asApiError,
	createFilterPreset,
	deleteFilterPreset,
	type DiscoveryFilterPreset,
	type DiscoveryFilterPresetInput,
} from "@/lib/api";

/** A preset's filters as the page's URL: minutes on the wire to the page, seconds in the preset. */
function presetHref(preset: DiscoveryFilterPreset): string {
	const query = new URLSearchParams();
	if (preset.chain !== "all") query.set("chain", preset.chain);
	if (preset.min_age_seconds !== null) {
		query.set("min_age_minutes", String(preset.min_age_seconds / 60));
	}
	if (preset.max_age_seconds !== null) {
		query.set("max_age_minutes", String(preset.max_age_seconds / 60));
	}
	if (preset.min_liquidity_usd) query.set("min_liquidity_usd", preset.min_liquidity_usd);
	if (preset.min_volume_usd) query.set("min_volume_usd", preset.min_volume_usd);
	if (preset.min_change_pct) query.set("min_change_pct", preset.min_change_pct);
	if (preset.max_change_pct) query.set("max_change_pct", preset.max_change_pct);
	if (preset.source) query.set("source", preset.source);
	if (preset.safety_status) query.set("safety_status", preset.safety_status);
	const suffix = query.toString();
	return suffix ? `/launches?${suffix}` : "/launches";
}

/**
 * Saved discovery presets. Applying a preset is a link; saving and deleting are writes, so
 * each one is a deliberate 650 ms hold and goes to the API, never to the fixture.
 */
export function LaunchPresets({
	presets,
	current,
	errorCode,
}: {
	presets: DiscoveryFilterPreset[];
	current: Omit<DiscoveryFilterPresetInput, "name">;
	errorCode: string | null;
}) {
	const router = useRouter();
	const [name, setName] = useState("");
	const [error, setError] = useState<string | null>(errorCode);
	const [saving, setSaving] = useState(false);

	async function save() {
		if (!name.trim()) {
			setError("PRESET_NAME_REQUIRED");
			return;
		}
		setSaving(true);
		setError(null);
		try {
			await createFilterPreset({ ...current, name: name.trim() });
			setName("");
			router.refresh();
		} catch (caught) {
			setError(asApiError(caught).code);
		} finally {
			setSaving(false);
		}
	}

	async function remove(id: string) {
		setError(null);
		try {
			await deleteFilterPreset(id);
			router.refresh();
		} catch (caught) {
			setError(asApiError(caught).code);
		}
	}

	return (
		<div style={{ borderBottom: "1px solid var(--line)" }} data-testid="launch-presets">
			<div className="row" style={{ padding: "8px 10px", flexWrap: "wrap", gap: 6 }}>
				<span className="small muted">Saved presets</span>
				{presets.length === 0 && <span className="small muted">none saved yet</span>}
				{presets.map((preset) => (
					<span key={preset.id} className="row" style={{ gap: 4 }}>
						<Link className="chip mono small" href={presetHref(preset)}>
							{preset.name}
						</Link>
						<ConfirmButton
							label="Delete"
							variant="ghost"
							size="sm"
							block={false}
							testId={`preset-delete-${preset.id}`}
							onConfirm={() => remove(preset.id)}
						/>
					</span>
				))}
				<span style={{ flex: 1 }} />
				<input
					className="input mono"
					style={{ maxWidth: 180 }}
					value={name}
					onChange={(event) => setName(event.target.value)}
					placeholder="Preset name"
					aria-label="Preset name"
					maxLength={120}
				/>
				<ConfirmButton
					label="Save preset"
					variant="primary"
					size="sm"
					block={false}
					testId="preset-save"
					disabled={saving}
					onConfirm={save}
				/>
			</div>
			{error && (
				<div className="note err" style={{ margin: "0 10px 8px" }}>
					Preset action failed with <span className="mono">{error}</span>. Nothing was
					saved or deleted.
				</div>
			)}
		</div>
	);
}
