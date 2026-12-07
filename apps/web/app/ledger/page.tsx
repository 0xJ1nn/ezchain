// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { AppShell } from "@/components/shell";
import { EmptyState, FixtureBadge, ModeBadge, Unavailable } from "@/components/ops";
import { Badge, ButtonLink, Panel } from "@/components/ui";
import { getPaperLedger, type LedgerEntry } from "@/lib/account-api";
import { isFixtureMode } from "@/lib/api";
import { formatAmount, formatUsd, formatUsdPrice, quoteKindLabel, shortAddress } from "@/lib/live-format";
import {
	getPaperFills,
	getPaperOrders,
	type PaperFillRecord,
	type PaperOrderRecord,
	type PaperResult,
} from "@/lib/paper-api";

export const dynamic = "force-dynamic";

function demoError<T>(
	mode: "fixture" | "live",
	message: string,
): PaperResult<T> {
	return { ok: false, mode, error: { code: "FIXTURE_DEMO_ERROR", message } };
}

function statusTone(status: string): "ok" | "err" | "warn" | "ghost" {
	if (status === "filled") return "ok";
	if (status === "rejected") return "err";
	if (status === "pending") return "warn";
	return "ghost";
}

function stamp(iso: string | null) {
	if (!iso) return "—";
	return `${iso.slice(0, 10)} ${iso.slice(11, 19)}Z`;
}

const PAGE_SIZE = 100;
// Mirrors the API's own row-offset bound, so a page the API would refuse is never offered.
const MAX_PAGE = 10000 / PAGE_SIZE;

function readPage(value: string | undefined): number {
	const parsed = Number.parseInt(value ?? "", 10);
	if (!Number.isFinite(parsed) || parsed <= 1) return 1;
	return Math.min(parsed, MAX_PAGE);
}

function pageHref(
	params: { state?: string; orders?: string; fills?: string },
	patch: { orders?: number; fills?: number },
): string {
	const query = new URLSearchParams();
	if (params.state) query.set("state", params.state);
	const orders = patch.orders ?? readPage(params.orders);
	const fills = patch.fills ?? readPage(params.fills);
	if (orders > 1) query.set("orders", String(orders));
	if (fills > 1) query.set("fills", String(fills));
	const qs = query.toString();
	return qs ? `/ledger?${qs}` : "/ledger";
}

function Pager({
	label,
	page,
	returned,
	prevHref,
	nextHref,
}: {
	label: string;
	page: number;
	returned: number;
	prevHref: string;
	nextHref: string;
}) {
	const canNext = returned === PAGE_SIZE && page < MAX_PAGE;
	return (
		<div className="row mt-12" role="navigation" aria-label={`${label} pages`}>
			{page > 1 ? (
				<Link className="btn sm" rel="prev" href={prevHref}>
					← Prev
				</Link>
			) : (
				<span className="btn sm" aria-disabled="true">
					← Prev
				</span>
			)}
			<span className="btn sm" aria-current="page">
				Page {page}
			</span>
			{canNext ? (
				<Link className="btn sm" rel="next" href={nextHref}>
					Next →
				</Link>
			) : (
				<span className="btn sm" aria-disabled="true">
					Next →
				</span>
			)}
		</div>
	);
}

export default async function LedgerPage({
	searchParams,
}: {
	searchParams: Promise<{ state?: string; orders?: string; fills?: string }>;
}) {
	const params = await searchParams;
	const { state } = params;
	const ordersPage = readPage(params.orders);
	const fillsPage = readPage(params.fills);
	const ordersOffset = (ordersPage - 1) * PAGE_SIZE;
	const fillsOffset = (fillsPage - 1) * PAGE_SIZE;
	const mode = isFixtureMode() ? "fixture" : "live";
	const [ordersResult, fillsResult, ledgerResult] = await Promise.all([
		getPaperOrders(PAGE_SIZE, ordersOffset),
		getPaperFills(PAGE_SIZE, fillsOffset),
		getPaperLedger(200),
	]);
	const demo = mode === "fixture" ? state : undefined;
	const orders =
		demo === "error"
			? demoError<PaperOrderRecord[]>(mode, "Fixture demo: the orders request failed.")
			: demo === "empty"
				? { ok: true as const, mode, data: [] as PaperOrderRecord[] }
				: ordersResult;
	const fills =
		demo === "error"
			? demoError<PaperFillRecord[]>(mode, "Fixture demo: the fills request failed.")
			: demo === "empty"
				? { ok: true as const, mode, data: [] as PaperFillRecord[] }
				: fillsResult;

	const orderRows = orders.ok ? orders.data : [];
	const fillRows = fills.ok ? fills.data : [];
	const ledgerRows: LedgerEntry[] = ledgerResult.ok ? ledgerResult.data : [];
	const rejected = orderRows.filter((order) => order.status === "rejected");
	const error = !orders.ok ? orders.error : !fills.ok ? fills.error : null;
	const empty =
		orders.ok &&
		fills.ok &&
		ordersOffset === 0 &&
		fillsOffset === 0 &&
		orderRows.length === 0 &&
		fillRows.length === 0;

	return (
		<AppShell active="ledger">
			<header className="page-head">
				<div className="titles">
					<div className="crumbs">Trade / Activity</div>
					<h1>Activity</h1>
					<p className="sub">
						Paper orders, fills and the append-only ledger from the API read models; fixture
						mode labels its sample rows. A rejected order keeps its exact reason codes. The
						journal comes from <span className="mono">/api/v1/paper/ledger</span>; the page
						never reconstructs an entry in the browser.
					</p>
				</div>
				<div className="page-actions">
					<ModeBadge mode={mode} />
					<Link className="btn" href="/reports">
						Export
					</Link>
					<Link className="btn primary" href="/markets">
						New paper order
					</Link>
				</div>
			</header>

			{error && (
				<div className="mb-12">
					<Unavailable
						title="Activity unavailable"
						code={error.code}
						message={error.message}
						action={
							<Link className="small" href="/ledger">
								Retry →
							</Link>
						}
					>
						No rows are substituted. Missing values stay <span className="mono">—</span>.
						{demo === "error" && " Fixture demo state ?state=error."}
					</Unavailable>
				</div>
			)}

			<section className="kpi-band mb-12" aria-label="Activity counts">
				<div className="stat">
					<div className="label">Orders</div>
					<div className="value sm">{orders.ok ? orderRows.length : "—"}</div>
					<div className="meta">
						{orders.ok
							? `page ${ordersPage} · ${orderRows.length} rows · API`
							: "unavailable"}
					</div>
				</div>
				<div className="stat">
					<div className="label">Fills</div>
					<div className="value sm">{fills.ok ? fillRows.length : "—"}</div>
					<div className="meta">
						{fills.ok ? `page ${fillsPage} · ${fillRows.length} rows · API` : "unavailable"}
					</div>
				</div>
				<div className="stat">
					<div className="label">Rejected</div>
					<div className={`value sm ${rejected.length > 0 ? "err" : ""}`}>
						{orders.ok ? rejected.length : "—"}
					</div>
					<div className="meta">carry reason codes</div>
				</div>
				<div className="stat">
					<div className="label">Ledger entries</div>
					<div className="value sm">{ledgerResult.ok ? ledgerRows.length : "—"}</div>
					<div className="meta">{ledgerResult.ok ? "last 200 · append-only" : "unavailable"}</div>
				</div>
			</section>

			{empty ? (
				<Panel title="No paper activity" sub="empty" flush>
					<div className="panel-body">
						<EmptyState
							title="Nothing has been ordered yet"
							links={[
								{ href: "/markets", label: "Browse markets", primary: true },
								{ href: "/performance", label: "Performance" },
							]}
						>
							Orders and fills appear here as soon as a paper order is submitted. An empty
							response is shown as empty; it is never padded with sample trades.
							{demo === "empty" && " Fixture demo state ?state=empty."}
						</EmptyState>
					</div>
				</Panel>
			) : (
				<div className="stack">
					<Panel
						title="Orders"
						sub={orders.ok ? `${orderRows.length} · newest first` : "unavailable"}
						action={mode === "fixture" ? <FixtureBadge /> : <Badge tone="ghost">LIVE</Badge>}
						flush
						footer={
							<>
								<span>
									A rejected order is a real attempt recorded by the API. The reason field is
									rendered verbatim; it is never rewritten into a generic error.
								</span>
								<Pager
									label="Order"
									page={ordersPage}
									returned={orderRows.length}
									prevHref={pageHref(params, { orders: Math.max(1, ordersPage - 1) })}
									nextHref={pageHref(params, { orders: ordersPage + 1 })}
								/>
							</>
						}
					>
						{orders.ok ? (
							orderRows.length > 0 ? (
								<div className="table-wrap" tabIndex={0} role="region" aria-label="Orders table">
									<table className="table">
										<caption className="sr-only">Orders</caption>
										<thead>
											<tr>
												<th scope="col">Created</th>
												<th scope="col">Order</th>
												<th scope="col">Token</th>
												<th scope="col">Side</th>
												<th scope="col" className="num">Amount</th>
												<th scope="col">Status</th>
												<th scope="col">Reason / quote</th>
												<th scope="col" className="col-hide-sm">Filled</th>
											</tr>
										</thead>
										<tbody>
											{orderRows.map((order) => (
												<tr key={order.id}>
													<td className="small mono">{stamp(order.created_at)}</td>
													<td className="mono small">{order.id}</td>
													<td>
														<Link href={`/tokens/${order.chain}/${order.token_address}`}>
															<span className="strong">{shortAddress(order.token_address)}</span>
															<span className="sub" style={{ display: "block" }}>
																{order.chain}
															</span>
														</Link>
													</td>
													<td>
														<Badge tone={order.side === "buy" ? "ok" : "warn"}>
															{order.side}
														</Badge>
													</td>
													<td className="num">{formatUsd(order.amount_usd)}</td>
													<td>
														<Badge tone={statusTone(order.status)}>{order.status}</Badge>
													</td>
													<td className="small">
														{order.reason ? (
															<span className="err mono">{order.reason}</span>
														) : (
															<span className="muted">{quoteKindLabel(order.quote_kind)}</span>
														)}
														{order.reason && order.quote_kind && (
															<span className="sub" style={{ display: "block" }}>
																{quoteKindLabel(order.quote_kind)}
															</span>
														)}
													</td>
													<td className="small mono col-hide-sm">{stamp(order.filled_at)}</td>
												</tr>
											))}
										</tbody>
									</table>
								</div>
							) : (
								<div className="panel-body">
									<EmptyState title="No orders">The API returned an empty order list.</EmptyState>
								</div>
							)
						) : (
							<div className="panel-body">
								<div className="note err">{orders.error.message}</div>
							</div>
						)}
					</Panel>

					<Panel
						title="Fills"
						sub={fills.ok ? `${fillRows.length} · newest first` : "unavailable"}
						action={mode === "fixture" ? <FixtureBadge /> : <Badge tone="ghost">LIVE</Badge>}
						flush
						footer={
							<>
								<span>
									Fills are written by the paper execution service. Prices, fees and notionals
									are server values; the UI does not recompute them.
								</span>
								<Pager
									label="Fill"
									page={fillsPage}
									returned={fillRows.length}
									prevHref={pageHref(params, { fills: Math.max(1, fillsPage - 1) })}
									nextHref={pageHref(params, { fills: fillsPage + 1 })}
								/>
							</>
						}
					>
						{fills.ok ? (
							fillRows.length > 0 ? (
								<div className="table-wrap" tabIndex={0} role="region" aria-label="Fills table">
									<table className="table">
										<caption className="sr-only">Fills</caption>
										<thead>
											<tr>
												<th scope="col">Created</th>
												<th scope="col">Fill</th>
												<th scope="col">Order</th>
												<th scope="col">Token</th>
												<th scope="col">Side</th>
												<th scope="col" className="num">Quantity</th>
												<th scope="col" className="num col-hide-sm">Price</th>
												<th scope="col" className="num">Notional</th>
												<th scope="col" className="num col-hide-sm">Fee</th>
												<th scope="col" className="col-hide-sm">Quote</th>
											</tr>
										</thead>
										<tbody>
											{fillRows.map((fill) => (
												<tr key={fill.id}>
													<td className="small mono">{stamp(fill.created_at)}</td>
													<td className="mono small">{fill.id}</td>
													<td className="mono small">{fill.order_id}</td>
													<td>
														<Link href={`/tokens/${fill.chain}/${fill.token_address}`}>
															{shortAddress(fill.token_address)}
														</Link>
													</td>
													<td>
														<Badge tone={fill.side === "buy" ? "ok" : "warn"}>{fill.side}</Badge>
													</td>
													<td className="num">{formatAmount(fill.quantity)}</td>
													<td className="num col-hide-sm">{formatUsdPrice(fill.price_usd)}</td>
													<td className="num">{formatUsd(fill.notional_usd)}</td>
													<td className="num col-hide-sm">{formatUsd(fill.fee_usd)}</td>
													<td className="col-hide-sm small">{fill.quote_kind}</td>
												</tr>
											))}
										</tbody>
									</table>
								</div>
							) : (
								<div className="panel-body">
									<EmptyState title="No fills">The API returned an empty fill list.</EmptyState>
								</div>
							)
						) : (
							<div className="panel-body">
								<div className="note err">{fills.error.message}</div>
							</div>
						)}
					</Panel>
				</div>
			)}

			<Panel title="Why the ledger itself is not here" sub="read model boundary" className="mt-16">
				<p className="small muted">
					Orders and fills are execution records. The ledger is the accountant: cash, position
					size and realized PnL are derived from append-only entries inside the API database.
					This branch exposes no ledger-entry read endpoint, so no ledger row is shown or
					reconstructed in the browser.
				</p>
				<div className="row mt-12">
					<ButtonLink href="/reports" size="sm">
						Export orders and fills
					</ButtonLink>
					<ButtonLink href="/risk" size="sm">
						Risk and reconciliation
					</ButtonLink>
				</div>
			</Panel>
			<Panel
				title="Ledger journal"
				sub={ledgerResult.ok ? `${ledgerRows.length} entries · append-only` : ledgerResult.message}
				action={mode === "fixture" ? <FixtureBadge /> : <Badge tone="ghost">PAPER</Badge>}
				flush
				footer="Cash, positions and PnL are projections of these rows. A row is never edited or deleted; a correction is a new journal group."
			>
				{ledgerResult.ok ? (
					ledgerRows.length > 0 ? (
						<div className="table-wrap" tabIndex={0} role="region" aria-label="Ledger journal table">
							<table className="table compact">
								<caption className="sr-only">Ledger journal</caption>
								<thead><tr><th scope="col">Created</th><th scope="col">Account</th><th scope="col">Asset</th><th scope="col" className="num">Amount</th><th scope="col" className="num">USD value</th><th scope="col">Kind</th><th scope="col" className="col-hide-sm">Group</th></tr></thead>
								<tbody>
									{ledgerRows.slice(0, 100).map((entry) => (
										<tr key={entry.id}>
											<td className="small mono">{stamp(entry.created_at)}</td>
											<td className="small mono">{entry.account}</td>
											<td className="small">{entry.asset}</td>
											<td className="num mono">{formatAmount(entry.amount)}</td>
											<td className={`num mono ${Number(entry.usd_value) < 0 ? "err" : ""}`}>{formatUsd(entry.usd_value)}</td>
											<td><Badge tone="ghost">{entry.kind}</Badge></td>
											<td className="small mono col-hide-sm">{entry.group_id.slice(0, 8)}…</td>
										</tr>
									))}
								</tbody>
							</table>
						</div>
					) : (
						<div className="panel-body"><EmptyState title="No ledger entries" links={[{ href: "/markets", label: "Place a paper order", primary: true }]}>The journal is empty until the first paper fill.</EmptyState></div>
					)
				) : (
					<div className="panel-body"><Unavailable title="Ledger unavailable" code={ledgerResult.code} message={ledgerResult.message} /></div>
				)}
			</Panel>
		</AppShell>
	);
}
