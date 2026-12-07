// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useEffect, useState } from "react";
import { readWatchlist } from "@/lib/watchlist";

export function SidebarCount({
	id,
	value,
}: {
	id: string;
	value?: number | null;
}) {
	const [watchlistCount, setWatchlistCount] = useState<number | null>(null);

	useEffect(() => {
		if (id !== "watchlist") return;
		const read = () => setWatchlistCount(readWatchlist().length);
		read();
		window.addEventListener("storage", read);
		window.addEventListener("ezchain:watchlist", read as EventListener);
		return () => {
			window.removeEventListener("storage", read);
			window.removeEventListener("ezchain:watchlist", read as EventListener);
		};
	}, [id]);

	const count = id === "watchlist" ? watchlistCount : value;
	// Hide the badge when the count is unknown, and hide zero so an empty section
	// does not read as a board sample number. The board shows counts only where real.
	if (typeof count !== "number" || !Number.isFinite(count) || count <= 0) return null;
	return <span className="n">{count}</span>;
}
