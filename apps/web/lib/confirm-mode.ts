// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * How every confirm key in the web app acts: hold (default), double tap, slide or
 * single tap. The board (design/brand/kit.js `EZ_CONFIRM`, `ezConfirmText`) defines the
 * same four modes, the same labels and the same device-local key (`ez-confirm`).
 *
 * This module is plain TypeScript with no React and no browser import at module load, so
 * the label mapping is unit-tested in node; the React hook lives beside the control.
 */

export const CONFIRM_MODES = ["hold", "double", "slide", "tap"] as const;
export type ConfirmMode = (typeof CONFIRM_MODES)[number];

/** The mode's name as the setting shows it, shared by every surface that names it. */
export const CONFIRM_MODE_LABEL: Record<ConfirmMode, string> = {
	hold: "Hold",
	double: "Double tap",
	slide: "Slide",
	tap: "Single tap",
};

export const CONFIRM_STORAGE_KEY = "ez-confirm";
export const HOLD_MS_STORAGE_KEY = "ez-hold-ms";
export const DEFAULT_HOLD_MS = 650;
export const HOLD_MS_OPTIONS = [400, 650, 900] as const;

export function isConfirmMode(value: unknown): value is ConfirmMode {
	return typeof value === "string" && (CONFIRM_MODES as readonly string[]).includes(value);
}

/** Missing, blank and legacy spellings read as the default; new writes use the token. */
export function normalizeConfirmMode(value: string | null | undefined): ConfirmMode {
	return isConfirmMode(value) ? value : "hold";
}

export function normalizeHoldMs(value: string | number | null | undefined): number {
	const ms = typeof value === "number" ? value : Number.parseInt(value ?? "", 10);
	return (HOLD_MS_OPTIONS as readonly number[]).includes(ms) ? ms : DEFAULT_HOLD_MS;
}

/**
 * The board's `ezConfirmText`: a label written once as "Hold to …" follows the mode.
 * Double tap arms first ("Tap again to …"); single tap drops the prefix and keeps the
 * verb's capital. A label that was not written that way is returned unchanged, with one
 * exception: the board approval key's own label ("Approve buy") arms as "Tap again to
 * approve buy", so a double tap hears the armed state instead of silence.
 */
export function confirmText(label: string, mode: ConfirmMode, armed = false): string {
	if (armed && (label === "Approve" || label.startsWith("Approve "))) {
		return `Tap again to ${label.charAt(0).toLowerCase()}${label.slice(1)}`;
	}
	if (!label.startsWith("Hold to ")) return label;
	const rest = label.slice("Hold to ".length);
	if (armed) return `Tap again to ${rest}`;
	if (mode === "double") return `Double-tap to ${rest}`;
	if (mode === "slide") return `Slide to ${rest}`;
	if (mode === "tap") return rest.charAt(0).toUpperCase() + rest.slice(1);
	return label;
}

type Listener = () => void;

const modeListeners = new Set<Listener>();
const holdListeners = new Set<Listener>();
let currentMode: ConfirmMode | null = null;
let currentHoldMs: number | null = null;

function read(key: string): string | null {
	try {
		return typeof window === "undefined" ? null : window.localStorage.getItem(key);
	} catch {
		return null;
	}
}

function write(key: string, value: string) {
	try {
		if (typeof window !== "undefined") window.localStorage.setItem(key, value);
	} catch {
		// Storage can be denied; the in-memory choice still applies to this session.
	}
}

export function getConfirmMode(): ConfirmMode {
	// The board reads ?confirm= before the stored choice (kit.js:252), so a link can
	// show a key in a named mode; a value outside the four falls through to storage,
	// and a bad stored value falls through to hold.
	if (currentMode === null) {
		const query =
			typeof window === "undefined" ? null : new URLSearchParams(window.location.search).get("confirm");
		currentMode = isConfirmMode(query) ? query : normalizeConfirmMode(read(CONFIRM_STORAGE_KEY));
	}
	return currentMode;
}

export function setConfirmMode(mode: ConfirmMode): void {
	if (!isConfirmMode(mode) || mode === getConfirmMode()) return;
	currentMode = mode;
	write(CONFIRM_STORAGE_KEY, mode);
	modeListeners.forEach((listener) => listener());
}

export function subscribeConfirmMode(listener: Listener): () => void {
	modeListeners.add(listener);
	return () => {
		modeListeners.delete(listener);
	};
}

export function getHoldMs(): number {
	if (currentHoldMs === null) currentHoldMs = normalizeHoldMs(read(HOLD_MS_STORAGE_KEY));
	return currentHoldMs;
}

export function setHoldMs(ms: number): void {
	const next = normalizeHoldMs(ms);
	if (next === getHoldMs()) return;
	currentHoldMs = next;
	write(HOLD_MS_STORAGE_KEY, String(next));
	holdListeners.forEach((listener) => listener());
}

export function subscribeHoldMs(listener: Listener): () => void {
	holdListeners.add(listener);
	return () => {
		holdListeners.delete(listener);
	};
}
