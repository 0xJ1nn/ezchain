"use client";

import { useEffect, useState } from "react";
import styles from "./shortcuts.module.css";

/**
 * Document shortcuts for the trading workstation. They only move focus or change
 * which control is selected: no key places an order, and the trade key keeps its
 * own 650 ms hold. Every shortcut stays out of text fields, and a shortcut whose
 * surface is not mounted says so instead of pretending to act.
 */

export const DEFAULT_QUICK_BUY_PRESETS = [25, 100, 250, 500] as const;

export const SHORTCUTS = [
	{ keys: ["B"], action: "buy" },
	{ keys: ["S"], action: "sell" },
	{ keys: ["1–4"], action: "quick-buy presets" },
	{ keys: ["E"], action: "exits" },
	{ keys: ["⌘K"], action: "search" },
	{ keys: ["⌘J"], action: "agent" },
	{ keys: ["⇧⌘K"], action: "kill switch" },
] as const;

const OPEN_EVENT = "ezchain:shortcuts-open";
const SIDE_EVENT = "ezchain:trade-side";
const PRESET_EVENT = "ezchain:trade-preset";
const AGENT_EVENT = "ezchain:agent-toggle";

function dispatchWithFeedback(name: string, detail?: unknown): boolean {
	const event = new CustomEvent(name, { detail, cancelable: true });
	window.dispatchEvent(event);
	return event.defaultPrevented;
}

function isTextTarget(target: EventTarget | null): boolean {
	const node = target as HTMLElement | null;
	return Boolean(node && (node.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(node.tagName)));
}

function focusExits(): boolean {
	const input = document.querySelector<HTMLElement>('[data-testid="exit-stop-input"]');
	if (!input) return false;
	input.scrollIntoView({ block: "center" });
	input.focus();
	return true;
}

export function ShortcutsProvider() {
	const [open, setOpen] = useState(false);
	const [notice, setNotice] = useState<string | null>(null);

	useEffect(() => {
		const timer = { current: 0 };
		function announce(text: string) {
			setNotice(text);
			window.clearTimeout(timer.current);
			timer.current = window.setTimeout(() => setNotice(null), 3200);
		}

		function onKey(event: KeyboardEvent) {
			if (event.defaultPrevented || isTextTarget(event.target)) return;
			const key = event.key;
			const mod = event.metaKey || event.ctrlKey;

			if (key === "?" || (key === "/" && event.shiftKey)) {
				event.preventDefault();
				setOpen((current) => !current);
				return;
			}
			if (key === "Escape") {
				setOpen(false);
				return;
			}
			if (mod && event.shiftKey && (key === "k" || key === "K")) {
				// The kill switch owns its own confirmation dialog.
				return;
			}
			if (mod && event.shiftKey) return;
			if (mod && (key === "k" || key === "K")) {
				const search = document.querySelector<HTMLInputElement>('form[role="search"] input[type="search"]');
				if (search) {
					event.preventDefault();
					search.focus();
					search.select();
				}
				return;
			}
			if (mod && (key === "j" || key === "J")) {
				event.preventDefault();
				if (!dispatchWithFeedback(AGENT_EVENT)) announce("The agent panel is not available in this build.");
				return;
			}
			if (mod || event.altKey) return;

			if (key === "b" || key === "B") {
				event.preventDefault();
				if (!dispatchWithFeedback(SIDE_EVENT, { side: "buy" })) announce("Open a trade to use this shortcut.");
				return;
			}
			if (key === "s" || key === "S") {
				event.preventDefault();
				if (!dispatchWithFeedback(SIDE_EVENT, { side: "sell" })) announce("Open a trade to use this shortcut.");
				return;
			}
			if (/^[1-4]$/.test(key)) {
				event.preventDefault();
				if (!dispatchWithFeedback(PRESET_EVENT, { index: Number(key) - 1 })) {
					announce("Open a trade to use this shortcut.");
				}
				return;
			}
			if (key === "e" || key === "E") {
				event.preventDefault();
				if (!focusExits()) announce("Open a trade to use this shortcut.");
			}
		}

		function onOpen() {
			setOpen(true);
		}

		document.addEventListener("keydown", onKey);
		window.addEventListener(OPEN_EVENT, onOpen);
		document.documentElement.dataset.shortcutsReady = "true";
		return () => {
			document.removeEventListener("keydown", onKey);
			window.removeEventListener(OPEN_EVENT, onOpen);
			window.clearTimeout(timer.current);
			delete document.documentElement.dataset.shortcutsReady;
		};
	}, []);

	return (
		<>
			{open && (
				<div className={styles.scrim} onMouseDown={() => setOpen(false)}>
					<div
						className={styles.dialog}
						role="dialog"
						aria-modal="true"
						aria-labelledby="shortcuts-title"
						data-testid="shortcuts-sheet"
						onMouseDown={(event) => event.stopPropagation()}
					>
						<div className={styles.header}>
							<h2 id="shortcuts-title">Keyboard shortcuts</h2>
							<button type="button" className="btn sm" onClick={() => setOpen(false)}>Close</button>
						</div>
						<div className={styles.body}>
							<ul className={styles.list}>
								{SHORTCUTS.map((shortcut) => (
									<li key={shortcut.action}>
										<span className={styles.keys}>
											{shortcut.keys.map((key) => (
												<kbd key={key} className={styles.kbd}>{key}</kbd>
											))}
										</span>
										<span>{shortcut.action}</span>
									</li>
								))}
							</ul>
							<p className={styles.note}>
								Shortcuts never fire in a text field, and none sends an order. Trades still need
								the 650 ms hold.
							</p>
						</div>
					</div>
				</div>
			)}
			{notice && (
				<div className={styles.announcement} role="status" data-testid="shortcuts-notice">
					{notice}
				</div>
			)}
		</>
	);
}

export function openShortcuts() {
	window.dispatchEvent(new CustomEvent(OPEN_EVENT));
}
