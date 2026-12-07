// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useEffect, useRef, useState } from "react";

import { Badge } from "@/components/ui";
import {
	CONFIRM_MODE_LABEL,
	CONFIRM_MODES,
	HOLD_MS_OPTIONS,
	setConfirmMode,
	setHoldMs,
	type ConfirmMode,
} from "@/lib/confirm-mode";

import { ConfirmButton } from "./confirm-button";
import { useConfirmMode, useHoldMs } from "./use-confirm";
import styles from "./confirm.module.css";

const MODE_LABELS: ReadonlyArray<readonly [ConfirmMode, string]> = CONFIRM_MODES.map(
	(mode) => [mode, CONFIRM_MODE_LABEL[mode]] as const,
);

/**
 * Settings → General → Confirm with, the board's own row. One choice applies to every
 * confirm key at once. Single tap is offered only through the warning dialog, whose
 * text and whose confirm key are the board's: the mode changes when that key completes,
 * not when the option is pressed.
 */
export function ConfirmSetting() {
	const mode = useConfirmMode();
	const holdMs = useHoldMs();
	const [warningOpen, setWarningOpen] = useState(false);
	const dialogRef = useRef<HTMLDivElement>(null);
	const tapOptionRef = useRef<HTMLButtonElement>(null);

	useEffect(() => {
		if (!warningOpen) return;
		const dialog = dialogRef.current;
		if (!dialog) return;
		const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;

		// The rest of the page is inert while the warning is open, so neither Tab nor
		// a pointer can reach the controls behind it.
		const inerted: HTMLElement[] = [];
		let node: HTMLElement | null = dialog;
		while (node?.parentElement) {
			const parent: HTMLElement = node.parentElement;
			for (const sibling of Array.from(parent.children)) {
				if (sibling === node || !(sibling instanceof HTMLElement)) continue;
				if (sibling.hasAttribute("inert")) continue;
				sibling.setAttribute("inert", "");
				inerted.push(sibling);
			}
			node = parent;
		}
		dialog.focus();

		const focusable = () =>
			Array.from(
				dialog.querySelectorAll<HTMLElement>(
					'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
				),
			).filter((element) => element.offsetWidth > 0 || element.offsetHeight > 0);

		const onKey = (event: KeyboardEvent) => {
			if (event.key === "Escape") {
				event.preventDefault();
				setWarningOpen(false);
				return;
			}
			if (event.key !== "Tab") return;
			const items = focusable();
			if (items.length === 0) {
				event.preventDefault();
				dialog.focus();
				return;
			}
			const first = items[0];
			const last = items[items.length - 1];
			const active = document.activeElement;
			const outside = !dialog.contains(active);
			if (event.shiftKey ? active === first || active === dialog || outside : active === last || outside) {
				event.preventDefault();
				(event.shiftKey ? last : first).focus();
			}
		};
		document.addEventListener("keydown", onKey, true);
		return () => {
			document.removeEventListener("keydown", onKey, true);
			for (const element of inerted) element.removeAttribute("inert");
			if (dialog.contains(document.activeElement) || document.activeElement === document.body) {
				opener?.focus();
			}
		};
	}, [warningOpen]);

	function closeWarning() {
		setWarningOpen(false);
		tapOptionRef.current?.focus();
	}

	function choose(next: ConfirmMode) {
		if (next === mode) return;
		if (next === "tap") {
			setWarningOpen(true);
			return;
		}
		setConfirmMode(next);
	}

	return (
		<div className={styles.rows}>
			<div className={styles.row}>
				<div className={styles.rowText}>
					<b>Confirm with</b>
					<span>How every trade key, approval and final step confirms. Applies everywhere at once.</span>
				</div>
				<div className={styles.rowControl}>
					<div className={styles.seg} role="group" aria-label="Confirm with">
						{MODE_LABELS.map(([value, text]) => (
							<button
								key={value}
								ref={value === "tap" ? tapOptionRef : undefined}
								type="button"
								className={mode === value ? styles.segOn : styles.segOption}
								aria-pressed={mode === value}
								data-testid={`confirm-mode-${value}`}
								onClick={() => choose(value)}
							>
								{text}
							</button>
						))}
					</div>
				</div>
			</div>

			{mode === "hold" ? (
				<div className={styles.row} data-testid="confirm-second-row">
					<div className={styles.rowText}>
						<b>Hold time</b>
						<span>How long a trade key or an approval must be held</span>
					</div>
					<div className={styles.rowControl}>
						<div className={styles.seg} role="group" aria-label="Hold time">
							{HOLD_MS_OPTIONS.map((ms) => (
								<button
									key={ms}
									type="button"
									className={holdMs === ms ? styles.segOn : styles.segOption}
									aria-pressed={holdMs === ms}
									data-testid={`confirm-hold-ms-${ms}`}
									onClick={() => setHoldMs(ms)}
								>
									{ms} ms
								</button>
							))}
						</div>
					</div>
				</div>
			) : mode === "double" ? (
				<div className={styles.row} data-testid="confirm-second-row">
					<div className={styles.rowText}>
						<b>Second tap</b>
						<span>The key waits 2 s for the second tap, then disarms</span>
					</div>
					<div className={styles.rowControl}>
						<Badge tone="ghost">2 s</Badge>
					</div>
				</div>
			) : mode === "slide" ? (
				<div className={styles.row} data-testid="confirm-second-row">
					<div className={styles.rowText}>
						<b>Slide</b>
						<span>Drag the knob to the far end. Let go early and nothing happens.</span>
					</div>
					<div className={styles.rowControl}>
						<Badge tone="ghost">To the end</Badge>
					</div>
				</div>
			) : (
				<div className={styles.row} data-testid="confirm-second-row">
					<div className={styles.rowText}>
						<b>No second check</b>
						<span>One press acts. Your risk limits and the kill switch still apply.</span>
					</div>
					<div className={styles.rowControl}>
						<Badge tone="warn">Single tap</Badge>
					</div>
				</div>
			)}

			{warningOpen && (
				<div
					className={styles.scrim}
					onPointerDown={(event) => {
						if (event.target === event.currentTarget) closeWarning();
					}}
				>
					<div
						ref={dialogRef}
						className={styles.dialog}
						role="dialog"
						aria-modal="true"
						aria-labelledby="confirm-tap-title"
						tabIndex={-1}
						data-testid="confirm-tap-dialog"
					>
						<div className={styles.dialogHead}>
							<h3 id="confirm-tap-title">Confirm with a single tap?</h3>
							<button
								type="button"
								className="btn sm ghost"
								aria-label="Close"
								onClick={closeWarning}
							>
								×
							</button>
						</div>
						<div className={styles.dialogBody}>
							<p>
								Every trade key, approval and final step will act on one press, with no second
								check: Buy and Sell, the sell menu, arming exits, agent approvals, turning on
								Bypass and clearing memory.
							</p>
							<ul>
								<li>A stray tap or a press in your pocket can place a trade.</li>
								<li>Your risk limits and the kill switch still apply.</li>
								<li>You can switch back in Settings → General at any time.</li>
							</ul>
						</div>
						<div className={styles.dialogFoot}>
							<ConfirmButton
								label="Hold to switch to single tap"
								side="sell"
								testId="confirm-tap-accept"
								onConfirm={() => {
									setConfirmMode("tap");
									setWarningOpen(false);
								}}
							/>
						</div>
					</div>
				</div>
			)}
		</div>
	);
}
