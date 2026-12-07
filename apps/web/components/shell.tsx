// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { Suspense, type ReactNode } from "react";
import { TopbarKillSwitch } from "@/app/risk/kill-switch";
import { AgentPanel } from "@/components/brand/agent-panel";
import { DialogLayer } from "@/components/brand/dialogs";
import { Donate } from "@/components/brand/donate";
import { Icon } from "@/components/brand/icon";
import { OfflineNotice } from "@/components/brand/offline-notice";
import { Orb } from "@/components/brand/orb";
import { ShellController } from "@/components/brand/shell-controller";
import { getKillSwitch } from "@/lib/paper-api";
import { PRODUCT_VERSION } from "@/lib/product-version";
import { Sidebar } from "./brand/sidebar";
import { ThemeToggle } from "./theme-toggle";
import { LiquidPills } from "./ui-hold";

// Each shell read streams inside its own boundary: a slow or unreachable API
// never holds the screen hostage, and a failed read never becomes a guessed fact.
async function TopbarKillSwitchState() {
	const result = await getKillSwitch();
	return (
		<TopbarKillSwitch
			initial={result.ok ? result.data : null}
			initialError={result.ok ? null : result.error.message}
		/>
	);
}

export function Topbar() {
	return (
		<header className="top topbar">
			<button
				type="button"
				className="hamb"
				data-action="rail"
				aria-label="Collapse menu"
				aria-pressed="false"
				aria-controls="primary-navigation-items"
			>
				<Icon name="menu" />
			</button>
			<form className="field search" role="search" action="/markets" method="get">
				<input
					type="search"
					name="q"
					maxLength={80}
					placeholder="Search any asset, address or command"
					aria-label="Search any asset, address or command"
					aria-keyshortcuts="Meta+K"
				/>
				<span className="kbd">⌘K</span>
			</form>
			<span className="spacer" />
			<span className="mode paper" title="Paper mode">
				<span className="dot" />
				PAPER
			</span>
			<Suspense
				fallback={
					<button type="button" className="kill" aria-label="Kill switch" disabled>
						<Icon name="power" size={16} />
						<span>Kill switch</span>
					</button>
				}
			>
				<TopbarKillSwitchState />
			</Suspense>
			<button type="button" className="agentbtn" data-action="agent" aria-keyshortcuts="Meta+J">
				<Orb state="idle" size={26} />
				<span>Agent</span>
				<span className="kbd">⌘J</span>
			</button>
			<Donate />
			<button
				type="button"
				className="me"
				data-action="popover"
				data-popover="account-menu"
				aria-expanded="false"
				aria-controls="account-menu"
				aria-label="Account menu"
			>
				OP
			</button>
			<div className="menu" id="account-menu" aria-label="Account">
				<div className="who">
					<b>Personal workspace</b>
					<span>Paper account · no keys in the browser</span>
				</div>
				<Link href="/settings">Settings <span>⌘,</span></Link>
				<ThemeToggle />
				<Link href="/sign-in">Sign in</Link>
				<hr />
				<button type="button" className="nav-i risk" data-action="dialog" data-dialog="risk">
					<Icon name="warning" size={16} />
					<span>Risk notice</span>
				</button>
			</div>
		</header>
	);
}

const mobileNav = [
	{ id: "home", href: "/", label: "Home", icon: "home" },
	{ id: "markets", href: "/markets", label: "Markets", icon: "stats-chart" },
	{ id: "trade", href: "/trade", label: "Trade", icon: "swap-horizontal" },
	{ id: "watchlist", href: "/watchlist", label: "Watchlist", icon: "star" },
	{ id: "portfolio", href: "/portfolio", label: "Portfolio", icon: "pie-chart" },
];

const mobileGroups: Record<string, string> = {
	dashboard: "home",
	launches: "markets",
	signals: "markets",
	tokens: "markets",
	markets: "markets",
	watchlist: "watchlist",
	positions: "portfolio",
	performance: "portfolio",
	ledger: "portfolio",
	reports: "portfolio",
	portfolio: "portfolio",
	wallets: "portfolio",
	exits: "portfolio",
	automate: "portfolio",
	strategies: "portfolio",
	backtests: "portfolio",
	alerts: "portfolio",
};

export function MobileNav({ active }: { active: string }) {
	const current = mobileGroups[active] ?? active;
	return (
		<nav className="mtabs mobile-nav" aria-label="Primary mobile navigation">
			{mobileNav.map((item) => {
				const on = current === item.id;
				return (
					<Link key={item.id} href={item.href} className={on ? "on" : undefined} aria-current={on ? "page" : undefined}>
						<Icon name={item.icon} size={20} />
						{item.label}
					</Link>
				);
			})}
		</nav>
	);
}

export function AppShell({ active, children }: { active: string; children: ReactNode }) {
	return (
		<div className="app">
			<a className="skip" href="#main">
				Skip to content
			</a>
			<ShellController />
			<LiquidPills />
			<Sidebar active={active} version={PRODUCT_VERSION} />
			<Topbar />
			<main id="main" className="main">
				<OfflineNotice />
				{children}
			</main>
			<AgentPanel />
			<MobileNav active={active} />
			<div className="dscrim" data-action="close-drawer" aria-hidden="true" />
			<DialogLayer />
		</div>
	);
}
