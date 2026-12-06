// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useEffect, useState } from "react";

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

export function ThemeToggle() {
	const [theme, setTheme] = useState<Theme>("dark");

	useEffect(() => {
		let current: Theme = "dark";
		try {
			current = document.documentElement.dataset.theme === "light" ? "light" : "dark";
		} catch {
			current = "dark";
		}
		setTheme(current);
	}, []);

	function toggle() {
		const next: Theme = theme === "dark" ? "light" : "dark";
		setTheme(next);
		try {
			document.documentElement.dataset.theme = next;
		} catch {
			// A blocked DOM must not break the control.
		}
		try {
			window.localStorage.setItem(STORAGE_KEY, next);
		} catch {
			// A blocked storage API must not break navigation.
		}
	}

	return (
		<button
			type="button"
			className="icon-btn"
			data-testid="theme-toggle"
			aria-pressed={theme === "dark"}
			aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
			title={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
			onClick={toggle}
		>
			<span aria-hidden="true">{theme === "dark" ? "☀" : "☾"}</span>
		</button>
	);
}
