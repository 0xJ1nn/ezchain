// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { AppShell } from "@/components/shell";
import { Panel } from "@/components/ui";

const galleries = [
	{ href: "/components", title: "Components", note: "The primitives the product uses, with fixture strings." },
	{ href: "/states", title: "States", note: "Loading, empty, error, offline and degraded layouts." },
	{ href: "/mobile", title: "Phone", note: "Responsive reference at phone width." },
	{ href: "/more", title: "More & reference", note: "The full navigation index." },
];

export default function GalleryPage() {
	return (
		<AppShell active="settings">
			<header className="ph">
				<h1>Reference galleries</h1>
			</header>
			<Panel title="In-app references" sub="reachable from Settings → Developer only">
				<div className="grid2">
					{galleries.map((item) => (
						<Link className="card" href={item.href} key={item.href}>
							<b>{item.title}</b>
							<p className="small muted">{item.note}</p>
						</Link>
					))}
				</div>
				<p className="note mt-12">Wireframe sources live in the repository design tree; they are not served as product pages.</p>
			</Panel>
		</AppShell>
	);
}
