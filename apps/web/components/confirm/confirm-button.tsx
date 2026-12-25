// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useEffect, useRef, useState } from "react";

import { confirmText, type ConfirmMode } from "@/lib/confirm-mode";
import type { ButtonSize, ButtonVariant } from "@/components/ui-hold";

import { useConfirmMode, useHoldMs } from "./use-confirm";
import styles from "./confirm.module.css";

const ARROW = (
	<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
		<path
			d="M4.5 12h15m-6.5-6.5L19.5 12 13 18.5"
			fill="none"
			stroke="currentColor"
			strokeWidth="2"
			strokeLinecap="round"
			strokeLinejoin="round"
		/>
	</svg>
);

function clearTimer(ref: { current: number | null }) {
	if (ref.current !== null) {
		window.clearTimeout(ref.current);
		ref.current = null;
	}
}

/**
 * One confirm key for every deliberate web action. The person's choice in
 * Settings → General → Confirm with decides how it confirms, exactly as the board's
 * `ezHold` does: hold (the default), double tap, slide or single tap. The callback runs
 * only after the gesture completes; a pointer leaving the key it holds, an early release, a lapse of the
 * 2 s second-tap window or a short slide all cancel it.
 *
 * The label is written "Hold to …" and follows the mode. The fill band and the slide
 * are decoration; the requirement itself is enforced here, so reduced motion only
 * drops the movement.
 */
export function ConfirmButton({
	label,
	side = "buy",
	disabled = false,
	onConfirm,
	testId = "hold-submit",
	className = "",
	mode: pinned,
	variant,
	size = "xl",
	block = true,
}: {
	label: string;
	side?: "buy" | "sell";
	disabled?: boolean;
	onConfirm?: () => void | Promise<void>;
	testId?: string;
	/** Extra classes from the surface that owns the key (the ticket's green key). */
	className?: string;
	/** The board pins a key's mode in a few places; nothing in the web app does yet. */
	mode?: ConfirmMode;
	/**
	 * A key outside the ticket keeps its own `.btn` look, so it names its variant,
	 * size and block here. Omitted, the key is the ticket's xl buy/sell key.
	 */
	variant?: ButtonVariant;
	size?: ButtonSize;
	block?: boolean;
}) {
	const storedMode = useConfirmMode();
	const holdMs = useHoldMs();
	const mode = pinned ?? storedMode;
	const ticketKey = variant === undefined;

	const [armed, setArmed] = useState(false);
	const [holding, setHolding] = useState(false);
	const [sliding, setSliding] = useState(false);
	const [offset, setOffset] = useState(0);
	const [progress, setProgress] = useState(0);

	const buttonRef = useRef<HTMLButtonElement>(null);
	const knobRef = useRef<HTMLElement>(null);
	const holdTimer = useRef<number | null>(null);
	const heldByKey = useRef(false);
	const armTimer = useRef<number | null>(null);
	const homeTimer = useRef<number | null>(null);
	const travel = useRef(0);
	const dragOrigin = useRef(0);
	const offsetRef = useRef(0);

	// A mode change drops any gesture in flight; nothing from the old mode may fire.
	useEffect(() => {
		clearTimer(holdTimer);
		clearTimer(armTimer);
		clearTimer(homeTimer);
		offsetRef.current = 0;
		setArmed(false);
		setHolding(false);
		setSliding(false);
		setOffset(0);
		setProgress(0);
	}, [mode]);

	useEffect(
		() => () => {
			clearTimer(holdTimer);
			clearTimer(armTimer);
			clearTimer(homeTimer);
		},
		[],
	);

	function measure(): number {
		const el = buttonRef.current;
		const knob = knobRef.current;
		return el && knob ? el.clientWidth - knob.offsetWidth - 2 * knob.offsetLeft : 0;
	}

	function moveKnob(value: number) {
		offsetRef.current = value;
		setOffset(value);
		setProgress(travel.current ? value / travel.current : 0);
	}

	function startHold(byKey: boolean) {
		if (disabled || holdTimer.current !== null) return;
		heldByKey.current = byKey;
		setHolding(true);
		holdTimer.current = window.setTimeout(() => {
			holdTimer.current = null;
			setHolding(false);
			void onConfirm?.();
		}, holdMs);
	}

	function stopHold() {
		clearTimer(holdTimer);
		setHolding(false);
	}

	// The pointer says nothing about a key that is still down: it can leave because the
	// page moved under it. Releasing the key or losing focus still ends that hold.
	function stopPointerHold() {
		if (!heldByKey.current) stopHold();
	}

	function slideStart(event: React.PointerEvent<HTMLButtonElement>) {
		// While the last slide is still gliding home, the knob's offset is the end
		// of the well: a second press must not read that as another full slide.
		if (disabled || homeTimer.current !== null) return;
		const el = buttonRef.current;
		const knob = knobRef.current;
		if (!el || !knob) return;
		try {
			el.setPointerCapture(event.pointerId);
		} catch {
			// Capture is an optimisation; the handlers below work without it.
		}
		travel.current = measure();
		dragOrigin.current = event.clientX - offsetRef.current;
		setSliding(true);
	}

	function slideMove(event: React.PointerEvent<HTMLButtonElement>) {
		if (!sliding) return;
		moveKnob(Math.max(0, Math.min(travel.current, event.clientX - dragOrigin.current)));
	}

	function slideEnd() {
		if (!sliding) return;
		setSliding(false);
		if (travel.current && offsetRef.current >= travel.current * 0.92) {
			moveKnob(travel.current);
			void onConfirm?.();
			homeTimer.current = window.setTimeout(() => {
				homeTimer.current = null;
				moveKnob(0);
			}, 500);
		} else {
			moveKnob(0);
		}
	}

	function handleClick(event: React.MouseEvent<HTMLButtonElement>) {
		if (disabled) return;
		if (mode === "double") {
			event.preventDefault();
			if (armed) {
				clearTimer(armTimer);
				setArmed(false);
				void onConfirm?.();
				return;
			}
			setArmed(true);
			armTimer.current = window.setTimeout(() => {
				armTimer.current = null;
				setArmed(false);
			}, 2000);
		} else if (mode === "tap") {
			event.preventDefault();
			void onConfirm?.();
		} else if (mode === "slide") {
			event.preventDefault();
		}
	}

	function handleKeyDown(event: React.KeyboardEvent<HTMLButtonElement>) {
		if (event.repeat) return;
		if (mode === "hold") {
			if (event.key === " " || event.key === "Enter") {
				event.preventDefault();
				startHold(true);
			}
			return;
		}
		if (mode !== "slide") return;
		if (event.key === "ArrowRight" || event.key === "ArrowLeft" || event.key === "Home" || event.key === "End") {
			event.preventDefault();
			travel.current = measure();
			const step = travel.current * (event.shiftKey ? 0.25 : 0.1);
			const next =
				event.key === "Home"
					? 0
					: event.key === "End"
						? travel.current
						: event.key === "ArrowRight"
							? Math.min(travel.current, offsetRef.current + step)
							: Math.max(0, offsetRef.current - step);
			moveKnob(next);
		} else if (event.key === " " || event.key === "Enter") {
			event.preventDefault();
			// One confirm per arm: the key is still at the far end while it glides
			// home, so a second press inside those 500 ms would fire again.
			if (homeTimer.current !== null) return;
			if (!travel.current) travel.current = measure();
			moveKnob(travel.current);
			void onConfirm?.();
			homeTimer.current = window.setTimeout(() => {
				homeTimer.current = null;
				moveKnob(0);
			}, 500);
		}
	}

	const shown = confirmText(label, mode, armed);
	const classes = [
		"btn",
		ticketKey ? "xl" : variant !== "default" && variant,
		ticketKey ? "block" : block && "block",
		!ticketKey && size !== "md" && size,
		ticketKey ? styles.key : styles.confirm,
		ticketKey && styles[side],
		mode === "slide" && styles.slide,
		holding && styles.holding,
		armed && styles.tap1,
		sliding && styles.sliding,
		className,
	]
		.filter(Boolean)
		.join(" ");

	return (
		<button
			ref={buttonRef}
			type="button"
			className={classes}
			data-testid={testId}
			data-confirm={mode}
			aria-label={shown}
			aria-keyshortcuts="Space Enter"
			disabled={disabled}
			style={
				{
					"--hold": `${holdMs}ms`,
					"--x": `${offset}px`,
					"--p": progress.toFixed(3),
				} as React.CSSProperties
			}
			onPointerDown={(event) => {
				if (mode === "hold") {
					event.preventDefault();
					startHold(false);
				} else if (mode === "slide") {
					slideStart(event);
				}
			}}
			onPointerMove={mode === "slide" ? slideMove : undefined}
			onPointerUp={() => {
				if (mode === "hold") stopPointerHold();
				else if (mode === "slide") slideEnd();
			}}
			onPointerLeave={() => {
				if (mode === "hold") stopPointerHold();
			}}
			onPointerCancel={() => {
				if (mode === "hold") stopPointerHold();
				else if (mode === "slide") slideEnd();
			}}
			onClick={handleClick}
			onKeyDown={handleKeyDown}
			onKeyUp={(event) => {
				if (mode === "hold" && (event.key === " " || event.key === "Enter")) stopHold();
			}}
			onBlur={() => {
				if (mode === "hold") stopHold();
			}}
		>
			<i className={styles.fill} aria-hidden="true" />
			<span className={styles.label}>{shown}</span>
			{mode === "slide" && (
				<i className={styles.knob} aria-hidden="true" ref={knobRef} data-testid={`${testId}-knob`}>
					{ARROW}
				</i>
			)}
		</button>
	);
}
