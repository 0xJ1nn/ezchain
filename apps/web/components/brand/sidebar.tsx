// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { Icon } from "./icon";
import { Logo } from "./logo";

// The app map's side menu. Counts are deliberately absent: the board's numbers
// are sample data and must never be presented as account facts in a normal run.
const nav = [
	{ id: "home", href: "/", label: "Home", icon: "home" },
	{ id: "markets", href: "/markets", label: "Markets", icon: "stats-chart" },
	{ id: "trade", href: "/trade", label: "Trade", icon: "swap-horizontal" },
	{ id: "watchlist", href: "/watchlist", label: "Watchlist", icon: "star" },
	{ id: "portfolio", href: "/portfolio", label: "Portfolio", icon: "pie-chart" },
	{ id: "wallets", href: "/wallets", label: "Wallets", icon: "wallet" },
	{ id: "exits", href: "/exits", label: "Exits", icon: "shield-checkmark" },
	{ id: "automate", href: "/automate", label: "Automate", icon: "flash" },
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

export function Sidebar({ active, version }: { active: string; version: string }) {
	const current = groups[active] ?? active;
	return (
		<nav className="sidenav sidebar" aria-label="Primary navigation">
			<Link className="lg" href="/" aria-label="ezCHAIN home">
				<span className="logo-full">
					<Logo size={17} />
				</span>
				<span className="logo-mark">
					<Logo size={17} />
				</span>
			</Link>
			<div id="primary-navigation-items">
				<nav aria-label="App sections">
					{nav.map((item) => {
						const on = current === item.id;
						return (
							<Link
								key={item.id}
								className={`nav-i${on ? " on" : ""}`}
								href={item.href}
								data-tip={item.label}
								aria-label={item.label}
								aria-current={on ? "page" : undefined}
							>
								<Icon name={item.icon} />
								<span>{item.label}</span>
							</Link>
						);
					})}
				</nav>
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
				<div className="micro" aria-hidden="true">
					PAPER · no keys · v{version}
				</div>
			</div>
		</nav>
	);
}
