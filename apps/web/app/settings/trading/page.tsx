import Link from "next/link";
import { AppShell } from "@/components/shell";
import { ModeBadge } from "@/components/ops";
import { Badge, Panel } from "@/components/ui";
import { webMode } from "@/lib/runtime";
import { ShortcutsRow } from "./shortcuts-row";

export const dynamic = "force-dynamic";

export default function TradingSettingsPage() {
	return (
		<AppShell active="settings">
			<header className="page-head">
				<div className="titles">
					<div className="crumbs">
						<Link href="/settings">Settings</Link> / Trading
					</div>
					<h1>Trading</h1>
					<p className="sub">
						Keyboard shortcuts for the trading workstation. The sheet is also available
						anywhere with the ? key.
					</p>
				</div>
				<div className="page-actions">
					<ModeBadge mode={webMode()} />
					<Link className="btn" href="/settings">
						Settings
					</Link>
				</div>
			</header>

			<Panel
				title="Keyboard shortcuts"
				sub="available across the workstation"
				action={<Badge tone="ghost">reference</Badge>}
				footer="Shortcuts never fire in a text field and none sends an order. A trade still needs the 650 ms hold."
			>
				<ShortcutsRow />
			</Panel>
		</AppShell>
	);
}
