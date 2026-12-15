// SPDX-License-Identifier: AGPL-3.0-or-later
// The token page's safety strip and informatics tables, ported from the approved
// board's token frame (design/wireframe/07-token.html: the badge row, the Safety table
// and the Holders/Market facts panels). Every cell is one value with its source and age;
// a value the source did not answer is "unknown", never a zero.
import { Badge, Panel } from "@/components/ui";
import type {
	EvidenceField,
	MetadataMetric,
	Source,
	TokenMetadata,
	TokenSafetyReport,
} from "@/lib/api";
import { ageLabel, sourceLabel } from "@/lib/live-format";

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

function sourceAge(source: Source | null, observedAt: string | null): string {
	if (!source && !observedAt) return "no source reported";
	return `${sourceLabel(source?.name)} · ${ageLabel(observedAt)} old`;
}

function statusBadge(field: EvidenceField): "warn" | "ghost" {
	return field.known && field.status === "known" ? "ghost" : "warn";
}

function EvidenceValue({ field }: { field: EvidenceField }) {
	if (field.known && field.value !== null) {
		return <span className="mono small">{field.value}</span>;
	}
	return (
		<Badge
			tone="warn"
			title={
				field.status === "stale"
					? "The source's answer is older than the freshness budget, so it proves nothing now."
					: "The source did not answer this check. Unknown is not a pass."
			}
		>
			{field.status === "stale" ? "stale" : "unknown"}
		</Badge>
	);
}

function Provenance({ field }: { field: EvidenceField }) {
	return <span className="small muted">{sourceAge(field.source, field.observed_at)}</span>;
}

export interface EvidenceRow {
	label: string;
	field: EvidenceField;
	detail: string;
}

/** The board's Safety table: Check · Result · Detail · Source · age. */
export function EvidenceTable({ rows }: { rows: EvidenceRow[] }) {
	return (
		<div className="table-wrap">
			<table className="table compact">
				<thead>
					<tr>
						<th scope="col">Check</th>
						<th scope="col">Result</th>
						<th scope="col">Detail</th>
						<th scope="col">Source · age</th>
					</tr>
				</thead>
				<tbody>
					{rows.map((row) => (
						<tr key={row.label}>
							<td>{row.label}</td>
							<td>
								<EvidenceValue field={row.field} />
							</td>
							<td className="small muted">{row.detail}</td>
							<td>
								<Provenance field={row.field} />
							</td>
						</tr>
					))}
				</tbody>
			</table>
		</div>
	);
}

/** The board's badge row above the chart: one badge per headline check. */
export function SafetyStrip({
	report,
	status,
	reason,
	holders,
}: {
	report: TokenSafetyReport;
	status: string;
	reason: string;
	holders: EvidenceField;
}) {
	const items: Array<{ label: string; field: EvidenceField }> = [
		{ label: "mint", field: report.mint_authority },
		{ label: "freeze", field: report.freeze_authority },
		{ label: "top10", field: report.top10_holder_share_pct },
		{ label: "LP", field: report.lp_burned_or_locked },
		{ label: "buy tax", field: report.buy_tax_pct },
		{ label: "sell tax", field: report.sell_tax_pct },
		{ label: "holders", field: holders },
		{ label: "age", field: report.token_age_seconds },
	];
	const tone = status === "verified" ? "ok" : status === "flagged" ? "err" : "warn";
	return (
		<div className="row mb-12" data-testid="token-safety-strip">
			<Badge tone={tone} title={`Aggregate safety status from the API · ${reason}`}>
				safety {status}
			</Badge>
			{items.map((item) => (
				<Badge
					key={item.label}
					tone={statusBadge(item.field)}
					title={`${item.label}: ${sourceAge(item.field.source, item.field.observed_at)}`}
				>
					{item.label}{" "}
					{item.field.known && item.field.value !== null ? item.field.value : "unknown"}
				</Badge>
			))}
			<span className="spacer" style={{ flex: 1 }} />
			<span className="small muted">
				Unknown is not a pass. Every badge carries its source and age on hover.
			</span>
		</div>
	);
}

/** The board's Safety panel, fed by the token endpoint's #667 evidence. */
export function SafetyPanel({ report }: { report: TokenSafetyReport }) {
	const rows: EvidenceRow[] = [
		{ label: "Mint authority", field: report.mint_authority, detail: "0 means revoked" },
		{ label: "Freeze authority", field: report.freeze_authority, detail: "0 means revoked" },
		{
			label: "Top-10 concentration",
			field: report.top10_holder_share_pct,
			detail: "share of supply",
		},
		{ label: "LP custody", field: report.lp_burned_or_locked, detail: "burned or locked" },
		{ label: "Buy tax", field: report.buy_tax_pct, detail: "percent" },
		{ label: "Sell tax", field: report.sell_tax_pct, detail: "percent" },
	];
	return (
		<Panel
			title="Safety"
			sub="the token endpoint's safety evidence, source and age per row"
			action={<Badge tone="ghost">fail closed</Badge>}
			flush
			footer={
				<>
					Safety is evidence, not a guarantee. A pass still requires an executable
					sell quote at the intended size. A field the source did not answer is
					printed as unknown with the source that was asked.
				</>
			}
		>
			<EvidenceTable rows={rows} />
		</Panel>
	);
}

/** The informatics panel: holders, dev, bundlers, snipers, insiders, trend, age, socials. */
export function InformaticsPanel({
	report,
	metadata,
	metadataReason = null,
}: {
	report: TokenSafetyReport;
	metadata: TokenMetadata | null;
	metadataReason?: string | null;
}) {
	const holders = prefer(metadata ? metricEvidence(metadata.holders.count) : null, report.holder_count);
	const trend = prefer(metadata ? metricEvidence(metadata.holders.change_h1_pct) : null, report.holder_trend);
	const dev = prefer(metadata ? metricEvidence(metadata.holders.dev_holdings_pct) : null, report.dev_holding_pct);
	const age = prefer(metadata ? metricEvidence(metadata.pair_age_seconds) : null, report.token_age_seconds);
	const rows: EvidenceRow[] = [
		{ label: "Holders", field: holders, detail: "count" },
		{ label: "Holder trend", field: trend, detail: "change over 1h" },
		{ label: "Dev holding", field: dev, detail: "percent of supply" },
		{ label: "Dev sold", field: report.dev_sold, detail: "whether the dev sold" },
		{ label: "Bundlers", field: report.bundlers_pct, detail: "share bought in one bundle" },
		{ label: "Snipers", field: report.snipers_pct, detail: "share bought at launch" },
		{ label: "Insiders", field: report.insiders_pct, detail: "share held by insiders" },
		{ label: "Token age", field: age, detail: "from the first observed pair" },
		{ label: "Website", field: report.socials.website, detail: "link" },
		{ label: "X / Twitter", field: report.socials.twitter, detail: "link" },
		{ label: "Telegram", field: report.socials.telegram, detail: "link" },
	];
	return (
		<Panel
			title="Informatics"
			sub="one value per row · source and age from the read that answered it"
			action={<Badge tone="ghost">snapshot</Badge>}
			flush
			footer={
				<>
					Missing values are unknown, never a zero. Bundlers, snipers, insiders and
					socials have no source in this build yet, so they stay unknown rather than
					being guessed.
					{metadataReason ? (
						<>
							{" "}
							The metadata read failed with <span className="mono">{metadataReason}</span>;
							holders, dev holding and pair age stay unknown.
						</>
					) : null}
				</>
			}
		>
			<EvidenceTable rows={rows} />
		</Panel>
	);
}
