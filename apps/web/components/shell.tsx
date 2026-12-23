// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import type { ReactNode } from "react";
import { isFixtureMode } from "@/lib/api";
import { TopbarKillSwitch } from "@/app/risk/kill-switch";
import { AgentPanel } from "@/components/brand/agent-panel";
import { AgentSheet } from "@/components/brand/agent-sheet";
import { DialogLayer } from "@/components/brand/dialogs";
import { Donate } from "@/components/brand/donate";
import { Icon } from "@/components/brand/icon";
import { OfflineNotice } from "@/components/brand/offline-notice";
import { Orb } from "@/components/brand/orb";
import { ShellController } from "@/components/brand/shell-controller";
import { getKillSwitch, getPaperPositions, getPaperWallets } from "@/lib/paper-api";
import { getAgentApprovals, getAgentState } from "@/lib/agent-api";
import { fixtureAgentTrace } from "@/lib/agent-fixtures";
import { webMode } from "@/lib/runtime";
import { PRODUCT_VERSION } from "@/lib/product-version";
import { getExecutionMode } from "@/lib/system-api";
import { Sidebar, type SidebarCounts } from "./brand/sidebar";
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

// The execution mode is the API's to derive (ADR-0035): the chip names what /healthz
// reports, and a failed read says unknown instead of guessing. A fixture preview has no API;
// its data is a paper sample, so it shows paper and says so in its title.
async function TopbarModeChip() {
	if (isFixtureMode()) {
		return (
			<span className="mode paper" title="Fixture preview · a paper sample, not read from an API">
				<span className="dot" />
				PAPER
			</span>
		);
	}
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
		<span className={live ? "mode live" : "mode paper"} title={`Execution mode · ${result.data} · derived by the API`}>
			<span className="dot" />
			{result.data.toUpperCase()}
		</span>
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
			<span className="spacer" />
			{/* Read with the page, never streamed after it. A boundary that resolves late inside
			    the shell can leave a client navigation waiting for ever: the new page arrives and
			    is not shown, so a ticket keeps its old size. Both reads are one local request. */}
			<TopbarModeChip />
			<TopbarKillSwitchState />
			<button type="button" className="agentbtn" data-action="agent" aria-keyshortcuts="Meta+J">
				<Orb state="approval" size={26} label="Agent" />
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
				<a href="#" data-theme-toggle aria-label="Switch to light theme">Light or dark<span className="kbd">⇧⌘L</span></a>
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

async function liveSidebarCounts(): Promise<SidebarCounts> {
	const [positions, wallets] = await Promise.all([getPaperPositions(), getPaperWallets()]);
	return {
		portfolio: positions.ok ? positions.data.length : null,
		wallets: wallets.ok ? wallets.data.length : null,
	};
}

export async function AppShell({ active, children }: { active: string; children: ReactNode }) {
	const fixture = isFixtureMode();
	const [counts, agentState, approvals, execution] = await Promise.all([
		liveSidebarCounts(),
		getAgentState(),
		getAgentApprovals(),
		getExecutionMode(),
	]);
	const realMoney = execution.ok && execution.data === "live";
	const agentUnavailable = !approvals.ok
		? approvals.error.message
		: !agentState.ok
			? agentState.error.message
			: null;
	const executionMode =
		agentState.ok && agentState.data.mode.execution ? agentState.data.mode.execution : "unknown";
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
				<div className={fixture ? "fixture-banner" : "live-banner"}>
					<strong>{fixture ? "Fixture preview" : realMoney ? "Live trading" : "Live paper slice"}</strong>
					<span>
						{fixture
							? "sample data · no API · no chain calls"
							: realMoney
								? "live markets · real money · orders are signed on this machine"
								: "live markets · paper execution · no keys"}
					</span>
					<span className="source chip">
						{fixture ? "Fixture mode" : "DexScreener + multi-chain quotes"}
					</span>
				</div>
				<OfflineNotice />
				{children}
			</main>
			<AgentPanel
				approvals={approvals.ok ? approvals.data : []}
				killSwitch={agentState.ok ? agentState.data.kill_switch : null}
				killSwitchError={agentState.ok ? null : agentState.error.message}
				unavailable={agentUnavailable}
				executionMode={executionMode}
				fixture={webMode() === "fixture"}
				fixtureTrace={webMode() === "fixture" ? fixtureAgentTrace() : []}
			/>
			<AgentSheet
				approvals={approvals.ok ? approvals.data : []}
				killSwitch={agentState.ok ? agentState.data.kill_switch : null}
				killSwitchError={agentState.ok ? null : agentState.error.message}
				unavailable={agentUnavailable}
				mode={executionMode}
			/>
			<MobileNav active={active} />
			<div className="dscrim" data-action="close-drawer" aria-hidden="true" />
			<DialogLayer />
		</div>
	);
}
