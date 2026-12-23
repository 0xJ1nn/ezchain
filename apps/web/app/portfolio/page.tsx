// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { AppShell } from "@/components/shell";
import { Value } from "@/components/brand/value";
import { BookSwitch } from "@/components/live/book-switch";
import { LiveBook } from "@/components/live/live-book";
import { PositionTiles } from "@/components/position-views";
import { Badge, Panel } from "@/components/ui";
import { getPaperPerformance } from "@/lib/account-api";
import { getLiveAccount, readBook } from "@/lib/live-book";
import { ageLabel, formatUsd, sourceLabel } from "@/lib/live-format";
import { getPaperFills, getPaperOrders, getPaperSnapshot } from "@/lib/paper-api";
import { getProtectionArms, getProtectionProfiles } from "@/lib/protection-api";

export const dynamic = "force-dynamic";

const tabs = [
	{ id: "positions", label: "Positions", href: "/portfolio" },
	{ id: "orders", label: "Orders", href: "/portfolio?tab=orders" },
	{ id: "performance", label: "Performance", href: "/portfolio?tab=performance" },
	{ id: "reports", label: "Reports", href: "/portfolio?tab=reports" },
];

// The board's Portfolio screen: one model per number, with the API's mode and
// observation age on every value. No field is filled in by the browser.
export default async function PortfolioPage({
	searchParams,
}: {
	searchParams: Promise<{ tab?: string; book?: string }>;
}) {
	const { tab: rawTab, book } = await searchParams;
	// One book per page: the live view reads no paper number, so the two cannot be mixed.
	if (readBook(book) === "live") {
		return (
			<AppShell active="portfolio">
				<header className="ph">
					<h1>Portfolio</h1>
					<div className="ctl">
						<BookSwitch path="/portfolio" book="live" />
					</div>
				</header>
				<LiveBook read={await getLiveAccount()} />
			</AppShell>
		);
	}
	const tab = tabs.some((item) => item.id === rawTab) ? rawTab! : "positions";
	const snapshot = await getPaperSnapshot();
	const mode = snapshot.mode.toUpperCase();
	const source = snapshot.account.ok ? "paper ledger" : "unavailable";
	// The account read does not carry its own observation timestamp. Never invent
	// one: the cell reports the age from the performance read where it exists.
	const asOf = "age not reported";
	const [orders, fills, performance, arms, profiles] = await Promise.all([
		getPaperOrders(50),
		getPaperFills(50),
		getPaperPerformance(),
		getProtectionArms(),
		getProtectionProfiles(),
	]);

	const account = snapshot.account.ok ? snapshot.account.data : null;
	const positions = snapshot.positions.ok ? snapshot.positions.data : [];
	const observed = performance.ok ? performance.data.as_of : null;
	const age = ageLabel(observed);

	return (
		<AppShell active="portfolio">
			<header className="ph">
				<h1>Portfolio</h1>
				<div className="ctl">
					<BookSwitch path="/portfolio" book="paper" />
					<Badge tone="ghost">{mode}</Badge>
					<Link className="btn sm" href="/exits">Exits</Link>
				</div>
			</header>

			<div className="tabs" role="tablist" aria-label="Portfolio sections">
				{tabs.map((item) => (
					<Link key={item.id} href={item.href} role="tab" aria-selected={tab === item.id} className={tab === item.id ? "on" : undefined}>
						{item.label}
					</Link>
				))}
			</div>

			<div className="summary" aria-label="Portfolio summary">
				<div>
					<Value label="Portfolio value" value={account?.equity_usd ? formatUsd(account.equity_usd) : "—"} mode={mode} source={source} age={asOf} />
				</div>
				<div><Value label="Unrealized" value={account ? formatUsd(account.unrealized_usd) : "—"} mode={mode} source={source} age={asOf} /></div>
				<div><Value label="Cash" value={account ? formatUsd(account.cash_usd) : "—"} mode={mode} source={source} age={asOf} /></div>
				<div><Value label="Realized · 30d" value={performance.ok ? formatUsd(performance.data.realized_usd) : "—"} mode={mode} source={performance.ok ? sourceLabel(performance.data.source ?? null) : "unavailable"} age={age} /></div>
				<div><Value label="Win rate · 30d" value={performance.ok ? performance.data.win_rate_pct : "—"} mode={mode} source={performance.ok ? sourceLabel(performance.data.source ?? null) : "unavailable"} age={age} /></div>
			</div>

			{tab === "positions" && (
				<Panel title="Positions" sub={snapshot.positions.ok ? `${positions.length} from the paper ledger` : snapshot.positions.error.message}>
					{positions.length === 0 ? (
						<p className="muted">No open positions in the paper account.</p>
					) : (
						<PositionTiles
						positions={positions}
						protection={arms.ok ? arms.data.filter((arm) => arm.mode !== "live") : []}
						profiles={profiles.ok ? profiles.data : []}
					/>
					)}
				</Panel>
			)}

			{tab === "orders" && (
				<Panel title="Orders" sub={orders.ok ? "paper order journal" : orders.error.message} flush>
					<table className="table">
						<thead><tr><th>Asset</th><th>Side</th><th>Status</th><th className="num">Size</th><th>Source</th></tr></thead>
						<tbody>
							{(orders.ok ? orders.data : []).map((order) => (
								<tr key={order.id}>
									<td className="mono">{order.chain}</td>
									<td>{order.side}</td>
									<td>{order.status}</td>
									<td className="num">{formatUsd(order.amount_usd)}</td>
									<td className="small">{ageLabel(order.created_at)}</td>
								</tr>
							))}
						</tbody>
					</table>
					{!orders.ok && <p className="note err">{orders.error.message}</p>}
				</Panel>
			)}

			{tab === "performance" && (
				<Panel title="Performance" sub={performance.ok ? `as of ${age}` : performance.message}>
					<div className="grid4">
						<Value label="Return · 30d" value={performance.ok ? performance.data.realized_usd : "—"} mode={mode} source={source} age={age} />
						<Value label="Trades" value={performance.ok ? performance.data.trades : "—"} mode={mode} source={source} age={age} />
						<Value label="Wins" value={performance.ok ? performance.data.wins : "—"} mode={mode} source={source} age={age} />
						<Value label="Fees" value={performance.ok ? formatUsd(performance.data.fees_usd) : "—"} mode={mode} source={source} age={age} />
					</div>
					{!performance.ok && <p className="note err mt-12">{performance.message}</p>}
				</Panel>
			)}

			{tab === "reports" && (
				<Panel title="Reports" sub={fills.ok ? "paper fills journal" : fills.error.message} flush>
					<table className="table">
						<thead><tr><th>Asset</th><th>Side</th><th className="num">Price</th><th className="num">Size</th><th>Time</th></tr></thead>
						<tbody>
							{(fills.ok ? fills.data : []).map((fill) => (
								<tr key={fill.id}>
									<td className="mono">{fill.chain}</td>
									<td>{fill.side}</td>
									<td className="num">{formatUsd(fill.price_usd)}</td>
									<td className="num">{fill.quantity}</td>
									<td className="small">{ageLabel(fill.created_at)}</td>
								</tr>
							))}
						</tbody>
					</table>
				</Panel>
			)}
		</AppShell>
	);
}
