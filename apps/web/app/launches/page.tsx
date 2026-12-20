// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { AppShell } from "@/components/shell";
import { Badge, ButtonLink, Meter, Panel, TokenAvatar } from "@/components/ui";
import { ChecksCell, MetadataCell } from "@/components/metadata-cells";
import {
	asApiError,
	getChains,
	getNewPairs,
	getTokenMetadata,
	isLiveMode,
	type ApiError,
	type Chain,
	type DiscoveryNewPair,
	type TokenMetadata,
} from "@/lib/api";
import { ModeBanner } from "@/lib/live-banner";
import { ValueProvenance } from "@/components/value-provenance";
import { ageLabel, initials, shortAddress } from "@/lib/live-format";

export const dynamic = "force-dynamic";

type SearchParams = Record<string, string | string[] | undefined>;

function one(value: string | string[] | undefined): string {
	return Array.isArray(value) ? (value[0] ?? "") : (value ?? "");
}

function launchesHref(chain: string): string {
	return chain === "all" ? "/launches" : `/launches?chain=${encodeURIComponent(chain)}`;
}

function TokenCell({ row, chainName }: { row: DiscoveryNewPair; chainName: string }) {
	return (
		<Link className="row" href={`/tokens/${row.chain}/${row.token_address}`}>
			<TokenAvatar size="sm">{initials(row.symbol)}</TokenAvatar>
			<span>
				<span className="strong">{row.symbol}</span>
				<span className="sub" style={{ display: "block" }}>
					{row.name} · {chainName} · {shortAddress(row.token_address)}
				</span>
			</span>
		</Link>
	);
}

// Safety is a verdict from named checks. Unknown is a warning, never a pass, and the
// reason code is printed so a reader never has to trust a colour.
function safetyTone(status: DiscoveryNewPair["safety"]["status"]) {
	return status === "verified" ? "ok" : status === "flagged" ? "err" : "warn";
}

function SafetyCell({ row }: { row: DiscoveryNewPair }) {
	const { safety } = row;
	return (
		<>
			<Badge tone={safetyTone(safety.status)} title={safety.reason}>
				{safety.status} · {safety.reason}
			</Badge>
			<span className="sub" style={{ display: "block" }}>
				{safety.source && safety.checked_at
					? `${safety.source.name} · checked ${ageLabel(safety.checked_at)} ago`
					: "no source answered"}
			</span>
			{row.trade_warning && (
				<span className="sub" style={{ display: "block" }}>
					Trade warning · {row.trade_warning}
				</span>
			)}
		</>
	);
}

function LpCustodyCell({ row }: { row: DiscoveryNewPair }) {
	const check = row.safety.checks.find((entry) => entry.name === "lp_custody");
	if (!check) {
		return (
			<>
				<Badge tone="warn" title="The safety source returned no LP custody check">
					unknown · SAFETY_UNKNOWN
				</Badge>
				<span className="sub" style={{ display: "block" }}>
					not checked
				</span>
			</>
		);
	}
	return (
		<>
			<Badge tone={check.status === "verified" ? "ok" : check.status === "flagged" ? "err" : "warn"} title={check.reason}>
				{check.status} · {check.reason}
			</Badge>
			{check.observed && (
				<span className="sub" style={{ display: "block" }}>
					{check.observed}
				</span>
			)}
		</>
	);
}

function CurveCell({ row }: { row: DiscoveryNewPair }) {
	const pct = row.bonding.progress_pct === null ? null : Number(row.bonding.progress_pct);
	if (pct === null || !Number.isFinite(pct)) {
		return <span className="small muted mono">—</span>;
	}
	const clamped = Math.max(0, Math.min(100, pct));
	return (
		<div>
			<Meter
				width={`${clamped}%`}
				tone={clamped >= 70 ? "warn" : undefined}
				label="Curve progress"
				valueText={`${clamped}%`}
			/>
			<span className="small muted mono">{clamped}%</span>
		</div>
	);
}

function ErrorPanel({ error, retryHref }: { error: ApiError; retryHref: string }) {
	const rateLimited = error.code === "RATE_LIMITED" || error.status === 429;
	return (
		<Panel
			title={rateLimited ? "Rate limited" : "Launches unavailable"}
			action={<Badge tone="err">{error.code}</Badge>}
			footer={
				<div className="between">
					<span>Reason code and message come from the API unchanged.</span>
					<Link className="small" href={retryHref}>
						Retry →
					</Link>
				</div>
			}
		>
			<div className={`note ${rateLimited ? "warn" : "err"}`}>{error.message}</div>
			<p className="small muted mt-8">
				{rateLimited
					? "The upstream feed is throttling. No rows are shown rather than inventing a snapshot; wait and retry."
					: "No rows are shown for this request. The page does not substitute fixture data for a failed read."}
			</p>
			{error.retryable && (
				<p className="small muted mt-8">
					The API marks this failure retryable. Nothing was sent and no state changed.
				</p>
			)}
		</Panel>
	);
}

export default async function LaunchesPage({
	searchParams,
}: {
	searchParams: Promise<SearchParams>;
}) {
	const raw = await searchParams;
	const chain = one(raw.chain) || "all";

	const [chainsOutcome, launchesOutcome] = await Promise.all([
		getChains()
			.then((chains) => ({ ok: true as const, chains }))
			.catch((error: unknown) => ({ ok: false as const, error: asApiError(error) })),
		getNewPairs({ chain, limit: 5 })
			.then((list) => ({ ok: true as const, list }))
			.catch((error: unknown) => ({ ok: false as const, error: asApiError(error) })),
	]);

	const chains: Chain[] = chainsOutcome.ok ? chainsOutcome.chains : [];
	const chainsError = chainsOutcome.ok ? null : chainsOutcome.error;
	const list = launchesOutcome.ok ? launchesOutcome.list : null;
	const error = launchesOutcome.ok ? null : launchesOutcome.error;
	const labelFor = (id: string) => chains.find((item) => item.id === id)?.name ?? id;
	const metadataFor = (row: DiscoveryNewPair) => metadataByRow.get(`${row.chain}:${row.token_address}`);
	const renderedAt = Date.now();
	// One metadata read per row, at most four at a time (the client hook's cap, not an
	// unbounded fan-out per render) and each with its own failure. A row whose read
	// failed keeps its market columns and prints the reason where metadata is
	// missing, instead of being dropped or filled with a guess.
	const metadataByRow = new Map<
		string,
		{ metadata: TokenMetadata | null; error: string | null }
	>();
	if (list) {
		const rows = list.rows;
		for (let start = 0; start < rows.length; start += 4) {
			await Promise.all(
				rows.slice(start, start + 4).map(async (row) => {
					const key = `${row.chain}:${row.token_address}`;
					try {
						metadataByRow.set(key, {
							metadata: await getTokenMetadata(row.chain, row.token_address),
							error: null,
						});
					} catch (caught: unknown) {
						metadataByRow.set(key, { metadata: null, error: asApiError(caught).code });
					}
				}),
			);
		}
	}
	const mode = isLiveMode() ? "live" : "fixture";

	return (
		<AppShell active="launches">
			<header className="page-head">
				<div className="titles">
					<div className="crumbs">Discovery / Launches</div>
					<h1>Launches</h1>
					<p className="sub">
						Births feed. New tokens with pair age, source age, safety evidence and LP
						custody; one-click Trade per row. This build executes in paper; live is a
						first-class mode, off by default and owner-gated.
					</p>
				</div>
				<div className="page-actions">
					<Link className="btn" href="/markets">
						Markets
					</Link>
					<Link className="btn primary" href="/">
						Dashboard
					</Link>
				</div>
			</header>

			<ModeBanner
				source={list?.source.name ?? "unavailable"}
				observedAt={list?.source.observed_at}
				stale={list?.stale ?? false}
			/>

			<div className="tabs mb-12" role="group" aria-label="Launch chains">
				<Link
					className={`tab${chain === "all" ? " on" : ""}`}
					href={launchesHref("all")}
					aria-current={chain === "all" ? "page" : undefined}
				>
					All chains
				</Link>
				{chains.map((item) => (
					<Link
						key={item.id}
						className={`tab${chain === item.id ? " on" : ""}`}
						href={launchesHref(item.id)}
						aria-current={chain === item.id ? "page" : undefined}
						title={`${item.name} · ${item.tier} · ${item.capabilities.quote_kind}`}
					>
						{item.name}
					</Link>
				))}
				{chainsError && (
					<span className="small muted" title={chainsError.message}>
						Chain registry unavailable · {chainsError.code}
					</span>
				)}
			</div>

			{error && <ErrorPanel error={error} retryHref={launchesHref(chain)} />}

			{!error && list && (
				<Panel
					flush
					title="New token births"
					sub="newest first · every number carries source and age"
					action={
						list.stale ? (
							<Badge tone="warn">STALE</Badge>
						) : (
							<Badge tone="ghost">PAPER</Badge>
						)
					}
					footer={
						<div className="between">
							<span>
								Births feed · paper mode · unknown is <span className="mono">—</span>,
								never a guess.
							</span>
							<span>
								{list.rows.length} rows · limit {list.limit} · {list.tradeable_on_page}{" "}
							tradeable · source observed{" "}
								<ValueProvenance
									mode={isLiveMode() ? "live" : "fixture"}
									source={list.source.name}
									observedAt={list.source.observed_at}
									status={list.stale ? "stale" : "fresh"}
								/>{" "}
							· page 1/1
							</span>
						</div>
					}
				>
					{list.rows.length === 0 ? (
						<div className="panel-body">
							<div className="row mb-8">
								<Badge tone="warn">{list.reason ?? "EMPTY_RESULT"}</Badge>
								<span className="small muted">No births matched this request.</span>
							</div>
							<p className="small muted">
								The feed returned no pairs for this chain. That is an empty result,
								not a zero price.
							</p>
							<div className="row mt-12">
								<Link className="btn sm" href={launchesHref("all")}>
									Reset filters
								</Link>
							</div>
						</div>
					) : (
						<div className="table-wrap">
							<table className="table">
								<thead>
									<tr>
										<th scope="col">Launch</th>
										<th scope="col" className="num">
											Age
									</th>
										<th scope="col">Source · age</th>
										<th scope="col">Curve progress</th>
										<th scope="col">Safety</th>
										<th scope="col">LP custody</th>
										<th scope="col" className="num">
											Price
										</th>
										<th scope="col" className="num col-hide-sm">
											Market cap
										</th>
										<th scope="col" className="num">
											Liquidity
										</th>
										<th scope="col" className="num col-hide-sm">
											Holders
										</th>
										<th scope="col" className="num col-hide-sm">
											5m
										</th>
										<th scope="col" className="num col-hide-sm">
											1h
										</th>
										<th scope="col" className="num col-hide-sm">
											BSR
										</th>
										<th scope="col" className="num col-hide-sm">
											Volume
										</th>
										<th scope="col">Checks</th>
										<th scope="col">Trade</th>
									</tr>
								</thead>
								<tbody>
									{list.rows.map((row) => (
										<tr
											key={`${row.chain}:${row.token_address}`}
											data-tradeable={row.tradeable ? "true" : "false"}
										>
											<td>
												<TokenCell row={row} chainName={labelFor(row.chain)} />
											</td>
											<td className="num mono">
												{row.pair_created_at
													? ageLabel(row.pair_created_at)
													: row.pair_age_seconds === null
														? "—"
														: `${Math.round(row.pair_age_seconds / 60)}m`}
											</td>
											<td className="small">
												{row.source.name} · {ageLabel(row.source.observed_at)} ago
											</td>
											<td>
												<CurveCell row={row} />
											</td>
											<td>
												<SafetyCell row={row} />
											</td>
											<td>
												<LpCustodyCell row={row} />
											</td>
											<td className="num">
												<MetadataCell metric={metadataFor(row)?.metadata?.market.price_usd} format="price" reason={metadataFor(row)?.error ?? "No price reported"} now={renderedAt} />
											</td>
											<td className="num col-hide-sm">
												<MetadataCell metric={metadataFor(row)?.metadata?.market.market_cap_usd} format="usd" reason={metadataFor(row)?.error ?? "No market cap reported"} now={renderedAt} />
											</td>
											<td className="num">
												<MetadataCell metric={metadataFor(row)?.metadata?.market.liquidity_usd} format="usd" reason={metadataFor(row)?.error ?? "No pool liquidity reported"} now={renderedAt} />
											</td>
											<td className="num col-hide-sm">
												<MetadataCell metric={metadataFor(row)?.metadata?.holders.count} format="count" reason={metadataFor(row)?.error ?? "Holders are not indexed"} now={renderedAt} />
											</td>
											<td className="num col-hide-sm">
												<MetadataCell metric={metadataFor(row)?.metadata?.windows["5m"]?.price_change_pct} format="percent" reason={metadataFor(row)?.error ?? "Pair younger than 5m"} now={renderedAt} />
											</td>
											<td className="num col-hide-sm">
												<MetadataCell metric={metadataFor(row)?.metadata?.windows["1h"]?.price_change_pct} format="percent" reason={metadataFor(row)?.error ?? "Pair younger than 1h"} now={renderedAt} />
											</td>
											<td className="num col-hide-sm">
												<MetadataCell metric={metadataFor(row)?.metadata?.windows["24h"]?.bsr} format="ratio" reason={metadataFor(row)?.error ?? "Not enough trades"} now={renderedAt} />
											</td>
											<td className="num col-hide-sm">
												<MetadataCell metric={metadataFor(row)?.metadata?.windows["24h"]?.buy_volume_usd} format="usd" reason={metadataFor(row)?.error ?? "No volume reported"} now={renderedAt} />
											</td>
											<td>
												<ChecksCell metadata={metadataFor(row)?.metadata ?? undefined} now={renderedAt} />
											</td>
											<td>
												<ButtonLink href={`/tokens/${row.chain}/${row.token_address}`} size="sm">
													Trade
												</ButtonLink>
											</td>
										</tr>
									))}
								</tbody>
							</table>
						</div>
					)}
				</Panel>
			)}

			{!error && list && list.rows.length > 0 && (
				<div className="split mt-16">
					<Panel title="How to read this feed" sub="what each column is allowed to claim">
						<div className="stack-sm small muted">
							<div>
								• <span className="ink">Age</span> is the token birth age from the
								first observed pair, not quote freshness.
							</div>
							<div>
								• <span className="ink">Source · age</span> is when the discovery
								source observed the pair row ({mode} data mode).
							</div>
							<div>
								• <span className="ink">Curve progress</span> is the bonding curve
								fill where the source reports it; <span className="mono">—</span>{" "}
								means the source did not report one.
							</div>
							<div>
								• <span className="ink">Safety</span> aggregates the named checks from
								the token safety source. A miss is not a pass: <span className="mono">unknown</span>{" "}
								carries its reason (<span className="mono">SAFETY_UNKNOWN</span>,{" "}
								<span className="mono">SAFETY_CHECK_DEFERRED</span>) and execution gates
								stay fail-closed.
							</div>
							<div>
								• <span className="ink">LP custody</span> is the{" "}
								<span className="mono">lp_custody</span> safety check (locked or burned
								share); it is evidence about the pool, not a wallet or a key.
							</div>
							<div>
								• <span className="ink">Dev history</span> has no API field in this
								build, so the column was removed rather than rendered as a permanent
								unknown (<span className="mono">SAFETY_NOT_IMPLEMENTED</span>).
							</div>
							<div>
								• <span className="ink">Trade</span> opens the token quote panel. No row
								trades from the feed itself.
							</div>
						</div>
					</Panel>
					<Panel title="Source & freshness" sub="reason codes, no silent fallback">
						<div className="stack-sm small muted">
							<div>
								<Badge tone="ghost">MODE</Badge> paper and live are first-class modes;
								live is off by default and owner-gated, so trades here execute in paper.
							</div>
							<div>
								<Badge tone="ghost">FIXTURE</Badge> local sample data in fixture
								mode; never presented as live.
							</div>
							<div>
								<Badge tone="warn">unknown</Badge> not checked · no value is
								assumed.
							</div>
							<div>
								<Badge tone="ghost">—</Badge> unknown is an em dash, never zero.
							</div>
						</div>
					</Panel>
				</div>
			)}
		</AppShell>
	);
}
