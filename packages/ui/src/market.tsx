// SPDX-License-Identifier: AGPL-3.0-or-later
// Shared market table, movers and sparklines.
//
// Every value arrives pre-formatted in a typed row view: the server read model
// owns the numbers, the application owns the formatting, and this package owns
// the markup. An unknown value is null and renders as an em dash with a reason,
// never as zero. Links are injected so the package stays free of a router.

import type { CSSProperties, ReactNode } from "react";
import { Badge } from "./primitives";
import styles from "./market-table.module.css";

/**
 * The markets 7d sparkline. The board draws a 96×28 polyline with a 1.5 px stroke in
 * `--green` when the week rose and `--red` when it fell (design/brand/kit.js ezSpark,
 * components.css `.tbl .spark`), with the text alternative a chart requires. It
 * renders supplied values only: no price, PnL or quote math happens here.
 */
export function MarketSpark({
	values,
	tone = "ok",
	label,
}: {
	values: number[];
	tone?: "ok" | "err";
	label: string;
}) {
	const width = 96;
	const height = 28;
	if (values.length < 2) {
		return (
			<span className="muted" role="img" aria-label={label}>
				—
			</span>
		);
	}

	const min = Math.min(...values);
	const max = Math.max(...values);
	const span = max - min || 1;
	const points = values
		.map((value, index) => {
			const x = (index / (values.length - 1)) * width;
			const y = height - ((value - min) / span) * (height - 2) - 1;
			return `${x},${y}`;
		})
		.join(" ");

	return (
		<span
			style={{
				display: "inline-block",
				color: tone === "err" ? "var(--red)" : "var(--green)",
			}}
		>
			<svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={label}>
				<polyline points={points} fill="none" stroke="currentColor" strokeWidth="1.5" />
			</svg>
		</span>
	);
}

/** The board's 80 × 28 movers sparkline, drawn over real values only. */
export function MoverSpark({ values }: { values: readonly number[] }) {
	if (values.length < 2) return null;
	const w = 80;
	const h = 28;
	const pad = 2;
	const min = Math.min(...values);
	const max = Math.max(...values);
	const span = max - min || 1;
	const d = values
		.map(
			(v, i) =>
				`${i ? "L" : "M"}${((i / (values.length - 1)) * w).toFixed(1)} ${(
					pad +
					(1 - (v - min) / span) * (h - pad * 2)
				).toFixed(1)}`,
		)
		.join("");
	const tone = (values[values.length - 1] as number) >= (values[0] as number) ? "var(--green)" : "var(--red)";
	return (
		<svg className="spark" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" aria-hidden="true">
			<path
				d={d}
				fill="none"
				stroke={tone}
				strokeWidth="1.5"
				strokeLinejoin="round"
				vectorEffect="non-scaling-stroke"
			/>
		</svg>
	);
}

/** An em dash that carries its reason. It is never a zero. */
export function Unknown({ why }: { why: string }) {
	return (
		<span className="unk" title={why}>
			—
		</span>
	);
}

/**
 * The board's delta: an 8×8 triangle, a signed value to two decimals, green for
 * a rise and red for a fall. Unknown is an em dash, never 0.00%.
 */
export function MarketDelta({
	value,
	pill = false,
	className,
}: {
	value: string | null;
	pill?: boolean;
	className?: string;
}) {
	const parsed = value === null || value.trim() === "" ? null : Number(value);
	const n = parsed !== null && Number.isFinite(parsed) ? parsed : null;
	if (n === null) {
		return (
			<span className={`delta flat${pill ? " pill" : ""}`} title="Not enough trades yet">
				—
			</span>
		);
	}
	const up = n >= 0;
	return (
		<span className={`delta ${up ? "up" : "down"}${pill ? " pill" : ""}${className ? ` ${className}` : ""}`}>
			<svg viewBox="0 0 8 8" width={pill ? 8 : undefined} height={pill ? 8 : undefined} aria-hidden="true">
				<path d={up ? "M4 1 7.5 6.5H.5Z" : "M4 7 .5 1.5h7Z"} fill="currentColor" />
			</svg>
			{up ? "+" : "−"}
			{Math.abs(n).toFixed(2)}%
		</span>
	);
}

/** One row of display values, already formatted by the application. */
export interface MarketRowView {
	key: string;
	href: string;
	chain: string;
	baseToken: string;
	symbol: string;
	name: string;
	chainLabel: string;
	chainInitial: string;
	price: string;
	change1h: string | null;
	change24h: string | null;
	volume: string;
	liquidity: string;
	sourceAge: string;
	pairAge: string;
	spark?: readonly number[];
	/** null when the account read did not return a verdict for this row. */
	held?: boolean | null;
}

export type LinkRenderer = (props: {
	href: string;
	className?: string;
	style?: CSSProperties;
	children: ReactNode;
	"aria-label"?: string;
}) => ReactNode;

const Anchor: LinkRenderer = ({ href, children, ...rest }) => (
	<a href={href} {...rest}>
		{children}
	</a>
);

function DefaultIdentity({ row }: { row: MarketRowView }) {
	return (
		<span>
			<span className="strong">{row.symbol}</span>
			<span className="sub" style={{ display: "block" }}>
				{row.name} · {row.chainLabel}
			</span>
		</span>
	);
}

/**
 * The dense markets table.
 *
 * Sticky headers and a focusable scroll region are part of the table itself;
 * stars, token marks and position verdicts arrive as slots so a surface with
 * no watchlist or account read keeps exactly the shape it pins.
 */
export function MarketTable({
	rows,
	starred,
	watchlistHref,
	showAllHref,
	showStar = false,
	showSpark = false,
	showPosition = false,
	linkComponent = Anchor,
	starFor,
	tokenMarkFor,
	ariaLabel = "Markets table",
	caption = "Markets",
}: {
	rows: MarketRowView[];
	starred?: { entries: number; visible: number; missing: string[] };
	watchlistHref?: string;
	showAllHref?: string;
	showStar?: boolean;
	showSpark?: boolean;
	showPosition?: boolean;
	linkComponent?: LinkRenderer;
	starFor?: (row: MarketRowView) => ReactNode;
	tokenMarkFor?: (row: MarketRowView) => ReactNode;
	ariaLabel?: string;
	caption?: string;
}) {
	const Link = linkComponent;
	const missingNames = starred?.missing.join(", ") ?? "";

	return (
		<>
			{starred && (
				<div className={styles.starredNote} data-testid="starred-only-summary">
					<Badge tone="ghost">STARRED ONLY</Badge>
					<span className={`small ${styles.noteText}`}>
						{starred.entries === 0
							? "No tokens are starred yet. Use the star at the start of a market row to add one."
							: starred.visible > 0
								? `Showing ${starred.visible} starred row${starred.visible === 1 ? "" : "s"} on this server page.`
								: "No starred markets on this server page."}
						{starred.missing.length > 0 && (
							<>
								{" "}
								{starred.missing.length} starred token{starred.missing.length === 1 ? "" : "s"} not on
								this page: {missingNames}.{" "}
								{watchlistHref && (
									<Link href={watchlistHref} aria-label="Open watchlist">
										Open watchlist →
									</Link>
								)}
							</>
						)}{" "}
						The footer counts describe the server result; the star narrows this page in your browser.
					</span>
					{showAllHref && (
						<Link className={`small ${styles.showAll}`} href={showAllHref}>
							Show all markets
						</Link>
					)}
				</div>
			)}

			{rows.length > 0 && (
				<div className="table-wrap" tabIndex={0} role="region" aria-label={ariaLabel}>
					<table className={`table ${styles.sticky}`}>
						<caption className="sr-only">{caption}</caption>
						<thead>
							<tr>
								<th scope="col">Token</th>
								<th scope="col" className="num">
									Price
								</th>
								<th scope="col" className="num col-hide-sm">
									1h
								</th>
								<th scope="col" className="num">
									24h
								</th>
								<th scope="col" className="num col-hide-sm">
									Vol 24h
								</th>
								<th scope="col" className="num">
									Liquidity
								</th>
								{showSpark && (
									<th scope="col" className="col-hide-sm">
										7d
									</th>
								)}
								<th scope="col">Source · age</th>
								<th scope="col" className="col-hide-sm">
									Pair age
								</th>
								{showPosition && <th scope="col">Position</th>}
								<th scope="col">Safety</th>
							</tr>
						</thead>
						<tbody>
							{rows.map((row) => (
								<tr key={row.key}>
									<td>
										<div className={styles.identity}>
											{showStar && starFor?.(row)}
											<Link className="row" href={row.href}>
												{tokenMarkFor ? tokenMarkFor(row) : <DefaultIdentity row={row} />}
											</Link>
										</div>
									</td>
									<td className="num mono">{row.price}</td>
									<td className="num col-hide-sm">
										<MarketDelta value={row.change1h} className={styles.change} />
									</td>
									<td className="num">
										<MarketDelta value={row.change24h} className={styles.change} />
									</td>
									<td className="num col-hide-sm">{row.volume}</td>
									<td className="num">{row.liquidity}</td>
									{showSpark && (
										<td className="col-hide-sm">
											<MarketSpark
												values={[...(row.spark ?? [])]}
												tone={
													(row.spark?.length ?? 0) > 1 &&
													(row.spark as readonly number[])[(row.spark as readonly number[]).length - 1] <
														(row.spark as readonly number[])[0]
														? "err"
														: "ok"
												}
												label={
													(row.spark?.length ?? 0) > 0
														? `${row.symbol} last 7 days`
														: `${row.symbol} last 7 days unavailable`
												}
											/>
										</td>
									)}
									<td>
										<span className="small muted">{row.sourceAge}</span>
									</td>
									<td className="small muted col-hide-sm">{row.pairAge}</td>
									{showPosition && (
										<td>
											{row.held === true ? (
												<Badge tone="ok" title="The paper account holds this token">
													open
												</Badge>
											) : (
												<span className="small muted">—</span>
											)}
										</td>
									)}
									<td>
										<Badge tone="warn" title="Safety checks are not implemented">
											unknown
										</Badge>
									</td>
								</tr>
							))}
						</tbody>
					</table>
				</div>
			)}
		</>
	);
}

/** One mover card of display values, already formatted by the application. */
export interface MoverView {
	key: string;
	href: string;
	symbol: string;
	name: string;
	chainLabel: string;
	chainInitial: string;
	change24h: string | null;
	price: string;
	spark: readonly number[];
	/** null when the server reported no pool liquidity; the reason is printed instead of a zero. */
	liquidity: string | null;
	liquidityReason?: string;
	bsr: string;
	volume: string;
}

/** The home Movers strip: four cards from the same typed display values. */
export function MarketMovers({
	rows,
	linkComponent = Anchor,
	tokenMarkFor,
	moreHref,
	moreLabel = "Markets",
	emptyNote = "No market rows reported.",
}: {
	rows: MoverView[];
	linkComponent?: LinkRenderer;
	tokenMarkFor?: (row: MoverView) => ReactNode;
	moreHref?: string;
	moreLabel?: string;
	emptyNote?: ReactNode;
}) {
	const Link = linkComponent;
	return (
		<section>
			<div className="sec-hd">
				<h3>Movers · 24h</h3>
				{moreHref && (
					<span className="end">
						<Link className="btn sm ghost" href={moreHref}>
							{moreLabel}
						</Link>
					</span>
				)}
			</div>
			{rows.length === 0 ? (
				<div className="note">{emptyNote}</div>
			) : (
				<div className="grid4">
					{rows.map((row) => (
						<Link
							className="mv"
							key={row.key}
							href={row.href}
							style={{ textDecoration: "none", color: "inherit" }}
						>
							<div className="hd">
								{tokenMarkFor?.(row)}
								<span>
									<b>{row.name}</b>
									<span className="where">
										{row.symbol} ·{" "}
										<span className="chain">
											<span className="sq">{row.chainInitial}</span>
											{row.chainLabel}
										</span>
									</span>
								</span>
								<MarketDelta value={row.change24h} pill />
							</div>
							<div className="ft">
								<span className="px">{row.price}</span>
								<MoverSpark values={row.spark} />
							</div>
							<div className="mm">
								<div className="mcell">
									Liquidity
									<b>
										{row.liquidity === null ? (
											<Unknown why={row.liquidityReason ?? "No pool liquidity reported"} />
										) : (
											<span className="chg" style={{ font: "500 12px/1 var(--mono)", color: "var(--text-1)" }}>
												{row.liquidity}
											</span>
										)}
									</b>
								</div>
								<div className="mcell">
									BSR
									<b>
										{row.bsr === "" ? (
											<Unknown why="Buy and sell counts are not reported for this market" />
										) : (
											row.bsr
										)}
									</b>
								</div>
								<div className="mcell">
									Vol 24h
									<b>{row.volume}</b>
								</div>
							</div>
						</Link>
					))}
				</div>
			)}
		</section>
	);
}
