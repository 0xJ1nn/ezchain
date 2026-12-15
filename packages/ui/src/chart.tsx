// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useId, useRef, useState, type PointerEvent as ReactPointerEvent, type KeyboardEvent as ReactKeyboardEvent } from "react";

// The Trade chart is drawn only from the closed bars the API returned. Price overlays
// (EMAs, the all-time high of the loaded series, buy and sell markers) are computed from
// those bars; exit lines are the caller's state. Nothing here invents a price or a fill.

/** One closed OHLCV bar as the server returned it. Strings stay strings. */
export interface ChartCandle {
	open_time: string;
	open: string;
	high: string;
	low: string;
	close: string;
	volume: string | null;
}

export type ChartType = "candles" | "line" | "area";
export type ExitLineKey = "stop" | "trail" | `tp-${number}`;

export interface ExitLineValues {
	stop: number | null;
	targets: (number | null)[];
	trail: number | null;
}

export interface TradeMarker {
	index: number;
	side: "buy" | "sell";
}

const W = 900;
const H = 440;
const LEFT = 8;
const RIGHT = 92;
const TOP = 14;

function dec(value: number): string {
	if (!Number.isFinite(value)) return "0";
	const text = value.toFixed(8).replace(/0+$/, "").replace(/\.$/, "");
	return text === "" || text === "-0" ? "0" : text;
}

function num(value: string): number | null {
	const parsed = Number(value);
	return Number.isFinite(parsed) ? parsed : null;
}

function ema(values: number[], period: number): number[] {
	if (values.length === 0) return [];
	const out: number[] = [];
	let previous = 0;
	for (let index = 0; index < values.length; index += 1) {
		if (index < period) {
			const prefix = values.slice(0, index + 1);
			previous = prefix.reduce((sum, value) => sum + value, 0) / prefix.length;
		} else {
			const factor = 2 / (period + 1);
			previous = values[index]! * factor + previous * (1 - factor);
		}
		out.push(previous);
	}
	return out;
}

function clock(iso: string): string {
	const date = new Date(iso);
	if (Number.isNaN(date.getTime())) return "";
	return `${String(date.getUTCHours()).padStart(2, "0")}:${String(date.getUTCMinutes()).padStart(2, "0")}`;
}

type Line = { key: ExitLineKey; label: string; price: number; css: string };

export function TradeChart({
	candles,
	symbol,
	timeframe,
	type,
	showEma20,
	showEma50,
	showVolume,
	showAth,
	entry,
	markers,
	lines,
	onLineChange,
	formatPrice,
}: {
	candles: ChartCandle[];
	/** Display-only price formatter. The chart never derives a price of its own. */
	formatPrice: (value: string) => string;
	symbol: string;
	timeframe: string;
	type: ChartType;
	showEma20: boolean;
	showEma50: boolean;
	showVolume: boolean;
	showAth: boolean;
	entry: number | null;
	markers: TradeMarker[];
	lines: ExitLineValues;
	/** Called when a line is dragged or moved with the keyboard. Omit for a read-only chart. */
	onLineChange?: (key: ExitLineKey, price: number) => void;
}) {
	const id = useId().replace(/[^a-zA-Z0-9]/g, "");
	const svgRef = useRef<SVGSVGElement | null>(null);
	const dragRef = useRef<ExitLineKey | null>(null);
	const [hover, setHover] = useState<number | null>(null);

	const rows = candles
		.map((candle) => ({
			key: candle.open_time,
			open: num(candle.open),
			high: num(candle.high),
			low: num(candle.low),
			close: num(candle.close),
			volume: candle.volume === null ? null : num(candle.volume),
			openTime: candle.open_time,
		}))
		.filter(
			(row): row is {
				key: string;
				open: number;
				high: number;
				low: number;
				close: number;
				volume: number | null;
				openTime: string;
			} =>
				row.open !== null &&
				row.high !== null &&
				row.low !== null &&
				row.close !== null,
		);
	if (rows.length === 0) return null;

	const priceBottom = showVolume ? 330 : 392;
	const volTop = 342;
	const volBottom = 404;
	const plotW = W - LEFT - RIGHT;

	const lineList: Line[] = [];
	if (lines.stop !== null) lineList.push({ key: "stop", label: "SL", price: lines.stop, css: "level-stop" });
	lines.targets.forEach((price, index) => {
		if (price !== null) lineList.push({ key: `tp-${index}`, label: `TP${index + 1}`, price, css: "level" });
	});
	if (lines.trail !== null) lineList.push({ key: "trail", label: "TRAIL", price: lines.trail, css: "level-trail" });

	const closes = rows.map((row) => row.close);
	const ema20 = ema(closes, 20);
	const ema50 = ema(closes, 50);
	const ath = Math.max(...rows.map((row) => row.high));
	const maxVolume = rows.reduce((max, row) => Math.max(max, row.volume ?? 0), 0);

	let low = Math.min(...rows.map((row) => row.low));
	let high = Math.max(...rows.map((row) => row.high));
	for (const value of [entry, ath, ...lineList.map((line) => line.price)]) {
		if (value !== null) {
			low = Math.min(low, value);
			high = Math.max(high, value);
		}
	}
	if (showEma20) {
		low = Math.min(low, ...ema20);
		high = Math.max(high, ...ema20);
	}
	if (showEma50) {
		low = Math.min(low, ...ema50);
		high = Math.max(high, ...ema50);
	}
	const pad = (high - low || Math.abs(high) * 0.001 || 1) * 0.06;
	low -= pad;
	high += pad;
	const span = high - low;

	const step = plotW / rows.length;
	const center = (index: number) => LEFT + index * step + step / 2;
	const y = (price: number) => TOP + ((high - price) / span) * (priceBottom - TOP);
	const priceAt = (py: number) => high - ((py - TOP) / (priceBottom - TOP)) * span;
	const path = (values: number[]) =>
		values.map((value, index) => `${index ? "L" : "M"}${center(index).toFixed(1)} ${y(value).toFixed(1)}`).join(" ");
	const bodyWidth = Math.max(1, step * 0.6);

	const readoutIndex = hover ?? rows.length - 1;
	const readout = rows[readoutIndex]!;
	const lastClose = rows[rows.length - 1]!.close;
	const lastUp = rows.length < 2 || lastClose >= rows[rows.length - 2]!.close;
	// Up to six evenly spaced time labels, first and last included (the board's time axis).
	const timeIndexes: number[] = [];
	for (let i = 0; i < 6; i += 1) {
		const index = Math.round(((rows.length - 1) * i) / 5);
		if (!timeIndexes.includes(index)) timeIndexes.push(index);
	}
	// Level pills never overlap: stacked 24px apart from the topmost line down,
	// while the lines themselves stay exact (the board's pill rule).
	const pillKind = (key: ExitLineKey | "entry") =>
		key === "entry" ? "entry" : key === "stop" ? "sl" : key === "trail" ? "trail" : "tp";
	const pillItems = [
		...lineList.map((line) => ({ key: line.key as ExitLineKey | "entry", label: line.label, price: line.price })),
		...(entry !== null ? [{ key: "entry" as ExitLineKey | "entry", label: "Entry", price: entry }] : []),
	];
	const pillY = new Map<string, number>();
	{
		let previous: number | null = null;
		for (const item of [...pillItems].sort((a, b) => y(a.price) - y(b.price))) {
			const at: number = previous === null ? y(item.price) : Math.max(y(item.price), previous + 24);
			pillY.set(item.key, at);
			previous = at;
		}
	}
	const pillWidth = (text: string) => text.length * 6.3 + 20;

	function toSvgY(clientY: number): number {
		const rect = svgRef.current?.getBoundingClientRect();
		if (!rect || rect.height === 0) return TOP;
		return ((clientY - rect.top) / rect.height) * H;
	}

	function moveLine(key: ExitLineKey, clientY: number) {
		const next = priceAt(toSvgY(clientY));
		if (Number.isFinite(next)) onLineChange?.(key, Number(dec(next)));
	}

	function onLinePointerDown(event: ReactPointerEvent<SVGGElement>, key: ExitLineKey) {
		event.preventDefault();
		dragRef.current = key;
		event.currentTarget.setPointerCapture(event.pointerId);
		setHover(null);
	}

	function onLinePointerMove(event: ReactPointerEvent<SVGGElement>, key: ExitLineKey) {
		if (dragRef.current === key) moveLine(key, event.clientY);
	}

	function onLinePointerUp(event: ReactPointerEvent<SVGGElement>) {
		dragRef.current = null;
		if (event.currentTarget.hasPointerCapture(event.pointerId)) {
			event.currentTarget.releasePointerCapture(event.pointerId);
		}
	}

	function onLineKeyDown(event: ReactKeyboardEvent<SVGGElement>, key: ExitLineKey, price: number) {
		const stepPrice = span / 80;
		let next: number | null = null;
		if (event.key === "ArrowUp") next = price + stepPrice;
		if (event.key === "ArrowDown") next = price - stepPrice;
		if (next === null) return;
		event.preventDefault();
		onLineChange?.(key, Number(dec(next)));
	}

	return (
		<div className="chart trade-chart" data-testid="trade-chart-wrap">
			<div className="chart-legend" data-testid="chart-ohlc">
				<b>{symbol}</b>
				<span className="tf">{timeframe}</span>
				<span>
					O <i>{formatPrice(dec(readout.open))}</i>
				</span>
				<span>
					H <i>{formatPrice(dec(readout.high))}</i>
				</span>
				<span>
					L <i>{formatPrice(dec(readout.low))}</i>
				</span>
				<span>
					C <i>{formatPrice(dec(readout.close))}</i>
				</span>
				{showEma20 && (
					<span className="e1">
						<i className="sw" aria-hidden="true" />
						EMA 20 <i>{formatPrice(dec(ema20[readoutIndex]!))}</i>
					</span>
				)}
				{showEma50 && (
					<span className="e2">
						<i className="sw" aria-hidden="true" />
						EMA 50 <i>{formatPrice(dec(ema50[readoutIndex]!))}</i>
					</span>
				)}
				<span>{clock(readout.openTime)} UTC</span>
			</div>
			<svg
				ref={svgRef}
				viewBox={`0 0 ${W} ${H}`}
				role="img"
				aria-label={`Trade chart, ${symbol}, ${timeframe}`}
				data-testid="trade-chart"
			>
				<title id={`trade-title-${id}`}>{`Trade chart, ${symbol}, ${timeframe}`}</title>
				{[0, 1, 2, 3, 4, 5].map((i) => {
					const price = low + (span * (i + 0.5)) / 6;
					return (
						<g key={i} pointerEvents="none">
							<line className="gridline" x1={LEFT} y1={y(price)} x2={LEFT + plotW} y2={y(price)} />
							<text className="axis-text" x={LEFT + plotW + 6} y={y(price) + 3}>
								{formatPrice(dec(price))}
							</text>
						</g>
					);
				})}
				<g pointerEvents="none">
					{timeIndexes.map((index) => (
						<line
							key={`v${index}`}
							className="gridline"
							x1={center(index)}
							y1={TOP}
							x2={center(index)}
							y2={showVolume ? volBottom : priceBottom}
						/>
					))}
				</g>
				<g pointerEvents="none">
					<line className="axis" x1={LEFT + plotW} y1={TOP} x2={LEFT + plotW} y2={priceBottom} />
					{showVolume && (
						<line className="axis" x1={LEFT} y1={volBottom} x2={LEFT + plotW} y2={volBottom} />
					)}
				</g>

				{type === "candles" ? (
					<g pointerEvents="none">
						{rows.map((row, index) => {
							const cx = center(index);
							const up = row.close >= row.open;
							const top = y(Math.max(row.open, row.close));
							const bottom = y(Math.min(row.open, row.close));
							const volumeHeight =
								row.volume !== null && maxVolume > 0
									? Math.max(1, (row.volume / maxVolume) * (volBottom - volTop))
									: null;
							return (
								<g key={row.key}>
									<line
										className={up ? "candle-wick up" : "candle-wick down"}
										x1={cx}
										y1={y(row.high)}
										x2={cx}
										y2={y(row.low)}
									/>
									<rect
										className={up ? "candle-up" : "candle-down"}
										x={cx - bodyWidth / 2}
										y={top}
										width={bodyWidth}
										height={Math.max(1, bottom - top)}
									/>
									{showVolume && volumeHeight !== null && (
										<rect
											className={up ? "vol vol-up" : "vol vol-down"}
											x={cx - bodyWidth / 2}
											y={volBottom - volumeHeight}
											width={bodyWidth}
											height={volumeHeight}
										/>
									)}
								</g>
							);
						})}
					</g>
				) : (
					<g pointerEvents="none">
						{type === "area" && (
							<path
								data-testid="chart-area"
								className="area"
								d={`${path(closes)}L${center(rows.length - 1).toFixed(1)} ${priceBottom}L${center(0).toFixed(1)} ${priceBottom}Z`}
							/>
						)}
						<path
							data-testid="chart-line"
							className="series"
							d={path(closes)}
						/>
						{showVolume &&
							rows.map((row, index) => {
								if (row.volume === null || maxVolume <= 0) return null;
								const height = Math.max(1, (row.volume / maxVolume) * (volBottom - volTop));
								return (
									<rect
										key={row.key}
										className="vol vol-up"
										x={center(index) - bodyWidth / 2}
										y={volBottom - height}
										width={bodyWidth}
										height={height}
									/>
								);
							})}
					</g>
				)}

				<g pointerEvents="none">
					{showEma20 && <path data-testid="chart-ema20" className="ema-1" d={path(ema20)} />}
					{showEma50 && <path data-testid="chart-ema50" className="series-2 ema-2" d={path(ema50)} />}
					{showAth && (
						<g data-testid="chart-ath">
							<line className="level" x1={LEFT} y1={y(ath)} x2={LEFT + plotW} y2={y(ath)} />
							<text className="level-label" x={LEFT + 4} y={y(ath) - 5}>
								ATH {formatPrice(dec(ath))}
							</text>
						</g>
					)}
					{entry !== null && (
						<g className="ol entry">
							<line className="level-entry" x1={LEFT} y1={y(entry)} x2={LEFT + plotW} y2={y(entry)} />
							<g
								className="pill entry"
								transform={`translate(${LEFT + plotW - pillWidth(`Entry ${formatPrice(dec(entry))}`) - 8} ${(pillY.get("entry") ?? y(entry)) - 11})`}
							>
								<rect width={pillWidth(`Entry ${formatPrice(dec(entry))}`)} height={22} rx={6} />
								<text className="pill-text entry" x={10} y={15}>
									{`Entry ${formatPrice(dec(entry))}`}
								</text>
							</g>
						</g>
					)}
					<g className={`lastp ${lastUp ? "u" : "d"}`}>
						<line x1={LEFT} y1={y(lastClose)} x2={LEFT + plotW} y2={y(lastClose)} />
						<rect x={LEFT + plotW + 2} y={y(lastClose) - 10} width={RIGHT - 6} height={20} rx={5} />
						<text className={`lastp-text ${lastUp ? "u" : "d"}`} x={LEFT + plotW + 10} y={y(lastClose) + 4}>
							{formatPrice(dec(lastClose))}
						</text>
					</g>
				</g>

				<g pointerEvents="none">
					{markers.map((marker, index) => {
						const cx = center(marker.index);
						const cy = y(rows[marker.index]?.close ?? entry ?? low);
						const points =
							marker.side === "buy"
								? `${cx},${cy + 10} ${cx - 6},${cy + 20} ${cx + 6},${cy + 20}`
								: `${cx},${cy - 10} ${cx - 6},${cy - 20} ${cx + 6},${cy - 20}`;
						return (
							<polygon
								key={`${marker.side}-${index}`}
								data-testid={`chart-marker-${marker.side}`}
								className={marker.side === "buy" ? "candle-up" : "candle-down"}
								points={points}
							/>
						);
					})}
				</g>

				{/* The crosshair overlay sits below the exit lines so dragging still wins. */}
				<rect
					x={LEFT}
					y={TOP}
					width={plotW}
					height={priceBottom - TOP}
					fill="transparent"
					onPointerMove={(event) => {
						const rect = svgRef.current?.getBoundingClientRect();
						if (!rect) return;
						const svgX = ((event.clientX - rect.left) / rect.width) * W;
						const index = Math.max(0, Math.min(rows.length - 1, Math.floor((svgX - LEFT) / step)));
						setHover(index);
					}}
					onPointerLeave={() => setHover(null)}
				/>
				{hover !== null && (
					<g data-testid="chart-crosshair" pointerEvents="none">
						<line className="crosshair" x1={center(hover)} y1={TOP} x2={center(hover)} y2={priceBottom} />
						<text className="num-label" x={center(hover) + 4} y={priceBottom - 4}>
							{formatPrice(dec(rows[hover]!.close))}
						</text>
					</g>
				)}

				<g pointerEvents="none">
					{timeIndexes.map((index, position) => (
						<text
							key={`t${index}`}
							className="axis-text"
							x={center(index)}
							y={H - 8}
							textAnchor={position === 0 ? "start" : position === timeIndexes.length - 1 ? "end" : "middle"}
						>
							{clock(rows[index]!.openTime)}
						</text>
					))}
				</g>

				{lineList.map((line) => {
					const kind = pillKind(line.key);
					const text = `${line.label === "TRAIL" ? "Trail" : line.label} ${formatPrice(dec(line.price))}`;
					const tw = pillWidth(text);
					const pillTop = pillY.get(line.key) ?? y(line.price);
					return (
						<g
							key={line.key}
							className={`ol ${kind}`}
							role="slider"
							tabIndex={0}
							aria-label={`${line.label} price`}
							aria-valuemin={Number(dec(low))}
							aria-valuemax={Number(dec(high))}
							aria-valuenow={Number(dec(line.price))}
							aria-valuetext={formatPrice(dec(line.price))}
							data-testid={`exit-line-${line.key}`}
							onPointerDown={(event) => onLinePointerDown(event, line.key)}
							onPointerMove={(event) => onLinePointerMove(event, line.key)}
							onPointerUp={onLinePointerUp}
							onKeyDown={(event) => onLineKeyDown(event, line.key, line.price)}
							style={{ cursor: "ns-resize", outline: "none" }}
						>
							<line
								x1={LEFT}
								y1={y(line.price)}
								x2={LEFT + plotW}
								y2={y(line.price)}
								stroke="transparent"
								strokeWidth={14}
							/>
							<line className={line.css} x1={LEFT} y1={y(line.price)} x2={LEFT + plotW} y2={y(line.price)} />
							<g className="pill" transform={`translate(${LEFT + plotW - tw - 8} ${pillTop - 11})`}>
								<rect width={tw} height={22} rx={6} />
								<text className={`pill-text ${kind}`} x={10} y={15}>
									{text}
								</text>
							</g>
							<g className="grip" transform={`translate(${LEFT + plotW - tw - 32} ${pillTop - 10})`}>
								<rect data-testid={`exit-grip-${line.key}`} width={20} height={20} rx={6} />
								<path d="M7 8h6M7 12h6" />
							</g>
						</g>
					);
				})}
			</svg>
			{/* The text alternative: a readable summary and the bars as a table, so the
			    chart is never the only way to reach its numbers. */}
			<p className="small muted mt-8" data-testid="chart-summary">
				{rows.length} closed {timeframe} bars from {clock(rows[0]!.openTime)} to{" "}
				{clock(rows[rows.length - 1]!.openTime)} UTC. Last close{" "}
				{formatPrice(dec(rows[rows.length - 1]!.close))}.
				{showAth ? ` ATH ${formatPrice(dec(ath))}.` : ""}
			</p>
			<details className="mt-8" data-testid="chart-table">
				<summary className="small">
					View the newest {Math.min(30, rows.length)} of {rows.length} bars as a table
				</summary>
				<div className="table-wrap">
					<table className="table compact">
						<caption className="sr-only">Trade chart bars</caption>
						<thead>
							<tr>
								<th scope="col">Open time</th>
								<th scope="col" className="num">Open</th>
								<th scope="col" className="num">High</th>
								<th scope="col" className="num">Low</th>
								<th scope="col" className="num">Close</th>
								<th scope="col" className="num">Volume</th>
							</tr>
						</thead>
						<tbody>
							{[...rows].reverse().slice(0, 30).map((row) => (
								<tr key={row.key}>
									<td className="mono small">{row.openTime}</td>
									<td className="num mono">{formatPrice(dec(row.open))}</td>
									<td className="num mono">{formatPrice(dec(row.high))}</td>
									<td className="num mono">{formatPrice(dec(row.low))}</td>
									<td className="num mono">{formatPrice(dec(row.close))}</td>
									<td className="num mono">
										{row.volume === null ? "\u2014" : String(row.volume)}
									</td>
								</tr>
							))}
						</tbody>
					</table>
				</div>
			</details>
		</div>
	);
}
