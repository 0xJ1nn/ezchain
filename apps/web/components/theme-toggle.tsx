// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useEffect } from "react";

const STORAGE_KEY = "ezchain.theme";

type Theme = "dark" | "light";

// Replaces the inline bootstrap: no app-authored script runs before hydration,
// so a nonce-based CSP never has to allow inline script execution.
export function ThemeBootstrap() {
	useEffect(() => {
		let theme: Theme = "dark";
		try {
			const stored = window.localStorage.getItem(STORAGE_KEY);
			theme =
				stored === "dark" || stored === "light"
					? stored
					: window.matchMedia("(prefers-color-scheme: light)").matches
						? "light"
						: "dark";
		} catch {
			theme = "dark";
		}
		document.documentElement.dataset.theme = theme;
	}, []);
	return null;
}

