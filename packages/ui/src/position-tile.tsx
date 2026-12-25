// SPDX-License-Identifier: AGPL-3.0-or-later
// The signature position tile, shared by every renderer.
//
// It renders one `PositionTileView` model and computes nothing: every string,
// tone and level comes from the server read model (or an authored fixture).
// An unknown value is the model's em dash, never a zero.

import type { CSSProperties, ReactNode } from "react";
import { Badge, LiveDot } from "./primitives";

export type TileTone = "win" | "loss" | "flat" | "error";

/** The eleven states the wireframe requires. Every one is a PositionTileView, not a variant shape. */
export const TILE_STATES = [
	"entering",
	"pre-bank",
	"trail-armed",
	"banked",
	"riding",
	"laddered",
	"unsellable",
	"dust",
	"stale",
	"closed",
	"quarantined",
] as const;

export type TileState = (typeof TILE_STATES)[number];

export const TILE_STATE_LABELS: Record<TileState, string> = {
	entering: "Entering (intent, not fill)",
	"pre-bank": "Pre-bank",
	"trail-armed": "Trail armed",
	banked: "Banked",
	riding: "Riding",
	laddered: "Laddered",
	unsellable: "Unsellable · no sell route",
	dust: "Dust",
	stale: "Stale mark",
	closed: "Closed",
	quarantined: "Quarantined",
};

export interface TileMarketCell {
	k: string;
	v: string;
	/** Where the value came from. Rendered as the cell's title, not a line under it:
	 * the board's market cells carry no source line. */
	src: string;
	vTone?: "ok" | "err" | "muted";
	/** A second line under the value (the board's liquidity change). */
	sub?: string;
	subTone?: "ok" | "err" | "muted";
}

export interface TileMoneyCell {
	k: string;
	v: string;
	tone?: "ok" | "err";
}

export interface TileStep {
	label: string;
	state: "on" | "next" | "off";
}

export interface TileLevel {
	y: number;
	label: string;
	className: string;
	labelClass?: string;
}

export interface TileChart {
	ariaLabel: string;
	gridY: number[];
	levels: TileLevel[];
	points: string;
	dot: { x: number; y: number };
	peak?: { x: number; y: number; label: string };
	axis: { x: number; y: number; text: string }[];
	foot: { x: number; y: number; text: string }[];
}

export interface PositionTileView {
	/** Which wireframe state this fixture pins. Drives the gallery's coverage table. */
	tileState: TileState;
	id: string;
	symbol: string;
	name: string;
	sub: string;
	tone: TileTone;
	pnlPct: string;
	pnlUsd: string;
	pnlSol?: string;
	pnlTone: "ok" | "err" | "muted";
	price: string;
	priceTone?: "muted";
	/** The board tile's Entry cell: the entry price as the read model formatted it. */
	entryPrice?: string;
	/** The board tile's Held cell: how long the position has been held, or an em dash. */
	heldFor?: string;
	/** The board tile's exit chips (SL / TP / Trail), each present only when the
	 * server sent that protection. Absent or empty renders no chip. */
	exits?: { label: string; tone: "err" | "ok" | "warn" }[];
	/** The exit profile name, shown as the tag at the right of the exit row. */
	profile?: string;
	mark: string;
	markTone: "live" | "stale" | "dead";
	markToneClass?: "err";
	tags: { label: string; tone?: "default" | "ghost" | "info" | "ok" | "err" | "warn" }[];
	chart: TileChart;
	market: TileMarketCell[];
	money: TileMoneyCell[];
	ladder:
		| {
				kind: "steps";
				state: string;
				stateTone: "default" | "info" | "ok" | "err" | "warn";
				bag: string;
				next: string;
				steps: TileStep[];
		  }
		| {
				kind: "note";
				state: string;
				/** "err" is a blocked sell. "default" is a plan the server did not report. */
				stateTone: "err" | "default";
				note: string;
				lastExecutable: string;
		  };
	prov: { label: string; tone?: "default" | "ghost" | "info" | "ok" | "err" | "warn"; className?: string }[];
	budget:
		| { kind: "bar"; width: string; cap: string }
		| { kind: "text"; cap: string };
	actions: { label: string; className: string; disabled?: boolean; ariaLabel?: string }[];
	note: string;
}

function Chart({ chart }: { chart: TileChart }) {
	return (
		<div className="chart">
			<svg viewBox="0 0 616 112" role="img">
				<title>{chart.ariaLabel}</title>
				{chart.gridY.map((y) => (
					<line className="gridline" x1="0" y1={y} x2="560" y2={y} key={`g${y}`} />
				))}
				<line className="axis" x1="560" y1="0" x2="560" y2="112" />
				{chart.axis.map((a) => (
					<text className="axis-text" x={a.x} y={a.y} key={`a${a.text}`}>
						{a.text}
					</text>
				))}
				{chart.levels.map((level) => (
					<g key={`l${level.label}`}>
						<line className={level.className} x1="0" y1={level.y} x2="560" y2={level.y} />
						<text className={level.labelClass ?? "level-label"} x="4" y={level.y - 3}>
							{level.label}
						</text>
					</g>
				))}
				{chart.points && <polyline className="series" points={chart.points} />}
				<circle className="dot" cx={chart.dot.x} cy={chart.dot.y} r="2.5" />
				{chart.peak && (
					<>
						<circle className="peak" cx={chart.peak.x} cy={chart.peak.y} r="5" />
						<text className="num-label" x={chart.peak.x - 68} y={chart.peak.y - 4}>
							{chart.peak.label}
						</text>
					</>
				)}
				{chart.foot.map((f) => (
					<text className="axis-text" x={f.x} y={f.y} key={`f${f.text}`}>
						{f.text}
					</text>
				))}
			</svg>
		</div>
	);
}

export function PositionTile({
	position,
	coin,
	share,
}: {
	position: PositionTileView;
	/** The coin with its chain badge, supplied by the renderer that holds the marks. */
	coin?: ReactNode;
	/** A trailing action for the tile head, supplied by the renderer (the share button). */
	share?: ReactNode;
}) {
	const { ladder } = position;
	return (
		<article className={`tile ${position.tone}`} id={position.id}>
			<div className="tile-head">
				<div className="tile-id">
					{coin ?? (
						<div className="token" title={position.name}>
							{position.symbol}
						</div>
					)}
					<div>
						<div className="tile-name">
							<span>{position.name}</span>
						</div>
						<div className="tile-sub">{position.sub}</div>
					</div>
				</div>
				{share}
			</div>

			<div className="tile-pnl">
				<div className={`usd big ${position.pnlTone}`}>{position.pnlUsd}</div>
				<div className="sub2">
					<span className={`pct ${position.pnlTone}`}>{position.pnlPct}</span>
					{position.pnlSol && (
						<>
							{" · "}
							<span className={position.pnlTone}>{position.pnlSol}</span>
						</>
					)}
				</div>
			</div>

			<div
				className="tile-market"
				role="group"
				aria-label="Market data"
				style={{ "--k": position.market.length } as CSSProperties}
			>
				{position.market.map((cell) => (
					<div className="mcell" key={cell.k} title={cell.src}>
						<div className="k">{cell.k}</div>
						<div className={`v${cell.vTone ? ` ${cell.vTone}` : ""}`}>{cell.v}</div>
						{cell.sub && (
							<div className={`sub${cell.subTone ? ` ${cell.subTone}` : ""}`}>{cell.sub}</div>
						)}
					</div>
				))}
			</div>

			{(position.entryPrice !== undefined || position.heldFor !== undefined) && (
				<div className="tile-ee">
					<div className="mcell">
						<div className="k">Entry</div>
						<div className="v">{position.entryPrice ?? "—"}</div>
					</div>
					<div className="mcell">
						<div className="k">Mark</div>
						<div className={`v${position.priceTone === "muted" ? " muted" : ""}`}>
							{position.price}
						</div>
					</div>
					<div className="mcell">
						<div className="k">Held</div>
						<div className="v">{position.heldFor ?? "—"}</div>
					</div>
				</div>
			)}

			{(position.exits?.length || position.profile) && (
				<div className="tile-xb">
					{position.exits?.map((exit) => (
						<Badge tone={exit.tone} key={exit.label}>
							{exit.label}
						</Badge>
					))}
					{position.profile && (
						<span className="tag" style={{ marginLeft: "auto" }}>
							{position.profile}
						</span>
					)}
				</div>
			)}

			<div className="tile-price">
				<span className={`small muted${position.markToneClass ? ` ${position.markToneClass}` : ""}`}>
					<LiveDot tone={position.markTone} />
					{position.mark}
				</span>
				<span className="tile-tags">
					{position.tags.map((tag) => (
						<Badge tone={tag.tone} key={tag.label}>
							{tag.label}
						</Badge>
					))}
				</span>
			</div>

			<div className="tile-chart">
				<div
					className="chart-scroll"
					tabIndex={0}
					role="group"
					aria-label={`${position.symbol} price chart`}
				>
					<Chart chart={position.chart} />
				</div>
			</div>

			<div className="tile-money">
				{position.money.map((cell) => (
					<div className="money-cell" key={cell.k}>
						<div className="k">{cell.k}</div>
						<div className={`v${cell.tone ? ` ${cell.tone}` : ""}`}>{cell.v}</div>
					</div>
				))}
			</div>

			<div className="tile-ladder">
				{ladder.kind === "steps" ? (
					<>
						<div className="ladder-top">
							<Badge tone={ladder.stateTone}>{ladder.state}</Badge>
							<span className="small muted">
								bag <span className="mono">{ladder.bag}</span> · next{" "}
								<span className="mono">{ladder.next}</span>
							</span>
						</div>
						<div className="ladder">
							{ladder.steps.map((step, index) => (
								<div className="step" key={step.label}>
									<span className={`tick ${step.state}`} />
									<span className={`lbl${step.state === "on" ? " on" : ""}`}>
										{step.label}
									</span>
									{index < ladder.steps.length - 1 && <span className="bar" />}
								</div>
							))}
						</div>
					</>
				) : (
					<>
						<div className="ladder-top">
							<Badge tone={ladder.stateTone}>{ladder.state}</Badge>
							<span className="small muted">
								last executable value <span className="mono">{ladder.lastExecutable}</span>
							</span>
						</div>
						{ladder.stateTone === "err" ? (
							<div className="note err mt-8">
								<strong>Sell is unavailable.</strong> {ladder.note}
							</div>
						) : (
							<div className="note mt-8">{ladder.note}</div>
						)}
					</>
				)}
			</div>

			<div className="tile-prov">
				{position.prov.map((item) =>
					item.label === "" ? null : item.className ? (
						<span className={item.className} key={item.label}>
							{item.label}
						</span>
					) : (
						<Badge tone={item.tone} key={item.label}>
							{item.label}
						</Badge>
					),
				)}
			</div>

			<div className="tile-actions">
				{position.budget.kind === "bar" ? (
					<div className="budget">
						<div className="bar">
							<div className="fill" style={{ width: position.budget.width }} />
						</div>
						<div className="cap">{position.budget.cap}</div>
					</div>
				) : (
					<div className="budget">
						<div className="cap">{position.budget.cap}</div>
					</div>
				)}
				{position.actions.map((action) => (
					<button
						className={action.className}
						type="button"
						key={action.label}
						// Keep the action in the tab order so keyboard users can reach it and
						// hear why it cannot run. `disabled` would remove it from the tab order.
						aria-disabled={action.disabled ? "true" : undefined}
						aria-label={action.ariaLabel}
						title={action.disabled ? "Execution is not wired in M1" : undefined}
					>
						{action.label}
					</button>
				))}
			</div>
			<div className="tile-note">{position.note}</div>
		</article>
	);
}
