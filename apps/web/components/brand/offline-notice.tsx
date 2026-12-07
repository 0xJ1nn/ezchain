// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useEffect, useState } from "react";

// Every page needs the same designed offline state. The banner is driven by the
// browser's own online event; it never changes a number or invents a cached value.
export function OfflineNotice() {
	const [offline, setOffline] = useState(false);

	useEffect(() => {
		const update = () => setOffline(!navigator.onLine);
		update();
		window.addEventListener("online", update);
		window.addEventListener("offline", update);
		return () => {
			window.removeEventListener("online", update);
			window.removeEventListener("offline", update);
		};
	}, []);

	if (!offline) return null;
	return (
		<div className="offline-notice" role="status" aria-live="polite" data-testid="offline-notice">
			Offline. Values on this screen are the last answers the API returned; no number is
			refreshed or guessed. Reconnect and retry the read.
		</div>
	);
}
