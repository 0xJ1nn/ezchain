// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

/** A full market scan takes about five seconds; ask again just after one can finish. */
const REFRESH_AFTER_MS = 7_000;

/**
 * Re-reads the page once after it was given an aged market list. The API answers with the
 * last list and scans behind it, so the next read has the new one. One attempt per
 * observation time: when the scan fails the list keeps its STALE mark and nothing loops.
 */
export function RefreshAged({ observedAt }: { observedAt: string }) {
	const router = useRouter();
	useEffect(() => {
		const timer = window.setTimeout(() => router.refresh(), REFRESH_AFTER_MS);
		return () => window.clearTimeout(timer);
	}, [observedAt, router]);
	return null;
}
