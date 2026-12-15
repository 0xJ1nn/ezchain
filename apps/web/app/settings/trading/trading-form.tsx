// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import type { ReactNode } from "react";
import {
	DEFAULT_EXITS_OPTIONS,
	DEFAULT_PRESETS,
	MAX_PRESET_USD,
	PRIORITY_OPTIONS,
	SLIPPAGE_OPTIONS,
	useTradingPrefsEditor,
} from "@/lib/trading-prefs";
import styles from "./trading.module.css";

function row(id: string, label: string, description: string, control: ReactNode) {
	return (
		<div className={styles.row} key={id}>
			<div>
				<span className={styles.label}>{label}</span>
				<span className={styles.description}>{description}</span>
			</div>
			<div className={styles.control}>{control}</div>
		</div>
	);
}

export function TradingForm() {
	const { prefs, update, reset } = useTradingPrefsEditor();

	function setPreset(index: number, raw: string) {
		const amount = Number(raw);
		if (!Number.isFinite(amount) || amount <= 0 || amount > MAX_PRESET_USD) return;
		const presets = [...prefs.presets];
		presets[index] = Math.round(amount * 100) / 100;
		update({ ...prefs, presets });
	}

	return (
		<div data-testid="trading-form">
			<div className={styles.rows}>
				{row(
					"presets",
					"Quick-buy presets",
					"Four amounts on every ticket",
					<div className={styles.presets}>
						{prefs.presets.map((value, index) => (
							<input
								key={index}
								aria-label={`Quick-buy amount ${index + 1}`}
								data-testid={`preset-input-${index}`}
								inputMode="decimal"
								value={value}
								onChange={(event) => setPreset(index, event.target.value)}
							/>
						))}
					</div>,
				)}
				{row(
					"slippage",
					"Slippage",
					"On-chain trades fail rather than fill worse than this",
					<div className={styles.segment} role="group" aria-label="Slippage">
						{SLIPPAGE_OPTIONS.map((option) => (
							<button
								key={option.value}
								type="button"
								className={prefs.slippage === option.value ? styles.on : undefined}
								aria-pressed={prefs.slippage === option.value}
								data-testid={`settings-slippage-${option.value}`}
								onClick={() => update({ ...prefs, slippage: option.value })}
							>
								{option.label}
							</button>
						))}
					</div>,
				)}
				{row(
					"priority",
					"Priority fee",
					"Paid to the network to land faster",
					<div className={styles.segment} role="group" aria-label="Priority fee">
						{PRIORITY_OPTIONS.map((option) => (
							<button
								key={option.value}
								type="button"
								className={prefs.priority === option.value ? styles.on : undefined}
								aria-pressed={prefs.priority === option.value}
								data-testid={`settings-priority-${option.value}`}
								onClick={() => update({ ...prefs, priority: option.value })}
							>
								{option.label}
							</button>
						))}
					</div>,
				)}
				{row(
					"default-exits",
					"Default exits",
					"Smart picks a profile per coin",
					<div className={styles.segment} role="group" aria-label="Default exits">
						{DEFAULT_EXITS_OPTIONS.map((option) => (
							<button
								key={option.value}
								type="button"
								className={prefs.defaultExits === option.value ? styles.on : undefined}
								aria-pressed={prefs.defaultExits === option.value}
								data-testid={`settings-default-exits-${option.value}`}
								onClick={() => update({ ...prefs, defaultExits: option.value })}
							>
								{option.label}
							</button>
						))}
					</div>,
				)}
			</div>
			<div className="row mt-16">
				<button type="button" className="btn sm" data-testid="trading-reset" onClick={reset}>
					Restore defaults
				</button>
				<span className="small muted" data-testid="trading-saved">
					Saved in this browser
				</span>
				<span className="small muted">
					Defaults: {DEFAULT_PRESETS.map((value) => `$${value}`).join(", ")}
				</span>
			</div>
		</div>
	);
}
