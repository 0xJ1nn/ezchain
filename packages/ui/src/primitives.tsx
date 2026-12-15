// SPDX-License-Identifier: AGPL-3.0-or-later
// Shared presentational primitives. They carry no data and no I/O: a tone is a
// semantic state (ok, err, warn, info, ghost), never decoration.

import type { ReactNode } from "react";

export type Tone = "default" | "ok" | "err" | "warn" | "info" | "ghost";

function cx(...parts: Array<string | false | null | undefined>) {
	return parts.filter(Boolean).join(" ");
}

export function Badge({
	tone = "default",
	children,
	title,
}: {
	tone?: Tone;
	children: ReactNode;
	title?: string;
}) {
	return (
		<span className={cx("badge", tone !== "default" && tone)} title={title}>
			{children}
		</span>
	);
}

export function LiveDot({ tone = "live" }: { tone?: "live" | "stale" | "dead" }) {
	return <span className={cx("dot-live", tone !== "live" && tone)} />;
}
