// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { notFound } from "next/navigation";
import { CandleEmptyState } from "@/components/candle-chart";
import { Icon } from "@/components/brand/icon";
import { Value } from "@/components/brand/value";
import { AppShell } from "@/components/shell";
import { Badge, Panel, Stat } from "@/components/ui";
import { ActivityStrip } from "@/components/trade/activity-strip";
import { TradeDock } from "@/components/trade/trade-dock";
import { TradeScreen } from "@/components/trade/trade-screen";
import {
	asApiError,
	getChains,
	getQuote,
	getToken,
	getTokenCandles,
	getTokenMetadata,
	type ApiError,
	type CandleTimeframe,
	type CandlesOut,
	type Chain,
	type Quote,
	type Reason,
	type Side,
} from "@/lib/api";
import {
	DEFAULT_PANEL_TIMEFRAME,
	PANEL_TIMEFRAMES,
	parsePanelCandleTimeframe,
} from "@/lib/candle-view";
import { ModeBanner } from "@/lib/live-banner";
import { getPaperFills, getPaperOrders, getPaperPositions } from "@/lib/paper-api";
import {
	ageLabel,
	changeText,
	formatUsdCompact,
	formatUsdPrice,
	initials,
	quoteKindLabel,
	sourceLabel,
} from "@/lib/live-format";
import { getProtectionProfiles, getProtectionSelection, webMode } from "@/lib/protection-api";

export const dynamic = "force-dynamic";

type SearchParams = Record<string, string | string[] | undefined>;

function one(value: string | string[] | undefined): string {
	return Array.isArray(value) ? (value[0] ?? "") : (value ?? "");
}

function readAmount(value: string): string {
	const raw = value.trim();
	return /^\d+(\.\d{1,2})?$/.test(raw) && Number(raw) > 0 ? raw : "100";
}

/** A served metric as text, or null when the source did not answer it. */
function metric(entry: { value: string | boolean | null; known: boolean } | undefined): string | null {
	if (!entry || !entry.known || entry.value === null) return null;
	return String(entry.value);
}

function usd(value: string | null): string | null {
	if (value === null) return null;
	const number = Number(value);
	return Number.isFinite(number) ? formatUsdCompact(value) : value;
}

function ageFromSeconds(value: string | null): string {
	if (value === null) return "—";
	const seconds = Number(value);
	if (!Number.isFinite(seconds) || seconds < 0) return "—";
	if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
	if (seconds < 86400) return `${(seconds / 3600).toFixed(1)}h`;
	return `${(seconds / 86400).toFixed(1)}d`;
}

function TradePicker({ chain }: { chain: string }) {
	return (
		<AppShell active="markets">
			<header className="page-head">
				<div className="titles">
					<h1>Trade</h1>
					<p className="sub">One chart, one ticket, every exit on the screen.</p>
				</div>
			</header>
			<Panel title="Choose a token" sub="chain and token address" action={<Badge tone="ghost">PAPER</Badge>}>
				<form className="stack-sm" action="/trade" method="get">
					<label className="field">
						<span>Chain</span>
						<input className="input" name="chain" defaultValue={chain || "solana"} aria-label="Chain" />
					</label>
					<label className="field">
						<span>Token address</span>
						<input className="input mono" name="token" aria-label="Token address" autoComplete="off" />
					</label>
					<div className="row">
						<button className="btn primary" type="submit">Open trade screen</button>
						<Link className="btn" href="/markets">Browse markets</Link>
					</div>
				</form>
			</Panel>
		</AppShell>
	);
}

function TradeError({ error, chain, token }: { error: ApiError; chain: string; token: string }) {
	return (
		<AppShell active="markets">
			<header className="page-head">
				<div className="titles">
					<div className="crumbs"><Link href="/markets">Markets</Link> / Trade</div>
					<h1>Token unavailable</h1>
					<p className="sub mono">{chain} / {token}</p>
				</div>
			</header>
			<ModeBanner detail="token read failed" />
			<Panel title="No token snapshot" action={<Badge tone="err">{error.code}</Badge>}>
				<div className="note err">{error.message}</div>
				<p className="small muted mt-8">No price, quote or chart is drawn from a failed read.</p>
				<div className="row mt-12">
					<Link className="btn" href={`/trade?chain=${chain}&token=${token}`}>Retry</Link>
					<Link className="btn" href="/markets">Back to markets</Link>
				</div>
			</Panel>
		</AppShell>
	);
}

export default async function TradePage({ searchParams }: { searchParams: Promise<SearchParams> }) {
	const raw = await searchParams;
	const chain = one(raw.chain).trim();
	const tokenAddress = one(raw.token).trim();
	if (!chain || !tokenAddress) return <TradePicker chain={chain} />;

	const side: Side = one(raw.side) === "sell" ? "sell" : "buy";
	const amount = readAmount(one(raw.amount));
	const timeframe = parsePanelCandleTimeframe(raw.timeframe) as CandleTimeframe;

	const tokenResult = await getToken(chain, tokenAddress)
		.then((snapshot) => ({ ok: true as const, snapshot }))
		.catch((error: unknown) => ({ ok: false as const, error: asApiError(error) }));
	if (!tokenResult.ok) {
		if (tokenResult.error.code === "NOT_FOUND" || tokenResult.error.code === "CHAIN_NOT_FOUND") {
			notFound();
		}
		return <TradeError error={tokenResult.error} chain={chain} token={tokenAddress} />;
	}
	const token = tokenResult.snapshot;

	const [quoteResult, candlesResult, chainsResult] = await Promise.all([
		getQuote({ chain, token: token.address, side, amountUsd: amount })
			.then((quote) => ({ quote, reason: null as Reason | null }))
			.catch((error: unknown) => ({
				quote: null as Quote | null,
				reason: asApiError(error).toReason(),
			})),
		getTokenCandles(chain, token.address, timeframe)
			.then((series) => ({ series: series as CandlesOut | null, error: null as ApiError | null }))
			.catch((error: unknown) => ({ series: null as CandlesOut | null, error: asApiError(error) })),
		getChains().catch(() => [] as Chain[]),
	]);

	const quote = quoteResult.quote;
	const quoteReason = quoteResult.reason;
	const [positions, orders, fills, metadata, profilesResult] = await Promise.all([
		getPaperPositions(),
		getPaperOrders(5),
		getPaperFills(5),
		getTokenMetadata(chain, token.address).catch(() => null),
		getProtectionProfiles(),
	]);
	// Smart exits read the auto profile's own tags; without them the built-in
	// fallback (Standard) still applies and the badge says so.
	const selection = await getProtectionSelection(chain, metadata?.profile.tags ?? {});
	const profiles = profilesResult.ok ? profilesResult.data : [];
	// A failed profiles/selection read is shown as a failure with its reason
	// code, never silently as an empty picker.
	const profilesError = !profilesResult.ok
		? profilesResult.error
		: !selection.ok
			? selection.error
			: null;
	const mode = webMode().toUpperCase();
	const tradeHref = (nextSide: Side) => {
		const query = new URLSearchParams({
			chain,
			token: token.address,
			side: nextSide,
			amount,
			timeframe,
		});
		return `/trade?${query.toString()}`;
	};
	const lpValue = (() => {
		const burned = metric(metadata?.liquidity.lp_burned_pct);
		const locked = metric(metadata?.liquidity.lp_locked_pct);
		if (burned !== null && Number(burned) > 0) return `${burned}% burned`;
		if (locked !== null && Number(locked) > 0) return `${locked}% locked`;
		return null;
	})();
	const safetyRows = Object.entries(metadata?.safety.checks ?? {}).map(([name, check]) => ({
		name,
		status: check.status,
	}));
	const safetyFailed = safetyRows.filter((row) => row.status === "fail").length;
	const safetyPassed = safetyRows.filter((row) => row.status === "pass").length;
	const safety = {
		rows: safetyRows,
		verdict:
			safetyFailed > 0 ? "Risk" : safetyRows.length > 0 && safetyPassed === safetyRows.length ? "Clear" : "Unknown",
		tone: (safetyFailed > 0 ? "err" : safetyRows.length > 0 && safetyPassed === safetyRows.length ? "ok" : "warn") as
			| "err"
			| "ok"
			| "warn",
	};
	const chainMeta = chainsResult.find((candidate) => candidate.id === chain);
	const chainLabel = chainMeta?.name ?? chain;
	const series = candlesResult.series;

	return (
		<AppShell active="markets">
			<header className="page-head">
				<div className="titles">
					<div className="crumbs">
						<Link href="/markets">Markets</Link> /{" "}
						<Link href={`/markets?chain=${chain}`}>{chainLabel}</Link> / {token.symbol}
					</div>
					<div className="row">
						<span className="avatar-lg" style={{ fontSize: 11 }} aria-hidden="true">
							{initials(token.symbol)}
						</span>
						<div>
							<h1>
								{token.name} <span className="muted" style={{ fontWeight: 400 }}>{token.symbol}</span>
							</h1>
							<p className="sub small">{chainLabel} · paper trade</p>
						</div>
					</div>
				</div>
				<div className="page-actions">
					<div style={{ textAlign: "right" }}>
						<div className="mono" style={{ fontSize: 20, fontWeight: 600 }}>
							{formatUsdPrice(token.price_usd)}
						</div>
						<div className="small">{changeText(token.price_change_h1)} 1h</div>
						<div className="small muted">{sourceLabel(token.source?.name)} · {ageLabel(token.source?.observed_at)}</div>
					</div>
					<Badge tone="ghost">PAPER</Badge>
					{quote ? (
						<Badge tone={quote.kind === "paper_mark" ? "warn" : "ok"}>{quoteKindLabel(quote.kind)}</Badge>
					) : (
						<Badge tone="err">{quoteReason?.code ?? "NO_QUOTE"}</Badge>
					)}
					<Link className="btn" href={`/tokens/${chain}/${token.address}`}>Token detail</Link>
				</div>
			</header>

			<div className="row mb-12" role="group" aria-label="Quick size presets">
				<span className="label">Quick size</span>
				{["25", "100", "250", "500"].map((preset) => {
					const query = new URLSearchParams({ chain, token: token.address, side, amount: preset });
					return (
						<Link
							key={preset}
							className={`btn sm${amount === preset ? " primary" : ""}`}
							href={`/trade?${query.toString()}`}
							aria-current={amount === preset ? "true" : undefined}
						>
							${preset}
						</Link>
					);
				})}
			</div>

			<ModeBanner
				source={token.source?.name}
				observedAt={token.source?.observed_at}
				stale={token.stale}
				detail={token.stale ? "no new paper order should open from this snapshot" : undefined}
			/>

			<Panel flush className="mb-12">
				<div className="grid cols-4">
					<Stat label="Price" value={formatUsdPrice(token.price_usd)} meta={`${sourceLabel(token.source?.name)} · ${ageLabel(token.source?.observed_at)}`} />
					<Stat label="Liquidity" value={formatUsdCompact(token.liquidity_usd)} meta={`${token.pairs.length} pairs · pool TVL`} />
					<Stat label="24h volume" value={formatUsdCompact(token.volume_24h_usd)} meta="pair volume, not depth" />
					<Stat label="Quote route" value={quote ? quoteKindLabel(quote.kind) : (quoteReason?.code ?? "NO_QUOTE")} tone={quote ? undefined : "err"} meta={quote ? "paper quote at this size" : "fail closed"} />
				</div>
			</Panel>

			{profilesError && (
				<p className="note err mb-12" data-testid="profiles-read-error">
					{profilesError.code}: {profilesError.message}
				</p>
			)}

			{series && series.candles.length > 0 ? (
				<TradeScreen
					chain={chain}
					tokenAddress={token.address}
					symbol={token.symbol}
					timeframe={series.timeframe}
					candles={series.candles}
					quote={quote}
					quoteReason={quoteReason}
					side={side}
					amount={amount}
					mode={webMode()}
					profiles={profiles}
					smartProfileId={selection.ok ? (selection.data.smart?.id ?? null) : null}
					initialProfileId={selection.ok ? (selection.data.profile?.id ?? null) : null}
				/>
			) : (
				<Panel title="Trade chart" sub={`${token.symbol} · ${timeframe}`}>
					<CandleEmptyState
						reason={candlesResult.error?.code ?? series?.reason ?? "CANDLES_EMPTY"}
					/>
				</Panel>
			)}

			<ActivityStrip
				windows={metadata?.windows ?? {}}
				degraded={metadata?.degraded ?? []}
				source={token.source?.name ?? null}
				observedAt={token.source?.observed_at ?? null}
				mode={webMode().toUpperCase()}
			/>

			<div className="grid cols-2 mb-12">
				<Panel
					title="Market"
					sub={metadata ? "served metadata, every value with its source" : "the metadata endpoint did not answer"}
					flush
				>
					<div className="kvgrid">
						<Value label="Market cap" value={usd(metric(metadata?.market.market_cap_usd))} mode={mode} source={sourceLabel(metadata?.market.market_cap_usd.source?.name)} age={ageLabel(metadata?.market.market_cap_usd.observed_at)}>
							{metric(metadata?.market.market_cap_usd) === null ? "Not returned by the metadata source." : undefined}
						</Value>
						<Value label="FDV" value={usd(metric(metadata?.market.fdv_usd))} mode={mode} source={sourceLabel(metadata?.market.fdv_usd.source?.name)} age={ageLabel(metadata?.market.fdv_usd.observed_at)}>
							{metric(metadata?.market.fdv_usd) === null ? "Not returned by the metadata source." : undefined}
						</Value>
						<Value label="Liquidity" value={usd(metric(metadata?.market.liquidity_usd))} mode={mode} source={sourceLabel(metadata?.market.liquidity_usd.source?.name)} age={ageLabel(metadata?.market.liquidity_usd.observed_at)}>
							{metadata?.market.liquidity_change_pct.known ? `${metadata.market.liquidity_change_pct.value}% change` : undefined}
						</Value>
						<Value label="LP" value={lpValue} mode={mode} source={sourceLabel(metadata?.liquidity.state.source?.name)} age={ageLabel(metadata?.liquidity.state.observed_at)}>
							{lpValue === null ? "No burn or lock was observed." : undefined}
						</Value>
						<Value label="Holders" value={metric(metadata?.holders.count)} mode={mode} source={sourceLabel(metadata?.holders.count.source?.name)} age={ageLabel(metadata?.holders.count.observed_at)} />
						<Value label="Top 10" value={metric(metadata?.holders.top_10_pct) === null ? null : `${metric(metadata?.holders.top_10_pct)}%`} mode={mode} source={sourceLabel(metadata?.holders.top_10_pct.source?.name)} age={ageLabel(metadata?.holders.top_10_pct.observed_at)} />
						<Value label="Dev holds" value={metric(metadata?.holders.dev_holdings_pct) === null ? null : `${metric(metadata?.holders.dev_holdings_pct)}%`} mode={mode} source={sourceLabel(metadata?.holders.dev_holdings_pct.source?.name)} age={ageLabel(metadata?.holders.dev_holdings_pct.observed_at)} />
						<Value label="Pair age" value={ageFromSeconds(metric(metadata?.pair_age_seconds))} mode={mode} source={sourceLabel(metadata?.pair_age_seconds.source?.name)} age={ageLabel(metadata?.pair_age_seconds.observed_at)} />
					</div>
				</Panel>
				<Panel title="Safety" sub="evidence, not a score" action={<Badge tone={safety.tone}>{safety.verdict}</Badge>} flush>
					<div className="checks">
						{safety.rows.map((row) => (
							<div className="ck" key={row.name}>
								<Icon name={row.status === "pass" ? "checkmark" : row.status === "fail" ? "close" : "alert-circle"} size={16} />
								<span>{row.name.replaceAll("_", " ")}</span>
								<b className={row.status === "pass" ? "ok" : row.status === "fail" ? "bad" : "unk"}>
									{row.status === "unknown" ? "—" : row.status}
								</b>
							</div>
						))}
						<div className="ck">
							<Icon name="alert-circle" size={16} />
							<span>Taxes buy / sell</span>
							<b>{metric(metadata?.safety.buy_tax_pct) ?? "—"}% / {metric(metadata?.safety.sell_tax_pct) ?? "—"}%</b>
						</div>
					</div>
				</Panel>
			</div>

			<TradeDock
				positions={positions.ok ? positions.data : []}
				orders={orders.ok ? orders.data : []}
				fills={fills.ok ? fills.data : []}
				positionsError={positions.ok ? null : positions.error}
				ordersError={orders.ok ? null : orders.error}
				fillsError={fills.ok ? null : fills.error}
			/>

			<div className="row mt-12 small muted">
				<span>Timeframe</span>
				<div className="seg" role="group" aria-label="Trade timeframe">
					{PANEL_TIMEFRAMES.map((option) => {
						const query = new URLSearchParams({ chain, token: token.address, side, amount });
						if (option.value !== DEFAULT_PANEL_TIMEFRAME) query.set("timeframe", option.value);
						return (
							<Link
								key={option.value}
								className={`btn sm${option.value === timeframe ? " primary" : ""}`}
								aria-current={option.value === timeframe ? "page" : undefined}
								href={`/trade?${query.toString()}`}
							>
								{option.label}
							</Link>
						);
					})}
				</div>
			</div>
			<div className="mtrade" aria-label="Phone trade keys">
				<Link className="btn lg buy" href={tradeHref("buy")}>Buy {token.symbol}</Link>
				<Link className="btn lg sell" href={tradeHref("sell")}>Sell {token.symbol}</Link>
			</div>
		</AppShell>
	);
}
