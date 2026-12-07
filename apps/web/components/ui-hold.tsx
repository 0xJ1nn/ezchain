// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useEffect } from "react";

export type ButtonVariant =
	| "default"
	| "primary"
	| "buy"
	| "sell"
	| "agent"
	| "ghost"
	| "danger";

export type ButtonSize = "sm" | "md" | "lg" | "xl";

// First press arms a four-second drain; a second press inside it acts.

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

// The shell mounts one of these so every host on the page gets a pill, including
// the ones rendered by other surfaces.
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
