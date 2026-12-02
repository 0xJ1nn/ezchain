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
import {
	TopbarQuickTrade,
	type QuickTradeOption,
} from "@/components/topbar-quick-trade";
import { getMarkets, getQuote, type Reason } from "@/lib/api";
import { getKillSwitch } from "@/lib/paper-api";
import { PRODUCT_VERSION } from "@/lib/product-version";
import { Sidebar } from "./brand/sidebar";
import { LiquidPills } from "./ui-hold";

// The kill switch reads the API inside its own boundary so a slow or unavailable
// API never holds the shell hostage and a missing state is never guessed.
async function TopbarKillSwitchState() {
	const result = await getKillSwitch();
	return (
		<TopbarKillSwitch
			initial={result.ok ? result.data : null}
			initialError={result.ok ? null : result.error.message}
		/>
	);
}

async function TopbarQuickTradeState() {
	const list = await getMarkets({ limit: 12, sort: "trending" }).catch(() => null);
	const options: QuickTradeOption[] = await Promise.all(
		(list?.rows ?? []).map(async (row) => {
			try {
				const quote = await getQuote({
					chain: row.chain,
					token: row.base_token,
					side: "buy",
					amountUsd: "100",
				});
				return { row, quote, reason: null };
			} catch (error) {
				const apiError = error as { code?: string; message?: string; retryable?: boolean };
				const reason: Reason = {
					code: apiError.code ?? "QUOTE_UNAVAILABLE",
					message: apiError.message ?? "No quote was returned for this market.",
					retryable: apiError.retryable ?? false,
				};
				return { row, quote: null, reason };
			}
		}),
	);
	return <TopbarQuickTrade options={options} />;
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
				<Icon name="search" />
				<input
					type="search"
					name="q"
					maxLength={80}
					placeholder="Search any asset, address or comm"
					aria-label="Search any asset, address or command"
					aria-keyshortcuts="Meta+K"
				/>
				<span className="kbd">⌘K</span>
			</form>
			<Suspense
				fallback={
					<button type="button" className="btn sm" disabled>
						⚡ Quick trade
					</button>
				}
			>
				<TopbarQuickTradeState />
			</Suspense>
			<span className="spacer" />
			<span className="mode paper" title="Paper mode">
				<span className="dot" />
				PAPER
			</span>
			<Suspense
				fallback={
					<button type="button" className="kill" aria-label="Kill switch" disabled>
						<Icon name="power" size={12} />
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
				A
			</button>
			<div className="menu" id="account-menu" aria-label="Account">
				<div className="who">
					<span className="me" style={{ cursor: "default" }}>A</span>
					<div>
						<b>alex</b>
						<span>Personal workspace · paper</span>
					</div>
				</div>
				<Link href="/settings">Settings<span className="kbd">⌘,</span></Link>
				<Link href="/settings/custody">Accounts and custody</Link>
				<Link href="/settings/security">Security and PIN</Link>
				<a href="#" data-theme-toggle>Light or dark<span className="kbd">⇧⌘L</span></a>
				<hr />
				<Link href="/settings/workspace">Switch workspace</Link>
				<Link href="#">Sign out</Link>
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
	const fixture = process.env.EZCHAIN_WEB_MODE === "fixture";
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
				<div className={fixture ? "fixture-banner" : "live-banner"}>
					<strong>{fixture ? "Fixture preview" : "Live paper slice"}</strong>
					<span>
						{fixture
							? "sample data · no API · no chain calls"
							: "live markets · paper execution · no keys"}
					</span>
					<span className="source chip">
						{fixture ? "Fixture mode" : "DexScreener + multi-chain quotes"}
					</span>
				</div>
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
