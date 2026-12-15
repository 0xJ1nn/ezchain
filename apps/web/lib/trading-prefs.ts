// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useCallback, useEffect, useState } from "react";

/**
 * Ticket choices live in this browser. There is no settings write endpoint, so a
 * control that claimed to save to an account would be a dead control. The values
 * shape the ticket only: they never change an amount sent to the API, a quote or
 * a risk decision, and paper fills use the mark whatever is selected here.
 */

export const DEFAULT_PRESETS = [25, 100, 250, 500] as const;
export const MAX_PRESET_USD = 100000;

export const SLIPPAGE_OPTIONS = [
	{ value: "0.5", label: "0.5%" },
	{ value: "1", label: "1%", ticketLabel: "1.0%" },
	{ value: "3", label: "3%" },
	{ value: "auto", label: "Auto" },
] as const;

export const PRIORITY_OPTIONS = [
	{ value: "normal", label: "Normal" },
	{ value: "fast", label: "Fast", ticketLabel: "Fast · 0.0001 SOL" },
	{ value: "turbo", label: "Turbo" },
] as const;

export const DEFAULT_EXITS_OPTIONS = [
	{ value: "smart", label: "Smart" },
	{ value: "standard", label: "Standard" },
	{ value: "none", label: "None" },
] as const;

export type SlippageValue = (typeof SLIPPAGE_OPTIONS)[number]["value"];
export type PriorityValue = (typeof PRIORITY_OPTIONS)[number]["value"];
export type DefaultExitsValue = (typeof DEFAULT_EXITS_OPTIONS)[number]["value"];

export interface TradingPrefs {
	presets: number[];
	slippage: SlippageValue;
	priority: PriorityValue;
	defaultExits: DefaultExitsValue;
}

const KEY = "ezchain.tradingPrefs.v1";
const EVENT = "ezchain:trading-prefs";

export const DEFAULT_PREFS: TradingPrefs = {
	presets: [...DEFAULT_PRESETS],
	slippage: "1",
	priority: "fast",
	defaultExits: "smart",
};

function normalise(value: unknown): TradingPrefs {
	if (value === null || typeof value !== "object") {
		return { presets: [...DEFAULT_PRESETS], slippage: DEFAULT_PREFS.slippage, priority: DEFAULT_PREFS.priority, defaultExits: DEFAULT_PREFS.defaultExits };
	}
	const raw = value as Partial<TradingPrefs>;
	// Dedupe so two presets can never share a React key or a test id.
	const presets = Array.isArray(raw.presets)
		? [...new Set(raw.presets.filter((amount): amount is number =>
				typeof amount === "number" && Number.isFinite(amount) && amount > 0 && amount <= MAX_PRESET_USD,
			).map((amount) => Math.round(amount * 100) / 100))]
		: [];
	const slippage = SLIPPAGE_OPTIONS.some((option) => option.value === raw.slippage)
		? (raw.slippage as SlippageValue)
		: DEFAULT_PREFS.slippage;
	const priority = PRIORITY_OPTIONS.some((option) => option.value === raw.priority)
		? (raw.priority as PriorityValue)
		: DEFAULT_PREFS.priority;
	const defaultExits = DEFAULT_EXITS_OPTIONS.some((option) => option.value === raw.defaultExits)
		? (raw.defaultExits as DefaultExitsValue)
		: DEFAULT_PREFS.defaultExits;
	return {
		presets: presets.length === DEFAULT_PRESETS.length ? presets : [...DEFAULT_PRESETS],
		slippage,
		priority,
		defaultExits,
	};
}

function read(): TradingPrefs {
	if (typeof window === "undefined") {
		return { presets: [...DEFAULT_PRESETS], slippage: DEFAULT_PREFS.slippage, priority: DEFAULT_PREFS.priority, defaultExits: DEFAULT_PREFS.defaultExits };
	}
	try {
		return normalise(JSON.parse(window.localStorage.getItem(KEY) ?? "null") as unknown);
	} catch {
		return { presets: [...DEFAULT_PRESETS], slippage: DEFAULT_PREFS.slippage, priority: DEFAULT_PREFS.priority, defaultExits: DEFAULT_PREFS.defaultExits };
	}
}

export function saveTradingPrefs(next: TradingPrefs): TradingPrefs {
	const safe = normalise(next);
	try {
		window.localStorage.setItem(KEY, JSON.stringify(safe));
	} catch {
		// A blocked store keeps the choice in memory; both callers say where it is kept.
	}
	window.dispatchEvent(new CustomEvent(EVENT, { detail: safe }));
	return safe;
}

function useSyncedPrefs(): [TradingPrefs, (next: TradingPrefs) => void] {
	const [prefs, setPrefs] = useState<TradingPrefs>(() => ({
		presets: [...DEFAULT_PRESETS],
		slippage: DEFAULT_PREFS.slippage,
		priority: DEFAULT_PREFS.priority,
		defaultExits: DEFAULT_PREFS.defaultExits,
	}));
	useEffect(() => {
		setPrefs(read());
		const changed = (event: Event) => setPrefs(normalise((event as CustomEvent).detail));
		const storage = (event: StorageEvent) => {
			if (event.key === KEY) setPrefs(read());
		};
		window.addEventListener(EVENT, changed);
		window.addEventListener("storage", storage);
		return () => {
			window.removeEventListener(EVENT, changed);
			window.removeEventListener("storage", storage);
		};
	}, []);
	const update = useCallback((next: TradingPrefs) => setPrefs(saveTradingPrefs(next)), []);
	return [prefs, update];
}

/** The ticket changes slippage and priority in place; presets are edited in settings. */
export function useTicketTradeSettings() {
	const [prefs, update] = useSyncedPrefs();
	return {
		prefs,
		setSlippage: (slippage: SlippageValue) => update({ ...prefs, slippage }),
		setPriority: (priority: PriorityValue) => update({ ...prefs, priority }),
	};
}

export function useTradingPrefsEditor() {
	const [prefs, update] = useSyncedPrefs();
	const reset = useCallback(
		() => update({ presets: [...DEFAULT_PRESETS], slippage: DEFAULT_PREFS.slippage, priority: DEFAULT_PREFS.priority, defaultExits: DEFAULT_PREFS.defaultExits }),
		[update],
	);
	return { prefs, update, reset };
}

export function slippageLabel(value: SlippageValue | string): string {
	return SLIPPAGE_OPTIONS.find((option) => option.value === value)?.label ?? "—";
}

export function priorityLabel(value: PriorityValue | string): string {
	return PRIORITY_OPTIONS.find((option) => option.value === value)?.label ?? "—";
}

export function defaultExitsLabel(value: DefaultExitsValue | string): string {
	return DEFAULT_EXITS_OPTIONS.find((option) => option.value === value)?.label ?? "—";
}
