// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useEffect } from "react";

const NUMBERISH = /[$€£¥]?\d|\d%/;

function mark(root: ParentNode) {
	const nodes = root.querySelectorAll<HTMLElement>(
		".num, .mono, [data-num], td, th, dd, dt, .kpi-value, .stat-value, [class*='price'], [class*='amount'], [class*='value']",
	);
	for (const node of nodes) {
		if (node.dataset.fixtureOrigin === "fixture") continue;
		const text = node.textContent?.trim() ?? "";
		if (NUMBERISH.test(text)) node.dataset.fixtureOrigin = "fixture";
	}
}

export function FixtureOriginMarker() {
	useEffect(() => {
		if (document.documentElement.dataset.mode !== "fixture") return;
		mark(document);
		const observer = new MutationObserver(() => mark(document));
		observer.observe(document.body, { subtree: true, childList: true, characterData: true });
		return () => observer.disconnect();
	}, []);
	return null;
}
