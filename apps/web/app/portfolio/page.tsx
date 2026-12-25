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
import { ageLabel, formatUsd, shortAddress, sourceLabel } from "@/lib/live-format";
import { getPaperFills, getPaperOrders, getPaperSnapshot } from "@/lib/paper-api";
import { getProtectionArms, getProtectionProfiles } from "@/lib/protection-api";

export const dynamic = "force-dynamic";

const tabs = [
	{ id: "positions", label: "Positions", href: "/portfolio" },
	{ id: "orders", label: "Orders", href: "/portfolio?tab=orders" },
	{ id: "performance", label: "Performance", href: "/portfolio?tab=performance" },
	{ id: "reports", label: "Reports", href: "/portfolio?tab=reports" },
];

// A row names its token. The journal carries only the address, so a token the account
// read does not list keeps its shortened address; no symbol is guessed.
function assetName(symbols: Map<string, string>, row: { chain: string; token_address: string }) {
	return symbols.get(`${row.chain}:${row.token_address}`) ?? shortAddress(row.token_address);
}

// The board's Portfolio screen: one model per number, with the API's mode and
// observation age on every value. No field is filled in by the browser.
export default async function PortfolioPage({
	searchParams,
}: {
	searchParams: Promise<{ tab?: string; book?: string }>;
}) {
	const { tab: rawTab, book: rawBook } = await searchParams;
	// One book per page: the live view reads no paper number, so the two cannot be mixed.
	if (readBook(rawBook) === "live") {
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
	// These are paper numbers whatever feeds the prices. "LIVE" names the other book here.
	const mode = snapshot.mode === "live" ? "PAPER" : snapshot.mode.toUpperCase();
	const [orders, fills, performance, arms, profiles] = await Promise.all([
		getPaperOrders(50),
		getPaperFills(50),
		getPaperPerformance(),
		getProtectionArms(),
		getProtectionProfiles(),
	]);

	const account = snapshot.account.ok ? snapshot.account.data : null;
	// The header comes from the dated performance read. Without it the account read still
	// has the balances, but no time of its own, so their age is then unknown.
	const book = performance.ok ? performance.data : null;
	const balances = book ?? account;
	const source = book ? sourceLabel(book.source ?? null) : account ? "paper ledger" : "unavailable";
	const markReason = balances && balances.equity_usd === null ? "POSITION_MARK_UNKNOWN" : undefined;
	const symbols = new Map(
		[...(account?.positions ?? []), ...(book?.by_token ?? [])].map((row) => [
			`${row.chain}:${row.token_address}`,
			row.symbol,
		]),
	);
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
				<div><Value label="Portfolio value" value={balances ? formatUsd(balances.equity_usd) : "—"} mode={mode} source={source} age={markReason ? undefined : age} reason={markReason} /></div>
				<div><Value label="Unrealized" value={balances ? formatUsd(balances.unrealized_usd) : "—"} mode={mode} source={source} age={markReason ? undefined : age} reason={markReason} /></div>
				<div><Value label="Cash" value={balances ? formatUsd(balances.cash_usd) : "—"} mode={mode} source={source} age={age} /></div>
				<div><Value label="Realized" value={book ? formatUsd(book.realized_usd) : "—"} mode={mode} source={source} age={age} /></div>
				<div><Value label="Win rate" value={book?.win_rate_pct ? `${book.win_rate_pct}%` : "—"} mode={mode} source={source} age={age} /></div>
			</div>

			{tab === "positions" && (
				<Panel title="Positions" sub={snapshot.positions.ok ? `${positions.length} from the paper ledger` : snapshot.positions.error.message}>
					{!snapshot.positions.ok ? (
						<p className="note err">Your positions could not be read, so none are shown.</p>
					) : positions.length === 0 ? (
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
						<thead><tr><th>Asset</th><th>Side</th><th>Status</th><th className="num">Size</th><th>Time</th></tr></thead>
						<tbody>
							{(orders.ok ? orders.data : []).map((order) => (
								<tr key={order.id}>
									<td>{assetName(symbols, order)} <span className="small muted">{order.chain}</span></td>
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
						<Value label="Realized" value={performance.ok ? formatUsd(performance.data.realized_usd) : "—"} mode={mode} source={source} age={age} />
						<Value label="Closed trades" value={performance.ok ? performance.data.trades : "—"} mode={mode} source={source} age={age} />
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
									<td>{assetName(symbols, fill)} <span className="small muted">{fill.chain}</span></td>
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
