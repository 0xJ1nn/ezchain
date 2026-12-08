// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { Icon } from "./icon";
import { Logo } from "./logo";
import { SidebarCount } from "./sidebar-count";

// The side menu matches the board's shell. Counts come from real sources: a
// count that was not read is unknown, never zero, and no badge is drawn for it.
const nav = [
	{ id: "home", href: "/", label: "Home", icon: "home" },
	{ id: "markets", href: "/markets", label: "Markets", icon: "stats-chart" },
	{ id: "trade", href: "/trade", label: "Trade", icon: "swap-horizontal" },
	{ id: "watchlist", href: "/watchlist", label: "Watchlist", icon: "star", countKey: "watchlist" },
	{ id: "portfolio", href: "/portfolio", label: "Portfolio", icon: "pie-chart", countKey: "portfolio" },
	{ id: "wallets", href: "/wallets", label: "Wallets", icon: "wallet", countKey: "wallets" },
	{ id: "exits", href: "/exits", label: "Exits", icon: "shield-checkmark", countKey: "exits" },
	{ id: "automate", href: "/automate", label: "Automate", icon: "flash", countKey: "automate" },
];

const groups: Record<string, string> = {
	dashboard: "home",
	launches: "markets",
	signals: "markets",
	tokens: "markets",
	markets: "markets",
	trade: "trade",
	watchlist: "watchlist",
	portfolio: "portfolio",
	positions: "portfolio",
	performance: "portfolio",
	ledger: "portfolio",
	reports: "portfolio",
	wallets: "wallets",
	exits: "exits",
	automate: "automate",
	strategies: "automate",
	backtests: "automate",
	alerts: "automate",
	automations: "automate",
};

export type SidebarCounts = Partial<Record<"watchlist" | "portfolio" | "wallets" | "exits" | "automate", number | null>>;

export function Sidebar({
	active,
	version: _version,
	counts,
}: {
	active: string;
	version?: string;
	counts?: SidebarCounts;
}) {
	const current = groups[active] ?? active;
	return (
		<aside className="sidenav sidebar" aria-label="Menu">
			<Link className="lg" href="/" aria-label="ezCHAIN home">
				<span className="logo-full">
					<Logo size={17} />
				</span>
				<span className="logo-mark">
					<Logo size={17} />
				</span>
			</Link>
			<nav className="sidebar" aria-label="Primary navigation">
				<div id="primary-navigation-items">
					{nav.map((item) => {
						const on = current === item.id;
						const count = item.countKey ? counts?.[item.countKey as keyof SidebarCounts] : undefined;
						return (
							<Link
								key={item.id}
								className={`nav-i${on ? " on" : ""}`}
								href={item.href}
								data-tip={item.label}
								aria-label={
									typeof count === "number" && count > 0
										? `${item.label} ${count}`
										: item.label
								}
								aria-current={on ? "page" : undefined}
							>
								<Icon name={item.icon} />
								{/* The count is part of the link's text, so the visible text and
								    the label stay one string for the a11y name check. */}
								<span>{typeof count === "number" && count > 0 ? `${item.label} ` : item.label}</span>
								{item.countKey ? <SidebarCount id={item.countKey} value={count} /> : null}
							</Link>
						);
					})}
				</div>
				<div className="ft">
					<Link
						className={`nav-i${current === "settings" ? " on" : ""}`}
						href="/settings"
						data-tip="Settings"
						aria-label="Settings"
						aria-keyshortcuts="Meta+,"
					>
						<Icon name="settings" />
						<span>Settings</span>
					</Link>
					<button
						type="button"
						className="nav-i risk"
						data-action="dialog"
						data-dialog="risk"
						data-tip="Risk notice"
						aria-label="Risk notice"
					>
						<Icon name="warning" />
						<span>Risk notice</span>
					</button>
				</div>
			</nav>
		</aside>
	);
}
