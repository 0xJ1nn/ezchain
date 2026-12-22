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

/**
 * One column of the markets table, defined by the application over its own
 * row context: the label and cell markup stay with the data, while the table
 * shell, sort buttons and scroll region are the shared component's.
 */
export interface MarketColumn<R> {
	key: string;
	label: string;
	hideSm?: boolean;
	numeric?: boolean;
	cell: (row: R) => ReactNode;
	/** A numeric value the row can be sorted on; null sorts last. */
	sortValue?: (row: R) => number | null;
}

export interface MarketTableSort {
	key: string;
	direction: "asc" | "desc";
}

/**
 * The dense markets table shell.
 *
 * Rows arrive already sorted and filtered by the application; this component
 * owns the starred-only note, the optional toolbar, the sticky headers with
 * their sort buttons, and the focusable scroll region. Stars, token marks and
 * row actions arrive as slots so a surface with no watchlist or account read
 * keeps exactly the shape it pins. An unknown cell value is the caller's em
 * dash with its reason, never a zero invented here.
 */
export function MarketTable<R>({
	rows,
	rowKey,
	hrefFor,
	columns,
	caption = "Markets",
	ariaLabel = "Markets table",
	tokenHeader = "Token",
	starred,
	watchlistHref,
	showAllHref,
	toolbar,
	linkComponent = Anchor,
	starFor,
	tokenMarkFor,
	sort,
	onSort,
	renderActions,
}: {
	rows: readonly R[];
	rowKey: (row: R) => string;
	hrefFor: (row: R) => string;
	columns: readonly MarketColumn<R>[];
	caption?: string;
	ariaLabel?: string;
	tokenHeader?: string;
	/** The starred-only note's counts; `missingNames` is the joined label list. */
	starred?: { entries: number; visible: number; missing: number; missingNames: string };
	watchlistHref?: string;
	showAllHref?: string;
	toolbar?: ReactNode;
	linkComponent?: LinkRenderer;
	starFor?: (row: R) => ReactNode;
	tokenMarkFor?: (row: R) => ReactNode;
	sort?: MarketTableSort;
	onSort?: (key: string) => void;
	renderActions?: (row: R) => ReactNode;
}) {
	const Link = linkComponent;

	return (
		<>
			{starred && (
				<div className={styles.starredNote} data-testid="starred-only-summary">
					<Badge tone="ghost">STARRED ONLY</Badge>
					<span className={`small ${styles.noteText}`}>
						{starred.entries === 0
							? "No tokens are starred yet. Use the star on a token or position page to add one."
							: starred.visible > 0
								? `Showing ${starred.visible} starred row${starred.visible === 1 ? "" : "s"} on this server page.`
								: "No starred markets on this server page."}
						{starred.missing > 0 && (
							<>
								{" "}
								{starred.missing} starred token{starred.missing === 1 ? "" : "s"} not on this
								page: {starred.missingNames}.{" "}
								{watchlistHref && (
									<Link href={watchlistHref} aria-label="Open watchlist">
										Open watchlist →
									</Link>
								)}
							</>
						)}{" "}
						The footer counts describe the server result; the star narrows this page in your
						browser.
					</span>
					{showAllHref && (
						<Link className={`small ${styles.showAll}`} href={showAllHref}>
							Show all markets
						</Link>
					)}
				</div>
			)}

			{toolbar}

			{rows.length > 0 && (
				<div className="table-wrap" tabIndex={0} role="region" aria-label={ariaLabel}>
					<table className={`table ${styles.sticky}`}>
						<caption className="sr-only">{caption}</caption>
						<thead>
							<tr>
								<th scope="col">{tokenHeader}</th>
								{columns.map((column) => (
									<th
										key={column.key}
										scope="col"
										data-key={column.key}
										className={[column.numeric ? "num" : "", column.hideSm ? "col-hide-sm" : ""]
											.filter(Boolean)
											.join(" ")}
									>
										{onSort && column.sortValue ? (
											<button
												type="button"
												className={styles.sortButton}
												aria-label={`Sort by ${column.label}`}
												aria-pressed={sort?.key === column.key}
												onClick={() => onSort(column.key)}
											>
												{column.label}
												{sort?.key === column.key ? (
													<span aria-hidden="true">{sort?.direction === "asc" ? "▲" : "▼"}</span>
												) : null}
											</button>
										) : (
											column.label
										)}
									</th>
								))}
								{renderActions ? <th scope="col">Actions</th> : null}
							</tr>
						</thead>
						<tbody>
							{rows.map((row) => (
								<tr key={rowKey(row)}>
									<td>
										<div className={styles.identity}>
											{starFor?.(row)}
											<Link className="row" href={hrefFor(row)}>
												{tokenMarkFor?.(row)}
											</Link>
										</div>
									</td>
									{columns.map((column) => (
										<td
											key={column.key}
											data-key={column.key}
											className={[column.numeric ? "num" : "", column.hideSm ? "col-hide-sm" : ""]
												.filter(Boolean)
												.join(" ")}
										>
											{column.cell(row)}
										</td>
									))}
									{renderActions ? <td>{renderActions(row)}</td> : null}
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
	spark?: readonly number[];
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
	sparkFor,
	moreHref,
	moreLabel = "Markets",
	emptyNote = "No market rows reported.",
}: {
	rows: MoverView[];
	linkComponent?: LinkRenderer;
	tokenMarkFor?: (row: MoverView) => ReactNode;
	/** Draws the card's line when the caller loads the series after the page. */
	sparkFor?: (row: MoverView) => ReactNode;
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
								{sparkFor ? sparkFor(row) : <MoverSpark values={row.spark ?? []} />}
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
