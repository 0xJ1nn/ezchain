// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ReactNode } from "react";

/**
 * The signature position tile, presentational only. Every number and label is
 * supplied by the server read model through the caller; this component never
 * computes PnL, exposure or a ladder and never calls an API.
 */
export interface TileView {
	id: string;
	symbol: string;
	name: string;
	sub: string;
	tone: "win" | "loss" | "flat" | "error";
	pnlPct: string;
	pnlUsd: string;
	pnlSol?: string;
	pnlTone: "ok" | "err" | "muted";
	price: string;
	priceTone?: "muted";
	mark: string;
	markTone: "live" | "stale" | "dead";
	markToneClass?: "err";
	tags: { label: string; tone?: string }[];
	chart: {
		ariaLabel: string;
		gridY: number[];
		levels: { y: number; label: string; className: string; labelClass?: string }[];
		points: string;
		dot: { x: number; y: number };
		peak?: { x: number; y: number; label: string };
		axis: { x: number; y: number; text: string }[];
		foot: { x: number; y: number; text: string }[];
	};
	market: { k: string; v: string; src: string; vTone?: string; srcTone?: string }[];
	money: { k: string; v: string; tone?: string }[];
	ladder:
		| { kind: "steps"; state: string; stateTone: string; bag: string; next: string; steps: { label: string; state: string }[] }
		| { kind: "note"; state: string; stateTone: string; note: string; lastExecutable: string };
	prov: { label: string; tone?: string; className?: string }[];
	budget: { kind: "bar"; width: string; cap: string } | { kind: "text"; cap: string };
	actions: { label: string; className: string; disabled?: boolean; ariaLabel?: string }[];
	note: string;
}

function Badge({ children, tone }: { children: ReactNode; tone?: string }) {
	return <span className={`badge${tone && tone !== "default" ? ` ${tone}` : ""}`}>{children}</span>;
}

function LiveDot({ tone }: { tone?: string }) {
	return <span className={`dot-live${tone && tone !== "live" ? ` ${tone}` : ""}`} />;
}

function Chart({ chart }: { chart: TileView["chart"] }) {
	return (
		<div className="chart">
			<svg viewBox="0 0 616 112" role="img">
				<title>{chart.ariaLabel}</title>
				{chart.gridY.map((y) => (
					<line className="gridline" x1="0" y1={y} x2="560" y2={y} key={y} />
				))}
				<line className="axis" x1="560" y1="0" x2="560" y2="112" />
				{chart.axis.map((axis) => (
					<text className="axis-text" x={axis.x} y={axis.y} key={axis.text}>
						{axis.text}
					</text>
				))}
				{chart.levels.map((level) => (
					<g key={level.label}>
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
				{chart.foot.map((foot) => (
					<text className="axis-text" x={foot.x} y={foot.y} key={foot.text}>
						{foot.text}
					</text>
				))}
			</svg>
		</div>
	);
}

export function PositionTile({ view }: { view: TileView }) {
	return (
		<article className={`tile ${view.tone}`} id={view.id}>
			<div className="tile-head">
				<div className="tile-id">
					<div className="token" title={view.name}>{view.symbol}</div>
					<div>
						<div className="tile-name"><span>{view.name}</span></div>
						<div className="tile-sub">{view.sub}</div>
					</div>
				</div>
				<div className="tile-pnl">
					<div className={`pct ${view.pnlTone}`}>{view.pnlPct}</div>
					<div className="usd">
						{view.pnlUsd}
						{view.pnlSol && <> · <span className={view.pnlTone}>{view.pnlSol}</span></>}
					</div>
				</div>
			</div>
			<div className="tile-price">
				<span className={`px${view.priceTone === "muted" ? " mut" : ""}`}>{view.price}</span>
				<span className={`small muted${view.markToneClass ? ` ${view.markToneClass}` : ""}`}>
					<LiveDot tone={view.markTone} />
					{view.mark}
				</span>
				<span className="tile-tags">
					{view.tags.map((tag) => <Badge tone={tag.tone} key={tag.label}>{tag.label}</Badge>)}
				</span>
			</div>
			<div className="tile-chart">
				<div className="chart-scroll"><Chart chart={view.chart} /></div>
			</div>
			<div className="tile-market" role="group" aria-label="Market data">
				{view.market.map((cell) => (
					<div className="mcell" key={cell.k}>
						<div className="k">{cell.k}</div>
						<div className={`v${cell.vTone ? ` ${cell.vTone}` : ""}`}>{cell.v}</div>
						<div className="src">{cell.srcTone && <LiveDot tone={cell.srcTone} />}{cell.src}</div>
					</div>
				))}
			</div>
			<div className="tile-money">
				{view.money.map((cell) => (
					<div className="money-cell" key={cell.k}>
						<div className="k">{cell.k}</div>
						<div className={`v${cell.tone ? ` ${cell.tone}` : ""}`}>{cell.v}</div>
					</div>
				))}
			</div>
			<div className="tile-ladder">
				{((ladder) => ladder.kind === "steps" ? (
					<>
						<div className="ladder-top">
							<Badge tone={ladder.stateTone}>{ladder.state}</Badge>
							<span className="small muted">bag <span className="mono">{ladder.bag}</span> · next</span>
							<span className="tag" style={{ marginLeft: "auto" }}>{ladder.next}</span>
						</div>
						<div className="ladder">
							{ladder.steps.map((step, index) => (
								<div className="step" key={step.label}>
									<span className={`tick ${step.state}`} />
									<span className={`lbl${step.state === "on" ? " on" : ""}`}>{step.label}</span>
									{index < ladder.steps.length - 1 && <span className="bar" />}
								</div>
							))}
						</div>
					</>
				) : (
					<>
						<div className="ladder-top">
							<Badge tone="err">{ladder.state}</Badge>
							<span className="small muted">last executable value <span className="mono">{ladder.lastExecutable}</span></span>
						</div>
						<div className="note err mt-8"><strong>Sell is unavailable.</strong> {ladder.note}</div>
					</>
				))(view.ladder)}
			</div>
			<div className="tile-prov">
				{view.prov.map((item) =>
					item.label === "" ? null : item.className ? (
						<span className={item.className} key={item.label}>{item.label}</span>
					) : (
						<Badge tone={item.tone} key={item.label}>{item.label}</Badge>
					),
				)}
			</div>
			<div className="tile-actions">
				{view.budget.kind === "bar" ? (
					<div className="budget">
						<div className="bar"><div className="fill" style={{ width: view.budget.width }} /></div>
						<div className="cap">{view.budget.cap}</div>
					</div>
				) : (
					<div className="budget"><div className="cap">{view.budget.cap}</div></div>
				)}
				{view.actions.map((action) => (
					<button
						className={action.className}
						type="button"
						key={action.label}
						aria-disabled={action.disabled ? "true" : undefined}
						aria-label={action.ariaLabel}
						title={action.disabled ? "Execution is not wired in M1" : undefined}
					>
						{action.label}
					</button>
				))}
			</div>
			<div className="tile-note">{view.note}</div>
		</article>
	);
}
