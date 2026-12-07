// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { usePathname } from "next/navigation";
import { useEffect, useRef } from "react";

import { PHONE_APPROVALS_EVENT } from "@/lib/approvals-api";

// Keyboard and pointer behaviour of the brand shell, in one place. The shell is
// server-rendered; this controller only toggles classes, focus and dialog state.
// Every action is also reachable by mouse or touch.
export function ShellController() {
	const pathname = usePathname();
	const railOverride = useRef(false);

	useEffect(() => {
		const app = document.querySelector<HTMLElement>(".app");
		if (!app) return;

		const railButton = app.querySelector<HTMLElement>("[data-action='rail']");

		// The server renders the expanded label. Hydration must reconcile both the
		// persisted class and the control's name, or a reloaded rail looks collapsed
		// to a keyboard or screen-reader user even though the menu is folded.
		function syncRail(collapsed: boolean) {
			app!.classList.toggle("rail", collapsed);
			if (railButton) {
				railButton.setAttribute("aria-pressed", String(collapsed));
				railButton.setAttribute("aria-label", collapsed ? "Expand menu" : "Collapse menu");
			}
		}

		try {
			syncRail(localStorage.getItem("ezchain.nav.collapsed") === "1");
			app.classList.toggle("noagent", localStorage.getItem("ezchain.agent.open") === "0");
		} catch {
			// Storage can be blocked; the default shell still works.
		}

		function syncThemeLabel(theme: string) {
			const label = theme === "dark" ? "Switch to light theme" : "Switch to dark theme";
			document.querySelectorAll<HTMLElement>("[data-theme-toggle]").forEach((node) => {
				node.setAttribute("aria-label", label);
			});
		}

		function toggleTheme() {
			const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
			document.documentElement.dataset.theme = next;
			syncThemeLabel(next);
			try {
				localStorage.setItem("ezchain.theme", next);
			} catch {
				// Storage is optional.
			}
		}

		syncThemeLabel(document.documentElement.dataset.theme === "light" ? "light" : "dark");

		function onClick(event: MouseEvent) {
			const themeToggle = (event.target as HTMLElement | null)?.closest<HTMLElement>("[data-theme-toggle]");
			if (themeToggle) {
				event.preventDefault();
				toggleTheme();
				return;
			}
			const target = (event.target as HTMLElement | null)?.closest<HTMLElement>("[data-action]");
			if (!target) return;
			const action = target.dataset.action;
			if (action === "rail") {
				if (window.matchMedia("(max-width: 640px)").matches) {
					app!.classList.toggle("drawer");
					return;
				}
				const next = !app!.classList.contains("rail") && !app!.classList.contains("autorail");
				railOverride.current = true;
				app!.classList.remove("autorail");
				syncRail(next);
				try {
					localStorage.setItem("ezchain.nav.collapsed", next ? "1" : "0");
				} catch {
					// Storage is optional.
				}
			} else if (action === "agent") {
				// On a phone the agent surface is the approval sheet and the kill
				// switch, not the docked conversation (#254).
				if (window.matchMedia("(max-width: 640px)").matches) {
					window.dispatchEvent(new CustomEvent(PHONE_APPROVALS_EVENT));
					return;
				}
				const hide = !app!.classList.contains("noagent");
				app!.classList.toggle("noagent", hide);
				try {
					localStorage.setItem("ezchain.agent.open", hide ? "0" : "1");
				} catch {
					// Storage is optional.
				}
			} else if (action === "drawer") {
				app!.classList.toggle("drawer");
			} else if (action === "close-drawer") {
				app!.classList.remove("drawer");
			} else if (action === "popover") {
				const id = target.dataset.popover;
				const menu = id ? document.getElementById(id) : null;
				const wasOpen = menu?.classList.contains("on");
				document.querySelectorAll(".menu.on").forEach((node) => node.classList.remove("on"));
				menu?.classList.toggle("on", !wasOpen);
				target.setAttribute("aria-expanded", String(!wasOpen));
			} else if (action === "close-popover") {
				document.querySelectorAll(".menu.on").forEach((node) => node.classList.remove("on"));
			} else if (action === "dialog") {
				const id = target.dataset.dialog ?? "";
				const dialog = document.getElementById(`dialog-${id}`);
				if (dialog) dialog.removeAttribute("hidden");
			} else if (action === "close-dialog") {
				target.closest(".scrim")?.setAttribute("hidden", "");
			}
		}

		function onKey(event: KeyboardEvent) {
			const key = event.key.toLowerCase();
			const modifier = event.metaKey || event.ctrlKey;
			if (modifier && key === "k") {
				event.preventDefault();
				document.querySelector<HTMLInputElement>(".top input[type='search'], .top .field.search input")?.focus();
			} else if (modifier && key === "j") {
				event.preventDefault();
				document.querySelector<HTMLElement>("[data-action='agent']")?.click();
			} else if (modifier && event.shiftKey && key === "l") {
				event.preventDefault();
				toggleTheme();
			} else if (modifier && key === ",") {
				event.preventDefault();
				window.location.assign("/settings");
			} else if (event.key === "Escape") {
				document.querySelectorAll(".menu.on").forEach((node) => node.classList.remove("on"));
				document.querySelectorAll(".scrim:not([hidden])").forEach((node) => node.setAttribute("hidden", ""));
				app!.classList.remove("drawer");
			}
		}

		document.addEventListener("click", onClick);
		document.addEventListener("keydown", onKey);
		return () => {
			document.removeEventListener("click", onClick);
			document.removeEventListener("keydown", onKey);
		};
	}, []);

	// Trade needs the chart and the ticket width. While the agent panel is docked
	// on a narrower desktop the board folds the menu to its rail on its own; the
	// hamburger still opens the full menu, and the choice is never persisted.
	useEffect(() => {
		const app = document.querySelector<HTMLElement>(".app");
		if (!app) return;
		const railButton = app.querySelector<HTMLElement>("[data-action='rail']");
		railOverride.current = false;
		const apply = () => {
			// classList.remove() re-serialises the class attribute even when the token
			// is absent, and the observer below watches that attribute: writing it back
			// from its own callback would feed itself forever. Only write a real change.
			const auto =
				!railOverride.current &&
				!window.matchMedia("(max-width: 640px)").matches &&
				(pathname === "/trade" || pathname.startsWith("/tokens/")) &&
				!app.classList.contains("noagent") &&
				window.innerWidth < 1680;
			if (app.classList.contains("autorail") !== auto) {
				app.classList.toggle("autorail", auto);
			}
			const collapsed = app.classList.contains("rail") || app.classList.contains("autorail");
			railButton?.setAttribute("aria-pressed", String(collapsed));
			railButton?.setAttribute("aria-label", collapsed ? "Expand menu" : "Collapse menu");
		};
		apply();
		window.addEventListener("resize", apply);
		const observer = new MutationObserver(apply);
		observer.observe(app, { attributes: true, attributeFilter: ["class"] });
		return () => {
			window.removeEventListener("resize", apply);
			observer.disconnect();
		};
	}, [pathname]);

	return null;
}
