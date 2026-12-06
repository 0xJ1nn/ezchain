// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { AppShell } from "@/components/shell";
import { Panel } from "@/components/ui";
import { referenceSurfacesEnabled } from "@/lib/runtime";

export default function NotFound() {
	return (
		<AppShell active="">
			<header className="page-head">
				<div className="titles">
					<div className="crumbs">404</div>
					<h1>Not found</h1>
					<p className="sub">
						That route is not in the wireframe manifest. Check the screen map or go back to
						the dashboard.
					</p>
				</div>
			</header>
			<Panel title="Nothing here" sub="404">
				<div className="row">
					<Link className="btn primary" href="/">
						Dashboard
					</Link>
					{/* The state gallery is design documentation; it only exists in development. */}
					{referenceSurfacesEnabled() && (
						<Link className="btn" href="/states">
							State gallery
						</Link>
					)}
				</div>
			</Panel>
		</AppShell>
	);
}
