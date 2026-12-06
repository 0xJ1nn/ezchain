// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useSyncExternalStore } from "react";

import {
	DEFAULT_HOLD_MS,
	getConfirmMode,
	getHoldMs,
	subscribeConfirmMode,
	subscribeHoldMs,
	type ConfirmMode,
} from "@/lib/confirm-mode";

/**
 * The device-local confirm choice. The server snapshot is the documented default, so
 * the server HTML matches the board's default and React swaps in the stored choice
 * after hydration instead of warning about a mismatch.
 */
export function useConfirmMode(): ConfirmMode {
	return useSyncExternalStore(subscribeConfirmMode, getConfirmMode, () => "hold" as const);
}

export function useHoldMs(): number {
	return useSyncExternalStore(subscribeHoldMs, getHoldMs, () => DEFAULT_HOLD_MS);
}
