// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { AppShell } from "@/components/shell";
import { ModeBadge } from "@/components/ops";
import { Panel } from "@/components/ui";
import { MODE_STATEMENT } from "@/lib/mode-copy";
import { webMode } from "@/lib/runtime";
import { PinSettingsForm } from "./pin-form";
import styles from "./pin-form.module.css";

export const dynamic = "force-dynamic";

export default function SecuritySettingsPage() {
	const mode = webMode();

	return (
		<AppShell active="settings">
			<header className="page-head">
				<div className="titles">
					<div className="crumbs">System / Settings / Security</div>
					<h1>Security</h1>
					<p className="sub">
						The optional PIN, off by default. When it is set it is asked on approvals, when
						Bypass is turned on, and for real-mode actions. The API stores only a salted
						hash; it is never shown again and never kept in this browser. {MODE_STATEMENT}
					</p>
				</div>
				<div className="page-actions">
					<ModeBadge mode={mode} />
					<Link className="btn" href="/settings">
						Settings
					</Link>
				</div>
			</header>

			<div className={styles.pane} data-testid="security-pane">
				<h2 className={styles.paneTitle}>Security</h2>
				<Panel flush>
					<PinSettingsForm />
				</Panel>
			</div>
		</AppShell>
	);
}
