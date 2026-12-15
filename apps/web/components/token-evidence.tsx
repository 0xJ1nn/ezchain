// SPDX-License-Identifier: AGPL-3.0-or-later
// The token page's safety strip, Safety card and Informatics card, ported from the
// approved board frame 7 (design/brand/app.html screen f40: the Safety strip card,
// the Informatics card and the Safety card). Every value is formatted as the board
// formats it (492.9K, 4y, 18.4%) and carries its source and age; a check the source
// did not answer is an em dash counted as unknown, never a pass.
import { Icon } from "@/components/brand/icon";
import type {
	EvidenceField,
	MetadataCheck,
	MetadataMetric,
	Source,
	TokenMetadata,
	TokenSafetyReport,
} from "@/lib/api";
import {
	ageLabel,
	ageLabelSpaced,
	formatAmountCompact,
	formatUsdCompact,
	sourceLabel,
} from "@/lib/live-format";

/** A metric from the metadata read model as the same evidence shape the token report uses. */
export function metricEvidence(metric: MetadataMetric | null | undefined): EvidenceField {
	const raw = metric?.value;
	const value = typeof raw === "string" ? raw : raw === null || raw === undefined ? null : String(raw);
	const known = Boolean(metric?.known) && value !== null;
	return {
		value,
		known,
		status: known ? "known" : "unknown",
		source: metric?.source ?? null,
		observed_at: metric?.observed_at ?? null,
		age_seconds: null,
	};
}

/** The metadata answer where it has one, the token report's field otherwise. */
function prefer(metadata: EvidenceField | null, report: EvidenceField): EvidenceField {
	return metadata?.known ? metadata : report;
}

function knownField(field: EvidenceField): boolean {
	return field.known && field.value !== null;
}

/** The board's short provenance: source and age, as in a chip's muted span. */
function sourceShort(source: Source | null, observedAt: string | null): string {
	if (!source && !observedAt) return "Not indexed";
	return `${sourceLabel(source?.name)} · ${ageLabel(observedAt)}`;
}

/** The board's title provenance: source and age in words, e.g. "DexScreener · 4 s ago". */
function sourceTitle(source: Source | null, observedAt: string | null): string {
	if (!source && !observedAt) return "Source unknown";
	return `${sourceLabel(source?.name)} · ${ageLabelSpaced(observedAt)} ago`;
}

/** The first number in a served value ("top10=18.40%" reads 18.4), or null. */
function numberOf(value: string | null): number | null {
	if (value === null) return null;
	const match = value.match(/-?\d+(?:\.\d+)?/);
	if (!match) return null;
	const parsed = Number(match[0]);
	return Number.isFinite(parsed) ? parsed : null;
}

/** Percent stripped of trailing zeros, as the board writes it: 18.4%, 2.1%, 0%. */
function pctOf(value: string | null): string | null {
	const parsed = numberOf(value);
	if (parsed === null) return null;
	return `${Number(parsed.toFixed(1))}%`;
}

function percentField(field: EvidenceField): string | null {
	return knownField(field) ? pctOf(field.value) : null;
}

/** Pair age in the board's units: 4y, 3mo, 12d, 5h, 4m. */
function ageOf(field: EvidenceField): string | null {
	if (!knownField(field)) return null;
	const seconds = numberOf(field.value);
	if (seconds === null || seconds < 0) return null;
	if (seconds >= 365 * 86_400) return `${Math.floor(seconds / (365 * 86_400))}y`;
	if (seconds >= 30 * 86_400) return `${Math.floor(seconds / (30 * 86_400))}mo`;
	if (seconds >= 86_400) return `${Math.floor(seconds / 86_400)}d`;
	if (seconds >= 3600) return `${Math.floor(seconds / 3600)}h`;
	if (seconds >= 60) return `${Math.floor(seconds / 60)}m`;
	return `${Math.floor(seconds)}s`;
}

/**
 * An authority field as the board reads it. The report's value is "0" when the
 * authority is revoked and "1" when it is present (an SVM block carries the same
 * status in its JSON); the EVM freeze field answers with its reason when the
 * standard has no freeze authority at all.
 */
type Authority = "revoked" | "present" | "unknown";

function authorityOf(field: EvidenceField): Authority {
	if (!knownField(field)) return "unknown";
	const value = field.value ?? "";
	if (value === "0" || /"status"\s*:\s*"0"/.test(value)) return "revoked";
	if (value === "1" || /"status"\s*:\s*"1"/.test(value)) return "present";
	if (value === "no_freeze_authority_evm_standard") return "revoked";
	return "unknown";
}

/** One tax field as a percent; a Solana transfer fee names both sides with one rate. */
function taxOf(field: EvidenceField): string | null {
	if (!knownField(field)) return null;
	const value = (field.value ?? "").replace("transfer_fee=", "").trim();
	if (value === "none") return "0%";
	return pctOf(value);
}

/** A metadata check as the same evidence shape, so one resolver serves both reads. */
function checkEvidence(check: MetadataCheck | undefined): EvidenceField | null {
	if (!check) return null;
	return {
		value: check.value === null || check.value === undefined ? null : String(check.value),
		known: check.status !== "unknown" && check.value !== null && check.value !== undefined,
		status: check.status === "unknown" ? "unknown" : "known",
		source: check.source ?? null,
		observed_at: check.observed_at ?? null,
		age_seconds: null,
	};
}

type CheckStatus = "ok" | "bad" | "warn" | "unk";

interface ResolvedCheck {
	key: string;
	label: string;
	status: CheckStatus;
	display: string | null;
	reason: string;
	field: EvidenceField;
}

function lpText(
	report: TokenSafetyReport,
	metadata: TokenMetadata | null,
): { text: string | null; status: CheckStatus; field: EvidenceField } {
	const state = metadata ? metricEvidence(metadata.liquidity.state) : null;
	const burned = metadata ? metricEvidence(metadata.liquidity.lp_burned_pct) : null;
	const locked = metadata ? metricEvidence(metadata.liquidity.lp_locked_pct) : null;
	if (state && knownField(state)) {
		const kind = state.value;
		const pct = pctOf(kind === "locked" ? locked?.value ?? null : burned?.value ?? null);
		const text =
			kind === "burned"
				? `LP burned ${pct ?? "?"}`
				: kind === "locked"
					? `Locked ${pct ?? "?"}`
					: "Unlocked";
		const checkStatus = metadata?.safety.checks.lp_burned_or_locked?.status;
		const status: CheckStatus =
			checkStatus === "pass" ? "ok" : checkStatus === "fail" ? "bad" : "unk";
		return { text: status === "unk" ? null : text, status, field: state };
	}
	const field = report.lp_burned_or_locked;
	const pct = percentField(field);
	if (pct === null) return { text: null, status: "unk", field };
	const lockedPct = numberOf(field.value);
	return {
		text: `Locked ${pct}`,
		status: lockedPct !== null && lockedPct >= 90 ? "ok" : "bad",
		field,
	};
}

/** The board's nine Safety rows (fSafe), resolved from the report and the metadata read. */
function resolvedChecks(
	report: TokenSafetyReport,
	metadata: TokenMetadata | null,
): ResolvedCheck[] {
	const checks = metadata?.safety.checks ?? {};
	const authority = (
		key: string,
		label: string,
		checkName: string,
		field: EvidenceField,
	): ResolvedCheck => {
		const check = checks[checkName];
		if (check) {
			const evidence = checkEvidence(check) ?? field;
			return {
				key,
				label,
				status: check.status === "pass" ? "ok" : check.status === "fail" ? "bad" : "unk",
				display: check.status === "pass" ? "Yes" : check.status === "fail" ? "No" : null,
				reason: check.reason ?? "No authority read",
				field: evidence,
			};
		}
		const state = authorityOf(field);
		return {
			key,
			label,
			status: state === "revoked" ? "ok" : state === "present" ? "bad" : "unk",
			display: state === "revoked" ? "Yes" : state === "present" ? "No" : null,
			reason: "No authority read",
			field,
		};
	};
	const percentCheck = (
		key: string,
		label: string,
		checkName: string,
		field: EvidenceField,
		limit: number,
		reason: string,
	): ResolvedCheck => {
		const check = checks[checkName];
		const pct = percentField(field);
		if (check) {
			const evidence = checkEvidence(check) ?? field;
			return {
				key,
				label,
				status: check.status === "pass" ? "ok" : check.status === "fail" ? "warn" : "unk",
				display: pct,
				reason: check.reason ?? reason,
				field: evidence,
			};
		}
		const value = numberOf(field.value);
		return {
			key,
			label,
			status: !knownField(field) || value === null ? "unk" : value < limit ? "ok" : "warn",
			display: pct,
			reason,
			field,
		};
	};

	const lp = lpText(report, metadata);
	const buyTax = prefer(metadata ? metricEvidence(metadata.safety.buy_tax_pct) : null, report.buy_tax_pct);
	const sellTax = prefer(metadata ? metricEvidence(metadata.safety.sell_tax_pct) : null, report.sell_tax_pct);
	const taxCheck = checks.buy_sell_tax;
	const buy = taxOf(buyTax);
	const sell = taxOf(sellTax);
	const taxDisplay = buy !== null && sell !== null ? `${buy} / ${sell}` : null;
	const taxStatus: CheckStatus = taxCheck
		? taxCheck.status === "pass"
			? "ok"
			: taxCheck.status === "fail"
				? "bad"
				: "unk"
		: taxDisplay === null
			? "unk"
			: Number(buy?.replace("%", "")) <= 5 && Number(sell?.replace("%", "")) <= 5
				? "ok"
				: "bad";

	const feed = (
		key: string,
		label: string,
		field: EvidenceField,
		reason: string,
	): ResolvedCheck => ({
		key,
		label,
		status: knownField(field) ? "ok" : "unk",
		display: percentField(field),
		reason,
		field,
	});

	return [
		authority("mint", "Mint revoked", "mint_revoked", report.mint_authority),
		authority("freeze", "Freeze revoked", "freeze_revoked", report.freeze_authority),
		{
			key: "lp",
			label: "LP burned or locked",
			status: lp.status,
			display: lp.text,
			reason: "No single pool to lock",
			field: lp.field,
		},
		percentCheck(
			"top10",
			"Top 10 under 30%",
			"top_10_under_30",
			prefer(metadata ? metricEvidence(metadata.holders.top_10_pct) : null, report.top10_holder_share_pct),
			30,
			"Not counted",
		),
		percentCheck(
			"dev",
			"Dev under 5%",
			"dev_under_5",
			prefer(metadata ? metricEvidence(metadata.holders.dev_holdings_pct) : null, report.dev_holding_pct),
			5,
			"No dev wallet",
		),
		{
			key: "tax",
			label: "Taxes buy / sell",
			status: taxStatus,
			display: taxDisplay,
			reason: "Not simulated",
			field: knownField(buyTax) ? buyTax : sellTax,
		},
		feed("bundlers", "Bundlers", report.bundlers_pct, "No bundler feed for this pair"),
		feed("snipers", "Snipers", report.snipers_pct, "No sniper feed for this pair"),
		feed("insiders", "Insiders", report.insiders_pct, "No insider feed for this pair"),
	];
}

function Chip({
	label,
	value,
	field,
	unknownTitle,
}: {
	label: string;
	value: string | null;
	field: EvidenceField;
	unknownTitle?: string;
}) {
	return (
		<span
			className="fchip"
			data-testid="safety-chip"
			data-chip={label}
			title={
				value === null
					? (unknownTitle ?? sourceTitle(field.source, field.observed_at))
					: sourceTitle(field.source, field.observed_at)
			}
		>
			{label}
			{value === null ? (
				<b className="unk" title={unknownTitle}>
					—
				</b>
			) : (
				<b>{value}</b>
			)}
			<span
				className="muted"
				style={{ font: "400 10px/1 var(--font)", marginLeft: 4 }}
			>
				{value === null && !field.source && !field.observed_at
					? "Not indexed"
					: sourceShort(field.source, field.observed_at)}
			</span>
		</span>
	);
}

/** The board's Safety strip card (f40): one chip per headline fact, source and age on each. */
export function SafetyStrip({
	report,
	metadata,
}: {
	report: TokenSafetyReport;
	metadata: TokenMetadata | null;
}) {
	const checks = resolvedChecks(report, metadata);
	const byKey = new Map(checks.map((check) => [check.key, check]));
	const socials = [report.socials.twitter, report.socials.telegram, report.socials.website];
	const knownSocials = socials.filter(knownField).length;
	const socialField = socials.find((field) => field.source || field.observed_at) ?? socials[0];
	const chipValue = (key: string): string | null => {
		const check = byKey.get(key);
		return check ? check.display : null;
	};
	const chipField = (key: string): EvidenceField => {
		const check = byKey.get(key);
		return (
			check?.field ?? {
				value: null,
				known: false,
				status: "unknown",
				source: null,
				observed_at: null,
				age_seconds: null,
			}
		);
	};
	const mint = authorityOf(report.mint_authority);
	const freeze = authorityOf(report.freeze_authority);
	return (
		<div
			className="card mb-12"
			style={{ padding: "14px 16px", display: "grid", gap: 12 }}
			data-testid="token-safety-strip"
		>
			<div style={{ display: "flex", alignItems: "center", gap: 10 }}>
				<b style={{ font: "600 14px/1 var(--font)" }}>Safety strip</b>
				<span className="muted" style={{ font: "400 12px/1 var(--font)" }}>
					Each value carries its source and age; unknown is shown, never zero.
				</span>
			</div>
			<div className="fchips">
				<Chip
					label="Mint"
					value={mint === "unknown" ? null : mint === "revoked" ? "Revoked" : "Present"}
					field={chipField("mint")}
					unknownTitle="No authority read"
				/>
				<Chip
					label="Freeze"
					value={freeze === "unknown" ? null : freeze === "revoked" ? "Revoked" : "Present"}
					field={chipField("freeze")}
					unknownTitle="No authority read"
				/>
				<Chip
					label="LP"
					value={(() => {
						const display = chipValue("lp");
						return display === null ? null : display.replace(/^LP burned/, "Burned");
					})()}
					field={chipField("lp")}
					unknownTitle="No single pool to lock"
				/>
				<Chip
					label="Tax"
					value={chipValue("tax")}
					field={chipField("tax")}
					unknownTitle="Not simulated"
				/>
				<Chip label="Top 10" value={chipValue("top10")} field={chipField("top10")} unknownTitle="Not counted" />
				<Chip label="Dev" value={chipValue("dev")} field={chipField("dev")} unknownTitle="No dev wallet" />
				<Chip
					label="Bundlers"
					value={chipValue("bundlers")}
					field={chipField("bundlers")}
					unknownTitle="No bundler feed for this pair"
				/>
				<Chip
					label="Snipers"
					value={chipValue("snipers")}
					field={chipField("snipers")}
					unknownTitle="No sniper feed for this pair"
				/>
				<Chip
					label="Insiders"
					value={chipValue("insiders")}
					field={chipField("insiders")}
					unknownTitle="No insider feed for this pair"
				/>
				<Chip
					label="Socials"
					value={knownSocials > 0 ? String(knownSocials) : null}
					field={socialField}
					unknownTitle="Not indexed by the current source"
				/>
			</div>
		</div>
	);
}

/** The board's Safety card (f40): the nine checks, counted without promoting an unknown. */
export function SafetyPanel({
	report,
	metadata,
}: {
	report: TokenSafetyReport;
	metadata: TokenMetadata | null;
}) {
	const checks = resolvedChecks(report, metadata);
	const passed = checks.filter((check) => check.status === "ok").length;
	const unknown = checks.filter((check) => check.status === "unk").length;
	const tone =
		unknown > 0 ? "amber" : passed === checks.length ? "green" : passed * 2 >= checks.length ? "amber" : "red";
	const firstKnown = checks.find((check) => check.field.source || check.field.observed_at);
	return (
		<div className="card flush-card" data-testid="token-safety-card">
			<div className="card-hd">
				<h3>Safety</h3>
				<span className="end">
					<span
						className={`badge ${tone}`}
						title={
							firstKnown
								? sourceTitle(firstKnown.field.source, firstKnown.field.observed_at)
								: "Source unknown"
						}
					>
						{unknown > 0 ? `${passed} of ${checks.length} · ${unknown} unknown` : `${passed} of ${checks.length}`}
					</span>
				</span>
			</div>
			<div className="checks">
				{checks.map((check) => (
					<div className="ck" key={check.key} data-check={check.key} data-status={check.status}>
						<span className={check.status}>
							<Icon
								name={
									check.status === "ok"
										? "checkmark"
										: check.status === "bad"
											? "close"
											: check.status === "warn"
												? "alert-circle"
												: "information-circle"
								}
								size={16}
							/>
						</span>
						<span>{check.label}</span>
						{check.display === null ? (
							<b>
								<span className="unk" title={check.reason}>
									—
								</span>
							</b>
						) : (
							<b title={sourceTitle(check.field.source, check.field.observed_at)}>
								{check.display}
							</b>
						)}
					</div>
				))}
			</div>
		</div>
	);
}

function KvRow({
	label,
	value,
	field,
	reason,
	sub,
}: {
	label: string;
	value: string | null;
	field?: EvidenceField;
	reason: string;
	sub?: string | null;
}) {
	return (
		<div className="kv" data-testid="informatics-row" data-field={label}>
			<span className="label">{label}</span>
			{value === null ? (
				<span className="v">
					<span className="unk" title={reason} style={{ color: "var(--text-3)" }}>
						—
					</span>
				</span>
			) : (
				<span
					className="v mono"
					title={field ? sourceTitle(field.source, field.observed_at) : reason}
				>
					{value}
					{sub ? <span className="sub"> {sub}</span> : null}
				</span>
			)}
		</div>
	);
}

function countOf(field: EvidenceField): number | null {
	if (!knownField(field)) return null;
	const parsed = numberOf(field.value);
	return parsed === null ? null : parsed;
}

function grouped(value: number | null): string | null {
	return value === null ? null : value.toLocaleString("en-US");
}

/** The board's Informatics card (f40): market, activity, holders and pair age from the metadata read. */
export function InformaticsPanel({
	report,
	metadata,
	metadataReason = null,
}: {
	report: TokenSafetyReport;
	metadata: TokenMetadata | null;
	metadataReason?: string | null;
}) {
	const holdersField = prefer(
		metadata ? metricEvidence(metadata.holders.count) : null,
		report.holder_count,
	);
	const trendField = prefer(
		metadata ? metricEvidence(metadata.holders.change_h1_pct) : null,
		report.holder_trend,
	);
	const ageField = prefer(
		metadata ? metricEvidence(metadata.pair_age_seconds) : null,
		report.token_age_seconds,
	);
	const window24 = metadata?.windows["24h"];
	const buyVolume = window24 ? metricEvidence(window24.buy_volume_usd) : null;
	const sellVolume = window24 ? metricEvidence(window24.sell_volume_usd) : null;
	const volume24 =
		buyVolume && sellVolume && knownField(buyVolume) && knownField(sellVolume)
			? formatUsdCompact(
					String(
						Number(buyVolume.value ?? 0) + Number(sellVolume.value ?? 0),
					),
				)
			: null;
	const buys = window24 ? countOf(metricEvidence(window24.buys)) : null;
	const sells = window24 ? countOf(metricEvidence(window24.sells)) : null;
	const txns = buys !== null && sells !== null ? grouped(buys + sells) : null;
	const buySell =
		buys !== null && sells !== null ? `${grouped(buys)} / ${grouped(sells)}` : null;
	const holdersCount = countOf(holdersField);
	const trend = numberOf(trendField.value);
	const trendSub =
		knownField(trendField) && trend !== null
			? `${trend >= 0 ? "+" : "−"}${Number(Math.abs(trend).toFixed(1))}% 1h`
			: null;
	const socialTags: Array<[string, EvidenceField]> = [
		["X", report.socials.twitter],
		["Telegram", report.socials.telegram],
		["Website", report.socials.website],
	];
	const knownSocials = socialTags.filter(([, field]) => knownField(field));
	const marketCap = metadata ? metricEvidence(metadata.market.market_cap_usd) : null;
	const fdv = metadata ? metricEvidence(metadata.market.fdv_usd) : null;
	const liquidity = metadata ? metricEvidence(metadata.market.liquidity_usd) : null;
	const usdOf = (field: EvidenceField | null): string | null =>
		field && knownField(field) ? formatUsdCompact(field.value) : null;
	const badgeField = marketCap && knownField(marketCap) ? marketCap : holdersField;
	return (
		<div className="card" data-testid="token-informatics-card">
			<div className="card-hd">
				<h3>Informatics</h3>
				<span className="end">
					<span
						className="badge"
						title={sourceTitle(badgeField.source, badgeField.observed_at)}
					>
						{sourceShort(badgeField.source, badgeField.observed_at)}
					</span>
				</span>
			</div>
			<div className="kvgrid" style={{ padding: 0 }}>
				<KvRow
					label="Market cap"
					value={usdOf(marketCap)}
					field={marketCap ?? undefined}
					reason="No market cap reported"
				/>
				<KvRow label="FDV" value={usdOf(fdv)} field={fdv ?? undefined} reason="No max supply reported" />
				<KvRow
					label="Liquidity"
					value={usdOf(liquidity)}
					field={liquidity ?? undefined}
					reason="No pool liquidity reported"
				/>
				<KvRow
					label="Volume 24h"
					value={volume24}
					field={buyVolume ?? undefined}
					reason="No 24h window reported"
				/>
				<KvRow label="Txns 24h" value={txns} field={window24 ? metricEvidence(window24.buys) : undefined} reason="No 24h window reported" />
				<KvRow
					label="Buys / sells"
					value={buySell}
					field={window24 ? metricEvidence(window24.buys) : undefined}
					reason="No 24h window reported"
				/>
				<KvRow
					label="Holders"
					value={
						holdersCount === null
							? null
							: formatAmountCompact(String(holdersCount))
					}
					field={holdersField}
					reason="Holders are not indexed for this token"
					sub={trendSub}
				/>
				<KvRow
					label="Pair age"
					value={ageOf(ageField)}
					field={ageField}
					reason="The pair's birth is not known"
				/>
				<div className="kv" data-testid="informatics-row" data-field="Socials">
					<span className="label">Socials</span>
					{knownSocials.length > 0 ? (
						<span className="tags">
							{knownSocials.map(([name]) => (
								<span className="tag" key={name}>
									{name}
								</span>
							))}
						</span>
					) : (
						<span className="v">
							<span className="unk" title="Not indexed by the current source" style={{ color: "var(--text-3)" }}>
								—
							</span>
						</span>
					)}
				</div>
			</div>
			{metadataReason ? (
				<p className="small muted" style={{ margin: 0 }}>
					The metadata read failed with <span className="mono">{metadataReason}</span>;
					holders and pair age fall back to the token report where it answered.
				</p>
			) : null}
		</div>
	);
}
