// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { Suspense, type ReactNode } from "react";
import { TopbarKillSwitch } from "@/app/risk/kill-switch";
import {
	TopbarQuickTrade,
	type QuickTradeOption,
} from "@/components/topbar-quick-trade";
import { AgentPanel } from "@/components/brand/agent-panel";
import { DialogLayer } from "@/components/brand/dialogs";
import { Donate } from "@/components/brand/donate";
import { Icon } from "@/components/brand/icon";
import { Logo } from "@/components/brand/logo";
import { OfflineNotice } from "@/components/brand/offline-notice";
import { Orb } from "@/components/brand/orb";
import { ShellController } from "@/components/brand/shell-controller";
import { getMarkets, getQuote, type Reason } from "@/lib/api";
import { getKillSwitch, getPaperPositions, getPaperWallets } from "@/lib/paper-api";
import { PRODUCT_VERSION } from "@/lib/product-version";
import { getExecutionMode } from "@/lib/system-api";
import { Sidebar, type SidebarCounts } from "./brand/sidebar";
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

async function TopbarModeChip() {
	const result = await getExecutionMode();
	if (!result.ok) {
		return (
			<span className="mode unknown" title={`Execution mode unavailable · ${result.error.code}`}>
				<span className="dot" />
				UNKNOWN
			</span>
		);
	}
	const live = result.data === "live";
	return (
		<span
			className={live ? "mode live" : "mode paper"}
			title={`Execution mode · ${result.data} · derived by the API`}
		>
			<span className="dot" />
			{result.data.toUpperCase()}
		</span>
	);
}

function ModeChipFallback() {
	return (
		<span className="mode pending" title="Reading the execution mode from the API">
			<span className="dot" />
			…
		</span>
	);
}

export function Topbar() {
	const fixture = process.env.EZCHAIN_WEB_MODE === "fixture";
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
			<Link className="brand" href="/" aria-label="ezCHAIN home">
				<Logo size={17} />
			</Link>
			<form className="field search" role="search" action="/markets" method="get">
				<input
					type="search"
					name="q"
					maxLength={80}
					placeholder="Search any asset, address or command"
					aria-label="Search any asset, address or command"
					aria-keyshortcuts="Meta+K"
				/>
			</form>
			<span className="spacer" />
			<Suspense
				fallback={
					<button type="button" className="btn sm" disabled>
						Quick trade
					</button>
				}
			>
				<TopbarQuickTradeState />
			</Suspense>
			<Suspense fallback={<ModeChipFallback />}>
				<TopbarModeChip />
			</Suspense>
			<span className="source chip" title={fixture ? "Fixture preview · no API" : "Market data from the API"}>
				{fixture ? "Fixture preview" : "Live paper slice"}
			</span>
			<Suspense
				fallback={
					<span className="kill pending" aria-hidden="true">
						<span className="kill-label">
							<span className="kill-name">Kill switch</span>
							<span className="kill-state">…</span>
						</span>
					</span>
				}
			>
				<TopbarKillSwitchState />
			</Suspense>
			<button type="button" className="agentbtn" data-action="agent" aria-keyshortcuts="Meta+J">
				<Orb state="idle" size={26} />
				Agent
				<span className="micro">⌘J</span>
			</button>
			<Donate />
			<ThemeToggle />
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
				<Link href="/settings/agent-permissions">Agent permissions</Link>
				<Link href="/settings/security">Security</Link>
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

async function sidebarCounts(): Promise<SidebarCounts> {
	const [positions, wallets] = await Promise.all([getPaperPositions(), getPaperWallets()]);
	return {
		portfolio: positions.ok ? positions.data.length : null,
		wallets: wallets.ok ? wallets.data.length : null,
	};
}

export async function AppShell({ active, children }: { active: string; children: ReactNode }) {
	const counts = await sidebarCounts();
	return (
		<div className="app">
			<a className="skip" href="#main">
				Skip to content
			</a>
			<ShellController />
			<LiquidPills />
			<Sidebar active={active} version={PRODUCT_VERSION} counts={counts} />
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
