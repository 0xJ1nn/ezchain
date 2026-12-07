// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { AppShell } from "@/components/shell";
import { LaunchPresets } from "@/components/launch-presets";
import { Badge, ButtonLink, Meter, Panel, TokenAvatar } from "@/components/ui";
import {
	asApiError,
	getChains,
	getNewPairs,
	listFilterPresets,
	type ApiError,
	type Chain,
	type DiscoveryBonding,
	type DiscoveryFilterPreset,
	type DiscoveryNewPair,
	type NewPairsList,
	type NewPairsQuery,
	type Source,
} from "@/lib/api";
import { ModeBanner } from "@/lib/live-banner";
import { ageLabel, chainInitial, initials, shortAddress } from "@/lib/live-format";

export const dynamic = "force-dynamic";

type SearchParams = Record<string, string | string[] | undefined>;

const DEFAULT_LIMIT = 20;
const SAFETY_STATUSES = ["verified", "flagged", "unknown"] as const;

interface LaunchParams {
	chain: string;
	minAgeMinutes: string;
	maxAgeMinutes: string;
	minLiquidityUsd: string;
	minVolumeUsd: string;
	minChangePct: string;
	maxChangePct: string;
	source: string;
	safetyStatus: string;
	limit: number;
}

function one(value: string | string[] | undefined): string {
	return Array.isArray(value) ? (value[0] ?? "") : (value ?? "");
}

/** Digits and an optional decimal point only: the API rejects anything else with 422. */
function decimalText(value: string): string {
	const trimmed = value.trim();
	return /^-?\d+(\.\d+)?$/.test(trimmed) ? trimmed : "";
}

function wholeNumber(value: string, fallback: number): number {
	const parsed = Number.parseInt(value, 10);
	return Number.isInteger(parsed) && parsed > 0 ? parsed : fallback;
}

function parseParams(raw: SearchParams): LaunchParams {
	return {
		chain: one(raw.chain) || "all",
		minAgeMinutes: decimalText(one(raw.min_age_minutes)),
		maxAgeMinutes: decimalText(one(raw.max_age_minutes)),
		minLiquidityUsd: decimalText(one(raw.min_liquidity_usd)),
		minVolumeUsd: decimalText(one(raw.min_volume_usd)),
		minChangePct: decimalText(one(raw.min_change_pct)),
		maxChangePct: decimalText(one(raw.max_change_pct)),
		source: one(raw.source).trim(),
		safetyStatus: SAFETY_STATUSES.includes(one(raw.safety_status) as (typeof SAFETY_STATUSES)[number])
			? one(raw.safety_status)
			: "",
		limit: wholeNumber(one(raw.limit), DEFAULT_LIMIT),
	};
}

/** Minutes in the URL, seconds on the wire: one conversion, in one place. */
function secondsFromMinutes(minutes: string): number | undefined {
	if (minutes === "") return undefined;
	const value = Number(minutes);
	return Number.isFinite(value) && value >= 0 ? Math.round(value * 60) : undefined;
}

function queryFrom(params: LaunchParams): NewPairsQuery {
	return {
		chain: params.chain,
		limit: params.limit,
		minAgeSeconds: secondsFromMinutes(params.minAgeMinutes),
		maxAgeSeconds: secondsFromMinutes(params.maxAgeMinutes),
		minLiquidityUsd: params.minLiquidityUsd || undefined,
		minVolumeUsd: params.minVolumeUsd || undefined,
		minChangePct: params.minChangePct || undefined,
		maxChangePct: params.maxChangePct || undefined,
		source: params.source || undefined,
		safetyStatus: params.safetyStatus || undefined,
	};
}

function launchesHref(params: LaunchParams, patch: Partial<LaunchParams> = {}): string {
	const next = { ...params, ...patch };
	const query = new URLSearchParams();
	if (next.chain !== "all") query.set("chain", next.chain);
	if (next.minAgeMinutes) query.set("min_age_minutes", next.minAgeMinutes);
	if (next.maxAgeMinutes) query.set("max_age_minutes", next.maxAgeMinutes);
	if (next.minLiquidityUsd) query.set("min_liquidity_usd", next.minLiquidityUsd);
	if (next.minVolumeUsd) query.set("min_volume_usd", next.minVolumeUsd);
	if (next.minChangePct) query.set("min_change_pct", next.minChangePct);
	if (next.maxChangePct) query.set("max_change_pct", next.maxChangePct);
	if (next.source) query.set("source", next.source);
	if (next.safetyStatus) query.set("safety_status", next.safetyStatus);
	if (next.limit !== DEFAULT_LIMIT) query.set("limit", String(next.limit));
	const suffix = query.toString();
	return suffix ? `/launches?${suffix}` : "/launches";
}

interface FilterChip {
	key: keyof LaunchParams;
	label: string;
}

function filterChips(params: LaunchParams): FilterChip[] {
	const chips: FilterChip[] = [];
	if (params.chain !== "all") chips.push({ key: "chain", label: `Chain: ${params.chain}` });
	if (params.minAgeMinutes) chips.push({ key: "minAgeMinutes", label: `Age ≥ ${params.minAgeMinutes}m` });
	if (params.maxAgeMinutes) chips.push({ key: "maxAgeMinutes", label: `Age ≤ ${params.maxAgeMinutes}m` });
	if (params.minLiquidityUsd) chips.push({ key: "minLiquidityUsd", label: `Liq ≥ $${params.minLiquidityUsd}` });
	if (params.minVolumeUsd) chips.push({ key: "minVolumeUsd", label: `Vol ≥ $${params.minVolumeUsd}` });
	if (params.minChangePct) chips.push({ key: "minChangePct", label: `24h ≥ ${params.minChangePct}%` });
	if (params.maxChangePct) chips.push({ key: "maxChangePct", label: `24h ≤ ${params.maxChangePct}%` });
	if (params.source) chips.push({ key: "source", label: `Source: ${params.source}` });
	if (params.safetyStatus) chips.push({ key: "safetyStatus", label: `Safety: ${params.safetyStatus}` });
	return chips;
}

const EMPTY_CHIP: Record<keyof LaunchParams, Partial<LaunchParams>> = {
	chain: { chain: "all" },
	minAgeMinutes: { minAgeMinutes: "" },
	maxAgeMinutes: { maxAgeMinutes: "" },
	minLiquidityUsd: { minLiquidityUsd: "" },
	minVolumeUsd: { minVolumeUsd: "" },
	minChangePct: { minChangePct: "" },
	maxChangePct: { maxChangePct: "" },
	source: { source: "" },
	safetyStatus: { safetyStatus: "" },
	limit: { limit: DEFAULT_LIMIT },
};

function TokenCell({ row }: { row: DiscoveryNewPair }) {
	return (
		<Link className="row" href={`/tokens/${row.chain}/${row.token_address}`}>
			<TokenAvatar size="sm">{initials(row.symbol)}</TokenAvatar>
			<span>
				<span className="strong">{row.symbol}</span>
				<span className="sub" style={{ display: "block" }}>
					{row.name} · {shortAddress(row.token_address)}
				</span>
			</span>
		</Link>
	);
}

/** A metric's value, or an explicit unknown badge that never reads as zero. */
function MetricCell({
	value,
	known,
	source,
	observedAt,
	format,
}: {
	value: string | null;
	known: boolean;
	source: Source;
	observedAt: string;
	format?: (value: string) => string;
}) {
	const title = `${source.name} · ${ageLabel(observedAt)} old`;
	if (!known || value === null) {
		return (
			<Badge tone="warn" title={`${title} · the source did not answer`}>
				unknown
			</Badge>
		);
	}
	return (
		<span className="mono" title={title}>
			{format ? format(value) : value}
		</span>
	);
}

function usd(value: string): string {
	return `$${value}`;
}

function percent(value: string): string {
	return `${value}%`;
}

function BondingCell({ bonding }: { bonding: DiscoveryBonding }) {
	const state = bonding.migration_state;
	const stateBadge =
		state === "unknown" ? (
			<Badge tone="warn" title="The source does not provide a migration state">
				unknown
			</Badge>
		) : (
			<Badge tone={state === "migrated" ? "ok" : "info"} title={`Migration state from the source`}>
				{state}
			</Badge>
		);
	if (!bonding.progress_known || bonding.progress_pct === null) {
		return <div className="stack-sm">{stateBadge}</div>;
	}
	const pct = Math.max(0, Math.min(100, Number(bonding.progress_pct)));
	return (
		<div className="stack-sm">
			<Meter
				width={`${pct}%`}
				tone={pct >= 70 ? "warn" : undefined}
				label="Bonding curve progress"
				valueText={`${pct}%`}
			/>
			<span className="small muted mono">
				{pct}% · {stateBadge}
			</span>
		</div>
	);
}

function SafetyCell({ row }: { row: DiscoveryNewPair }) {
	const status = row.safety.status;
	const tone = status === "verified" ? "ok" : status === "flagged" ? "err" : "warn";
	return (
		<div className="stack-sm">
			<Badge tone={tone} title={row.safety.reason}>
				{status}
			</Badge>
			<span className="small muted">
				{row.safety.source?.name ?? "no source"} ·{" "}
				{ageLabel(row.safety.checked_at ?? row.observed_at)} old
			</span>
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
	const params = parseParams(raw);
	const query = queryFrom(params);
	const chips = filterChips(params);

	const [chainsOutcome, launchesOutcome, presetsOutcome] = await Promise.all([
		getChains()
			.then((chains) => ({ ok: true as const, chains }))
			.catch((error: unknown) => ({ ok: false as const, error: asApiError(error) })),
		getNewPairs(query)
			.then((list) => ({ ok: true as const, list }))
			.catch((error: unknown) => ({ ok: false as const, error: asApiError(error) })),
		listFilterPresets()
			.then((presets) => ({ ok: true as const, presets }))
			.catch((error: unknown) => ({ ok: false as const, error: asApiError(error) })),
	]);

	const chains: Chain[] = chainsOutcome.ok ? chainsOutcome.chains : [];
	const chainsError = chainsOutcome.ok ? null : chainsOutcome.error;
	const list: NewPairsList | null = launchesOutcome.ok ? launchesOutcome.list : null;
	const error = launchesOutcome.ok ? null : launchesOutcome.error;
	const presets: DiscoveryFilterPreset[] = presetsOutcome.ok ? presetsOutcome.presets : [];
	const presetsError = presetsOutcome.ok ? null : presetsOutcome.error;
	const labelFor = (id: string) => chains.find((item) => item.id === id)?.name ?? id;

	return (
		<AppShell active="launches">
			<header className="page-head">
				<div className="titles">
					<div className="crumbs">Discovery / Launches</div>
					<h1>Launches</h1>
					<p className="sub">
						Births feed. New tokens with age, liquidity, volume, change, safety and
						bonding state; one-click Trade per row. Paper mode only.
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
					className={`tab${params.chain === "all" ? " on" : ""}`}
					href={launchesHref(params, { chain: "all" })}
					aria-current={params.chain === "all" ? "page" : undefined}
				>
					All chains
				</Link>
				{chains.map((item) => (
					<Link
						key={item.id}
						className={`tab${params.chain === item.id ? " on" : ""}`}
						href={launchesHref(params, { chain: item.id })}
						aria-current={params.chain === item.id ? "page" : undefined}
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

			{chips.length > 0 && (
				<div className="row mb-12" aria-label="Active filters">
					{chips.map((chip) => (
						<Link
							key={chip.key}
							className="chip mono small"
							href={launchesHref(params, EMPTY_CHIP[chip.key])}
							aria-label={`Remove filter ${chip.label}`}
						>
							{chip.label}
							<span aria-hidden="true">×</span>
						</Link>
					))}
					<Link className="small" href="/launches">
						Clear all
					</Link>
				</div>
			)}

			{error && <ErrorPanel error={error} retryHref={launchesHref(params)} />}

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
								{list.rows.length} of {list.total} rows · limit {list.limit}
								{list.truncated ? " · truncated" : ""} · source observed{" "}
								{ageLabel(list.source.observed_at)} ago
							</span>
						</div>
					}
				>
					<form className="table-toolbar" action="/launches" method="get" role="search">
						{params.chain !== "all" && <input type="hidden" name="chain" value={params.chain} />}
						{params.limit !== DEFAULT_LIMIT && (
							<input type="hidden" name="limit" value={String(params.limit)} />
						)}
						<label className="field" style={{ minWidth: 110 }}>
							<span className="small muted">Age ≥ (min)</span>
							<input
								className="input mono"
								type="number"
								inputMode="decimal"
								min="0"
								step="any"
								name="min_age_minutes"
								defaultValue={params.minAgeMinutes}
								placeholder="5"
								aria-label="Minimum pair age in minutes"
							/>
						</label>
						<label className="field" style={{ minWidth: 110 }}>
							<span className="small muted">Age ≤ (min)</span>
							<input
								className="input mono"
								type="number"
								inputMode="decimal"
								min="0"
								step="any"
								name="max_age_minutes"
								defaultValue={params.maxAgeMinutes}
								placeholder="1440"
								aria-label="Maximum pair age in minutes"
							/>
						</label>
						<label className="field" style={{ minWidth: 120 }}>
							<span className="small muted">Min liquidity (USD)</span>
							<input
								className="input mono"
								type="number"
								inputMode="decimal"
								min="0"
								step="any"
								name="min_liquidity_usd"
								defaultValue={params.minLiquidityUsd}
								placeholder="25000"
								aria-label="Minimum liquidity in USD"
							/>
						</label>
						<label className="field" style={{ minWidth: 120 }}>
							<span className="small muted">Min volume (USD)</span>
							<input
								className="input mono"
								type="number"
								inputMode="decimal"
								min="0"
								step="any"
								name="min_volume_usd"
								defaultValue={params.minVolumeUsd}
								placeholder="10000"
								aria-label="Minimum 24h volume in USD"
							/>
						</label>
						<label className="field" style={{ minWidth: 100 }}>
							<span className="small muted">24h change ≥ %</span>
							<input
								className="input mono"
								type="number"
								inputMode="decimal"
								step="any"
								name="min_change_pct"
								defaultValue={params.minChangePct}
								placeholder="-100"
								aria-label="Minimum 24h change percent"
							/>
						</label>
						<label className="field" style={{ minWidth: 100 }}>
							<span className="small muted">24h change ≤ %</span>
							<input
								className="input mono"
								type="number"
								inputMode="decimal"
								step="any"
								name="max_change_pct"
								defaultValue={params.maxChangePct}
								placeholder="100"
								aria-label="Maximum 24h change percent"
							/>
						</label>
						<label className="field" style={{ minWidth: 120 }}>
							<span className="small muted">Source</span>
							<input
								className="input mono"
								name="source"
								defaultValue={params.source}
								placeholder="dexscreener"
								aria-label="Source name"
								maxLength={64}
							/>
						</label>
						<label className="field" style={{ minWidth: 120 }}>
							<span className="small muted">Safety</span>
							<select
								className="select"
								name="safety_status"
								defaultValue={params.safetyStatus}
								aria-label="Safety status"
							>
								<option value="">Any</option>
								{SAFETY_STATUSES.map((status) => (
									<option key={status} value={status}>
										{status}
									</option>
								))}
							</select>
						</label>
						<button className="btn" type="submit">
							Apply
						</button>
						{chips.length > 0 && (
							<Link className="btn ghost sm" href="/launches">
								Reset filters
							</Link>
						)}
						<span className="small muted" style={{ flex: "1 1 100%" }}>
							Filters are URL query params; the server re-fetches on every change. An
							unknown value never satisfies a minimum filter — it is excluded, not
							treated as zero.
						</span>
					</form>

					<LaunchPresets
						presets={presets}
						errorCode={presetsError?.code ?? null}
						current={{
							chain: params.chain,
							min_age_seconds: secondsFromMinutes(params.minAgeMinutes) ?? null,
							max_age_seconds: secondsFromMinutes(params.maxAgeMinutes) ?? null,
							min_liquidity_usd: params.minLiquidityUsd || null,
							min_volume_usd: params.minVolumeUsd || null,
							min_change_pct: params.minChangePct || null,
							max_change_pct: params.maxChangePct || null,
							source: params.source || null,
							safety_status: params.safetyStatus || null,
						}}
					/>

					{list.rows.length === 0 ? (
						<div className="panel-body">
							<div className="row mb-8">
								<Badge tone="warn">{list.reason ?? "EMPTY_RESULT"}</Badge>
								<span className="small muted">No births matched this request.</span>
							</div>
							<p className="small muted">
								The feed returned no pairs for these filters. That is an empty
								result, not a zero price.
							</p>
							<div className="row mt-12">
								<Link className="btn sm" href="/launches">
									Reset filters
								</Link>
							</div>
						</div>
					) : (
						<div className="table-wrap">
							<table className="table">
								<thead>
									<tr>
										<th scope="col">Token</th>
										<th scope="col">Chain</th>
										<th scope="col" className="num">
											Age
										</th>
										<th scope="col" className="num">
											Liquidity
										</th>
										<th scope="col" className="num">
											Vol 24h
										</th>
										<th scope="col" className="num">
											24h
										</th>
										<th scope="col">Safety</th>
										<th scope="col">Bonding</th>
										<th scope="col">Trade</th>
									</tr>
								</thead>
								<tbody>
									{list.rows.map((row) => (
										<tr key={`${row.chain}:${row.token_address}`}>
											<td>
												<TokenCell row={row} />
											</td>
											<td>
												<span className="chain">
													<span className="sq">{chainInitial(labelFor(row.chain))}</span>
													{labelFor(row.chain)}
												</span>
											</td>
											<td className="num mono">
												{row.pair_created_at === null ? (
													<Badge tone="warn" title="The source did not report the pair birth">
														unknown
													</Badge>
												) : (
													<span title={`${row.source.name} · ${ageLabel(row.observed_at)} old`}>
														{ageLabel(row.pair_created_at)}
													</span>
												)}
											</td>
											<td className="num">
												<MetricCell
													value={row.liquidity_usd.value}
													known={row.liquidity_usd.known}
													source={row.liquidity_usd.source}
													observedAt={row.observed_at}
													format={usd}
												/>
											</td>
											<td className="num">
												<MetricCell
													value={row.volume_24h_usd.value}
													known={row.volume_24h_usd.known}
													source={row.volume_24h_usd.source}
													observedAt={row.observed_at}
													format={usd}
												/>
											</td>
											<td className="num">
												<MetricCell
													value={row.price_change_h24_pct.value}
													known={row.price_change_h24_pct.known}
													source={row.price_change_h24_pct.source}
													observedAt={row.observed_at}
													format={percent}
												/>
											</td>
											<td>
												<SafetyCell row={row} />
											</td>
											<td>
												<BondingCell bonding={row.bonding} />
											</td>
											<td>
												<ButtonLink
													href={`/tokens/${row.chain}/${row.token_address}`}
													size="sm"
												>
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
								• <span className="ink">Bonding</span> and{" "}
								<span className="ink">migration</span> come from the source when it
								provides them; otherwise they are unknown, never zero.
							</div>
							<div>
								• <span className="ink">Safety</span> is fail-closed evidence. A miss
								is not a pass; execution gates stay fail-closed.
							</div>
							<div>
								• <span className="ink">Trade</span> opens the token quote panel.
								No row trades from the feed itself.
							</div>
						</div>
					</Panel>
					<Panel title="Source & freshness" sub="reason codes, no silent fallback">
						<div className="stack-sm small muted">
							<div>
								<Badge tone="ghost">PAPER</Badge> paper mode only; there is no live
								trading on this page.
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
