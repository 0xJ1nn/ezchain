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
import { formatUsdCompact } from "@/lib/live-format";

/** A preset's filters as the Launches tab URL: minutes on the wire, seconds in the preset. */
function presetHref(preset: DiscoveryFilterPreset): string {
	const query = new URLSearchParams({ tab: "launches" });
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
	return `/markets?${query.toString()}`;
}

/** The preset's filters in the board's one-line form, e.g. "Age < 2d · liquidity ≥ $25K". */
function presetSummary(preset: DiscoveryFilterPreset): string {
	const parts: string[] = [];
	if (preset.chain !== "all") parts.push(preset.chain);
	if (preset.max_age_seconds !== null) parts.push(`Age < ${Math.round(preset.max_age_seconds / 60)}m`);
	if (preset.min_age_seconds !== null) parts.push(`Age ≥ ${Math.round(preset.min_age_seconds / 60)}m`);
	if (preset.min_liquidity_usd) parts.push(`liquidity ≥ ${formatUsdCompact(preset.min_liquidity_usd)}`);
	if (preset.min_volume_usd) parts.push(`volume ≥ ${formatUsdCompact(preset.min_volume_usd)}`);
	if (preset.min_change_pct) parts.push(`24h ≥ ${preset.min_change_pct}%`);
	if (preset.max_change_pct) parts.push(`24h ≤ ${preset.max_change_pct}%`);
	if (preset.source) parts.push(`source ${preset.source}`);
	if (preset.safety_status) parts.push(`safety ${preset.safety_status}`);
	return parts.length > 0 ? parts.join(" · ") : "No filters";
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
		<div data-testid="launch-presets">
			<div className="row" style={{ flexWrap: "wrap", gap: 6, marginBottom: 12 }}>
				<span className="small muted">Saved presets</span>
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
				<div className="note err" style={{ marginBottom: 12 }}>
					Preset action failed with <span className="mono">{error}</span>. Nothing was
					saved or deleted.
				</div>
			)}
			{presets.length === 0 ? (
				<p className="small muted">none saved yet</p>
			) : (
				<div className="grid cols-3" style={{ gap: 12 }}>
					{presets.map((preset) => (
						<div
							key={preset.id}
							className="card"
							style={{ padding: "14px 16px", display: "grid", gap: 8 }}
						>
							<span className="label">Preset · {preset.name}</span>
							<span style={{ font: "600 14px/1.2 var(--font)" }}>
								<Link href={presetHref(preset)} aria-label={preset.name}>
									{presetSummary(preset)}
								</Link>
							</span>
							<span className="row" style={{ gap: 6 }}>
								<small className="muted">Saved preset</small>
								<span style={{ flex: 1 }} />
								<ConfirmButton
									label="Delete"
									variant="ghost"
									size="sm"
									block={false}
									testId={`preset-delete-${preset.id}`}
									onConfirm={() => remove(preset.id)}
								/>
							</span>
						</div>
					))}
				</div>
			)}
		</div>
	);
}
