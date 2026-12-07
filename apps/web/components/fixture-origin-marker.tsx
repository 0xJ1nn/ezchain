// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useEffect } from "react";

const NUMBERISH = /[$€£¥]?\d|\d%/;

// React tags every element it has hydrated (or created) with an internal fiber key. A server-rendered node inside a
// Suspense boundary that has not hydrated yet has none; writing an attribute to it makes React report a hydration
// mismatch (#726), so such nodes are left for a later pass.
function hydrated(node: HTMLElement): boolean {
	for (const key in node) if (key.startsWith("__reactFiber$")) return true;
	return false;
}

// Marks what it can and returns whether any numeric node was skipped because it is not hydrated yet.
function mark(root: ParentNode): boolean {
	const nodes = root.querySelectorAll<HTMLElement>(
		".num, .mono, [data-num], td, th, dd, dt, .kpi-value, .stat-value, [class*='price'], [class*='amount'], [class*='value']",
	);
	let pending = false;
	for (const node of nodes) {
		if (node.dataset.fixtureOrigin === "fixture") continue;
		const text = node.textContent?.trim() ?? "";
		if (!NUMBERISH.test(text)) continue;
		if (!hydrated(node)) {
			pending = true;
			continue;
		}
		node.dataset.fixtureOrigin = "fixture";
		// The mode travels with the number too, so a reader (or a test) never has to
		// infer it from the page banner.
		node.dataset.mode = "fixture";
	}
	return pending;
}

export function FixtureOriginMarker() {
	useEffect(() => {
		if (document.documentElement.dataset.mode !== "fixture") return;
		let frame = 0;
		// Boundary hydration changes no DOM, so the observer cannot see it: re-check each frame while nodes wait.
		const run = () => {
			frame = 0;
			if (mark(document)) frame = requestAnimationFrame(run);
		};
		run();
		const observer = new MutationObserver(() => {
			if (frame === 0) run();
		});
		observer.observe(document.body, { subtree: true, childList: true, characterData: true });
		return () => {
			observer.disconnect();
			if (frame !== 0) cancelAnimationFrame(frame);
		};
	}, []);
	return null;
}
