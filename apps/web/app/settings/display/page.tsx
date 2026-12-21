// SPDX-License-Identifier: AGPL-3.0-or-later
import { AppShell } from "@/components/shell";
import { DisplaySettings } from "./display-settings";

export const dynamic = "force-dynamic";

// Settings -> Display: every data section, the fields it shows now and a reset. The
// choices are the same browser-local keys each section's Customize writes.
export default function DisplaySettingsPage() {
	return (
		<AppShell active="settings">
			<header className="page-head">
				<div className="titles">
					<div className="crumbs">System / Settings / Display</div>
					<h1>Display</h1>
					<p className="sub">
						Every data section on this device, with the fields it shows and a reset. A
						section&apos;s Customize control writes the same choice; nothing here is stored
						on the server.
					</p>
				</div>
			</header>
			<DisplaySettings />
		</AppShell>
	);
}
