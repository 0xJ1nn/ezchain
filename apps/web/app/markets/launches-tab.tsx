// SPDX-License-Identifier: AGPL-3.0-or-later
// The Launches tab of /markets, ported from the approved board frame 10
// (design/brand/app.html screen f43: filter chips, saved presets, the New pairs
// card with bonding progress and the Migrated badge). Filters are URL state the
// server re-reads; money is compact as the board writes it; a value the source
// did not answer is an em dash, never a zero or a pass.
import Link from "next/link";
import { AssetLabel } from "@/components/asset-label";
import { Icon } from "@/components/brand/icon";
import { tokenColor } from "@/components/coin";
import { LaunchPresets } from "@/components/launch-presets";
import { Badge, ButtonLink, Panel } from "@/components/ui";
import {
	asApiError,
	getChains,
	getNewPairs,
	isLiveMode,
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
import {
	ageLabel,
	changeText,
	formatUsdCompact,
	formatUsdPrice,
	sourceLabel,
} from "@/lib/live-format";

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
		safetyStatus:
			(params.safetyStatus as NewPairsQuery["safetyStatus"]) || undefined,
	};
}

const TAB = "/markets?tab=launches";

function launchesHref(params: LaunchParams, patch: Partial<LaunchParams> = {}): string {
	const next = { ...params, ...patch };
	const query = new URLSearchParams({ tab: "launches" });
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
	return `/markets?${query.toString()}`;
}

interface FilterChip {
	key: keyof LaunchParams;
	text: string;
	value: string;
}

function filterChips(params: LaunchParams, labelFor: (id: string) => string): FilterChip[] {
	const chips: FilterChip[] = [];
	if (params.chain !== "all") chips.push({ key: "chain", text: "Chain", value: labelFor(params.chain) });
	if (params.minAgeMinutes) chips.push({ key: "minAgeMinutes", text: "Age ≥", value: `${params.minAgeMinutes}m` });
	if (params.maxAgeMinutes) chips.push({ key: "maxAgeMinutes", text: "Age < ", value: `${params.maxAgeMinutes}m` });
	if (params.minLiquidityUsd) {
		chips.push({ key: "minLiquidityUsd", text: "Liquidity ≥", value: formatUsdCompact(params.minLiquidityUsd) });
	}
	if (params.minVolumeUsd) {
		chips.push({ key: "minVolumeUsd", text: "Volume ≥", value: formatUsdCompact(params.minVolumeUsd) });
	}
	if (params.minChangePct) chips.push({ key: "minChangePct", text: "24h ≥", value: `${params.minChangePct}%` });
	if (params.maxChangePct) chips.push({ key: "maxChangePct", text: "24h ≤", value: `${params.maxChangePct}%` });
	if (params.source) chips.push({ key: "source", text: "Source", value: params.source });
	if (params.safetyStatus) chips.push({ key: "safetyStatus", text: "Safety", value: params.safetyStatus });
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

/** A metric's formatted value, or an em dash that never reads as zero. */
function MetricCell({
	value,
	known,
	source,
	observedAt,
	format,
	reason,
}: {
	value: string | null;
	known: boolean;
	source: Source;
	observedAt: string;
	format?: (value: string) => string;
	reason: string;
}) {
	const title = `${sourceLabel(source?.name)} · ${ageLabel(observedAt)} ago`;
	if (!known || value === null) {
		return (
			<span className="unk" title={`${reason} · ${title}`}>
				—
			</span>
		);
	}
	return (
		<span className="mono" title={title}>
			{format ? format(value) : value}
		</span>
	);
}

/** The board's bonding cell (f43): a progress bar, the Migrated badge, or an em dash. */
function BondingCell({ bonding }: { bonding: DiscoveryBonding }) {
	if (bonding.migration_state === "migrated") {
		return <span className="badge green">Migrated</span>;
	}
	if (!bonding.progress_known || bonding.progress_pct === null) {
		return (
			<span
				className="unk"
				title="The source does not provide a migration state"
			>
				—
			</span>
		);
	}
	const pct = Math.max(0, Math.min(100, Number(bonding.progress_pct)));
	return (
		<div className="progress" style={{ width: 120 }}>
			<div className="track">
				<div className="fill" style={{ width: `${pct}%` }} />
			</div>
			<div className="meta">
				<span>Bonding</span>
				<span>{pct}%</span>
			</div>
		</div>
	);
}

/**
 * The board's checks badge (f43, checksH): verified count over the named checks,
 * unknown counted as unknown and never as a pass. Without named checks the
 * aggregate status stands alone, and an unknown status is an em dash.
 */
function ChecksCell({ row }: { row: DiscoveryNewPair }) {
	const checks = row.safety.checks;
	if (checks.length === 0) {
		if (row.safety.status === "unknown") {
			return (
				<span className="unk" title={row.safety.reason}>
					—
				</span>
			);
		}
		return (
			<Badge tone={row.safety.status === "verified" ? "ok" : "err"} title={row.safety.reason}>
				{row.safety.status}
			</Badge>
		);
	}
	const verified = checks.filter((check) => check.status === "verified").length;
	const unknown = checks.filter((check) => check.status === "unknown").length;
	const tone =
		verified === checks.length
			? "green"
			: unknown > 0 || verified * 7 >= checks.length * 5
				? "amber"
				: "red";
	const title = checks
		.map((check) => `${check.name.replaceAll("_", " ")}: ${check.status}`)
		.join(" · ");
	return (
		<span className={`badge ${tone}`} title={title}>
			{verified} of {checks.length}
			{unknown > 0 ? ` · ${unknown} unknown` : ""}
		</span>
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

export default async function LaunchesTab({ raw }: { raw: SearchParams }) {
	const params = parseParams(raw);
	const query = queryFrom(params);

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
	const chips = filterChips(params, labelFor);

	return (
		<>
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

			<div className="fchips mb-12" aria-label="Active filters" data-testid="launch-filters-row">
				<span className="label" style={{ marginRight: 4 }}>
					Filters
				</span>
				{chips.map((chip) => (
					<span key={chip.key} className="fchip">
						{chip.text} <b>{chip.value}</b>
						<Link
							href={launchesHref(params, EMPTY_CHIP[chip.key])}
							aria-label={`Remove filter ${chip.text} ${chip.value}`}
						>
							<Icon name="close" size={12} />
						</Link>
					</span>
				))}
				<a className="btn sm ghost" href="#launch-filters">
					<Icon name="funnel" size={12} />
					Add filter
				</a>
				{chips.length > 0 && (
					<Link className="small" href={TAB}>
						Clear all
					</Link>
				)}
			</div>

			{error && <ErrorPanel error={error} retryHref={launchesHref(params)} />}

			{!error && list && (
				<div className="card flush-card mb-12" data-testid="launches-card">
					<div className="card-hd">
						<h3>New pairs</h3>
						{list.stale ? (
							<Badge tone="warn">STALE</Badge>
						) : isLiveMode() ? (
							<span className="badge blue">
								<span className="dot live" />
								Live
							</span>
						) : (
							<Badge tone="ghost">fixture data</Badge>
						)}
						<span className="end">
							<span className="small muted">
								{list.rows.length} of {list.total} rows · newest first
							</span>
						</span>
					</div>

					<form
						id="launch-filters"
						className="table-toolbar"
						action="/markets"
						method="get"
						role="search"
						style={{ padding: "12px 16px" }}
					>
						<input type="hidden" name="tab" value="launches" />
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
							<Link className="btn ghost sm" href={TAB}>
								Reset filters
							</Link>
						)}
						<span className="small muted" style={{ flex: "1 1 100%" }}>
							Filters are URL query params; the server re-fetches on every change. An
							unknown value never satisfies a minimum filter — it is excluded, not
							treated as zero.
						</span>
					</form>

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
								<Link className="btn sm" href={TAB}>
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
										<th scope="col">Age</th>
										<th scope="col" className="num">
											Price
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
										<th scope="col">Bonding</th>
										<th scope="col">Checks</th>
										<th scope="col">
											<span className="sr-only">Trade</span>
										</th>
									</tr>
								</thead>
								<tbody>
									{list.rows.map((row) => {
										const age = row.pair_created_at ? ageLabel(row.pair_created_at) : null;
										return (
											<tr key={`${row.chain}:${row.token_address}`}>
												<td>
													<Link className="row" href={`/tokens/${row.chain}/${row.token_address}`}>
														<AssetLabel
															symbol={row.symbol}
															name={row.name}
															chain={row.chain}
															chainName={labelFor(row.chain)}
															color={tokenColor(row.symbol)}
														/>
													</Link>
												</td>
												<td className="num mono">
													{age === null ? (
														<span className="unk" title="The source did not report the pair birth">
															—
														</span>
													) : (
														<span
															className={/m$/.test(age) ? "up" : "muted"}
															title={`${sourceLabel(row.source.name)} · ${ageLabel(row.observed_at)} ago`}
														>
															{age}
														</span>
													)}
												</td>
												<td className="num">
													<MetricCell
														value={row.price_usd.value}
														known={row.price_usd.known}
														source={row.price_usd.source}
														observedAt={row.observed_at}
														format={formatUsdPrice}
														reason="No price reported"
													/>
												</td>
												<td className="num">
													<MetricCell
														value={row.liquidity_usd.value}
														known={row.liquidity_usd.known}
														source={row.liquidity_usd.source}
														observedAt={row.observed_at}
														format={formatUsdCompact}
														reason="No pool liquidity reported"
													/>
												</td>
												<td className="num">
													<MetricCell
														value={row.volume_24h_usd.value}
														known={row.volume_24h_usd.known}
														source={row.volume_24h_usd.source}
														observedAt={row.observed_at}
														format={formatUsdCompact}
														reason="No 24h volume reported"
													/>
												</td>
												<td className="num">
													<MetricCell
														value={row.price_change_h24_pct.value}
														known={row.price_change_h24_pct.known}
														source={row.price_change_h24_pct.source}
														observedAt={row.observed_at}
														format={changeText}
														reason="No 24h change reported"
													/>
												</td>
												<td>
													<BondingCell bonding={row.bonding} />
												</td>
												<td>
													<ChecksCell row={row} />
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
										);
									})}
								</tbody>
							</table>
						</div>
					)}
				</div>
			)}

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
								provides them; otherwise they are an em dash, never zero.
							</div>
							<div>
								• <span className="ink">Checks</span> is fail-closed evidence. An
								unknown check is counted unknown, never a pass.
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
								<span className="unk">—</span> unknown is an em dash, never zero.
							</div>
						</div>
					</Panel>
				</div>
			)}
		</>
	);
}
