// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type {
	KeyboardEvent as ReactKeyboardEvent,
	PointerEvent as ReactPointerEvent,
	ReactNode,
} from "react";

function cx(...parts: Array<string | false | null | undefined>) {
	return parts.filter(Boolean).join(" ");
}

// Port of ezHold from the brand board. The fill grows over `ms` while the key is
// held; releasing early drains it and confirms nothing. The default is 650 ms.
export function useHold(ms = 650, onDone?: () => void) {
	const [holding, setHolding] = useState(false);
	const [done, setDone] = useState(false);
	const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
	const reset = useRef<ReturnType<typeof setTimeout> | null>(null);
	const callback = useRef(onDone);
	callback.current = onDone;

	const stop = useCallback(() => {
		if (timer.current) clearTimeout(timer.current);
		timer.current = null;
		setHolding(false);
	}, []);

	useEffect(() => {
		return () => {
			if (timer.current) clearTimeout(timer.current);
			if (reset.current) clearTimeout(reset.current);
		};
	}, []);

	const begin = useCallback(
		(button: HTMLButtonElement) => {
			if (button.disabled || timer.current) return;
			setHolding(true);
			timer.current = setTimeout(() => {
				timer.current = null;
				setHolding(false);
				setDone(true);
				callback.current?.();
				reset.current = setTimeout(() => setDone(false), 1600);
			}, ms);
		},
		[ms],
	);

	const onPointerDown = useCallback(
		(event: ReactPointerEvent<HTMLButtonElement>) => {
			event.currentTarget.setPointerCapture?.(event.pointerId);
			begin(event.currentTarget);
		},
		[begin],
	);

	// Space and Enter are held exactly like the pointer. Preventing the default
	// stops the browser's synthetic click from acting as a second, instant confirm.
	const onKeyDown = useCallback(
		(event: ReactKeyboardEvent<HTMLButtonElement>) => {
			if (event.key !== " " && event.key !== "Enter") return;
			event.preventDefault();
			if (event.repeat) return;
			begin(event.currentTarget);
		},
		[begin],
	);

	const onKeyUp = useCallback(
		(event: ReactKeyboardEvent<HTMLButtonElement>) => {
			if (event.key !== " " && event.key !== "Enter") return;
			event.preventDefault();
			stop();
		},
		[stop],
	);

	return {
		holding,
		done,
		bind: {
			onPointerDown,
			onPointerUp: stop,
			onPointerCancel: stop,
			onPointerLeave: stop,
			onKeyDown,
			onKeyUp,
			onBlur: stop,
		},
	};
}

export type ButtonVariant =
	| "default"
	| "primary"
	| "buy"
	| "sell"
	| "agent"
	| "ghost"
	| "danger";

export type ButtonSize = "sm" | "md" | "lg" | "xl";

function classes(
	variant: ButtonVariant,
	size: ButtonSize,
	block: boolean,
	extra?: string,
) {
	return cx(
		"btn",
		variant !== "default" && variant,
		size !== "md" && size,
		block && "block",
		extra,
	);
}

export function HoldButton({
	children,
	sub,
	variant = "buy",
	size = "xl",
	block = false,
	disabled = false,
	ms = 650,
	onConfirm,
	className,
}: {
	children: ReactNode;
	sub?: ReactNode;
	variant?: ButtonVariant;
	size?: ButtonSize;
	block?: boolean;
	disabled?: boolean;
	ms?: number;
	onConfirm?: () => void;
	className?: string;
}) {
	const { holding, done, bind } = useHold(ms, onConfirm);
	return (
		<button
			type="button"
			disabled={disabled}
			className={classes(variant, size, block, cx(holding && "holding", done && "done", className))}
			style={{ "--hold": `${ms}ms` } as React.CSSProperties}
			aria-keyshortcuts="Space Enter"
			{...bind}
		>
			<i className="fill" aria-hidden="true" />
			{done ? (
				<>
					<svg className="check" viewBox="0 0 24 24" aria-hidden="true">
						<path
							d="m5 12.5 4.5 4.5L19 7.5"
							fill="none"
							stroke="currentColor"
							strokeWidth="2.4"
							strokeLinecap="round"
							strokeLinejoin="round"
						/>
					</svg>
					Filled
				</>
			) : (
				<>
					<b>{children}</b>
					{sub && <span className="sub">{sub}</span>}
				</>
			)}
		</button>
	);
}

// First press arms a four-second drain; a second press inside it acts.
export function ConfirmButton({
	children,
	onConfirm,
	variant = "danger",
	size = "lg",
	block = false,
	disabled = false,
}: {
	children: ReactNode;
	onConfirm: () => void;
	variant?: ButtonVariant;
	size?: ButtonSize;
	block?: boolean;
	disabled?: boolean;
}) {
	const [armed, setArmed] = useState(false);
	const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

	useEffect(() => {
		return () => {
			if (timer.current) clearTimeout(timer.current);
		};
	}, []);

	function click() {
		if (armed) {
			if (timer.current) clearTimeout(timer.current);
			timer.current = null;
			setArmed(false);
			onConfirm();
			return;
		}
		setArmed(true);
		timer.current = setTimeout(() => {
			timer.current = null;
			setArmed(false);
		}, 4000);
	}

	return (
		<button
			type="button"
			disabled={disabled}
			className={classes(variant, size, block, armed ? "armed" : undefined)}
			onClick={click}
		>
			{armed ? "Press again to confirm · 4 s" : children}
		</button>
	);
}

// Port of ezLiquid from the board. One pill sits under the selected item of
// every segmented control, tab row and nav; it slides on the liquid curve and
// stretches as it travels. The pill paints the selection, so the item goes clear.
const LIQUID_HOSTS =
	".seg:not(.side), .tabs, .board-nav, .sidenav #primary-navigation-items, .mtabs, .switch, .lg-flow";

function attachLiquid(host: HTMLElement) {
	if (host.classList.contains("lg-host")) return () => {};
	const pill = document.createElement("span");
	pill.className = "lg-pill still";
	pill.setAttribute("aria-hidden", "true");
	pill.innerHTML = "<i></i>";
	host.classList.add("lg-host");
	host.append(pill);

	let last: Element | null = null;
	let hidden = true;
	const place = () => {
		if (pill.parentNode !== host) host.append(pill);
		const on = Array.from(host.children).find(
			(child) => child !== pill && child.matches(".on, .here, [aria-current='page']"),
		) as HTMLElement | undefined;
		if (!on || !on.offsetWidth) {
			pill.style.opacity = "0";
			hidden = true;
			last = null;
			return;
		}
		if (hidden) pill.classList.add("still");
		const radius = getComputedStyle(on).borderRadius;
		pill.style.borderRadius = radius && radius !== "0px" ? radius : "999px";
		pill.style.width = `${on.offsetWidth}px`;
		pill.style.height = `${on.offsetHeight}px`;
		pill.style.transform = `translate(${on.offsetLeft}px, ${on.offsetTop}px)`;
		pill.style.opacity = "1";
		if (last && last !== on) {
			pill.classList.remove("go");
			void pill.offsetWidth;
			pill.classList.add("go");
		}
		if (hidden) {
			hidden = false;
			requestAnimationFrame(() =>
				requestAnimationFrame(() => pill.classList.remove("still")),
			);
		}
		last = on;
	};

	const attributes = new MutationObserver(() => requestAnimationFrame(place));
	attributes.observe(host, {
		attributes: true,
		childList: true,
		subtree: true,
		attributeFilter: ["class", "aria-current"],
	});
	const resize =
		typeof ResizeObserver === "undefined" ? null : new ResizeObserver(() => place());
	resize?.observe(host);
	document.fonts?.ready.then(place).catch(() => {});
	place();
	requestAnimationFrame(() =>
		requestAnimationFrame(() => {
			pill.classList.remove("still");
			host.classList.add("lg-ready");
		}),
	);

	return () => {
		attributes.disconnect();
		resize?.disconnect();
		pill.remove();
		host.classList.remove("lg-host", "lg-ready");
	};
}

export function useLiquid<T extends HTMLElement = HTMLElement>() {
	const ref = useRef<T | null>(null);
	useEffect(() => {
		const host = ref.current;
		if (!host) return;
		return attachLiquid(host);
	}, []);
	return ref;
}

// The shell mounts one of these so every host on the page gets a pill, including
// the ones rendered by other surfaces. Individual components can use useLiquid
// directly when they own their host.
export function LiquidPills() {
	useEffect(() => {
		const attached = new Map<HTMLElement, () => void>();
		const scan = (root: ParentNode) => {
			root.querySelectorAll<HTMLElement>(LIQUID_HOSTS).forEach((host) => {
				if (!attached.has(host)) attached.set(host, attachLiquid(host));
			});
		};
		scan(document);
		const added = new MutationObserver((records) => {
			for (const record of records) {
				for (const node of record.addedNodes) {
					if (node.nodeType === 1 && (node as Element).querySelectorAll) {
						scan(node as Element);
					}
				}
			}
		});
		added.observe(document.body, { childList: true, subtree: true });
		return () => {
			added.disconnect();
			attached.forEach((cleanup) => cleanup());
		};
	}, []);
	return null;
}
