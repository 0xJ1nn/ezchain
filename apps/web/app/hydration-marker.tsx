"use client";

import { useEffect } from "react";
import { ShortcutsProvider } from "@/lib/shortcuts";

/**
 * Marks the document once React has hydrated the page.
 *
 * Server-rendered controls are visible before their client handlers exist. A click at
 * that moment can be swallowed by the router and do nothing, which makes browser tests
 * flaky on a loaded machine. The attribute gives tests one honest signal to wait for.
 * This is also the app's one global client mount, so the document shortcut provider
 * lives here; it adds no visible content until a shortcut is pressed.
 */
export function HydrationMarker() {
	useEffect(() => {
		document.documentElement.dataset.hydrated = "true";
	}, []);
	return <ShortcutsProvider />;
}
