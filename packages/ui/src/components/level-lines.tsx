// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useCallback, useRef, type KeyboardEvent, type PointerEvent } from "react";

/**
 * Draggable chart levels, presentational only. The caller owns the prices and
 * applies its own validation; this component reports a price change through
 * `onChange` and never reads a quote, a chart series or the ledger.
 */
export interface LevelLine {
	id: string;
	price: number;
	label: string;
	className?: string;
	draggable?: boolean;
}

export function LevelLines({
	lines,
	yForPrice,
	priceForY,
	width,
	height,
	onChange,
	step = 0.0001,
}: {
	lines: readonly LevelLine[];
	yForPrice: (price: number) => number;
	priceForY: (y: number) => number;
	width: number;
	height: number;
	onChange: (id: string, price: number) => void;
	step?: number;
}) {
	const drag = useRef<string | null>(null);

	const move = useCallback(
		(id: string, y: number) => {
			const price = priceForY(Math.max(0, Math.min(height, y)));
			if (Number.isFinite(price) && price > 0) onChange(id, price);
		},
		[height, onChange, priceForY],
	);

	function onPointerMove(event: PointerEvent<SVGGElement>) {
		if (!drag.current) return;
		const svg = event.currentTarget.ownerSVGElement;
		if (!svg) return;
		const bounds = svg.getBoundingClientRect();
		move(drag.current, ((event.clientY - bounds.top) / bounds.height) * height);
	}

	function onKeyDown(event: KeyboardEvent<SVGGElement>, line: LevelLine) {
		if (line.draggable === false) return;
		const delta = event.key === "ArrowUp" ? step : event.key === "ArrowDown" ? -step : 0;
		if (delta === 0) return;
		event.preventDefault();
		onChange(line.id, Math.max(step, line.price + delta));
	}

	return (
		<g className="level-lines" onPointerMove={onPointerMove} onPointerUp={() => (drag.current = null)}>
			{lines.map((line) => {
				const y = yForPrice(line.price);
				return (
					<g
						key={line.id}
						className={line.className ?? "ol"}
						role="slider"
						tabIndex={line.draggable === false ? -1 : 0}
						aria-label={line.label}
						aria-valuetext={`${line.label} ${line.price}`}
						aria-valuenow={line.price}
						onPointerDown={(event) => {
							if (line.draggable === false) return;
							drag.current = line.id;
							event.currentTarget.setPointerCapture?.(event.pointerId);
						}}
						onKeyDown={(event) => onKeyDown(event, line)}
					>
						<line className="hit" x1="0" y1={y} x2={width} y2={y} strokeWidth={16} stroke="transparent" />
						<line className="guide" x1="0" y1={y} x2={width} y2={y} />
						<text x={4} y={y - 4}>{line.label}</text>
					</g>
				);
			})}
		</g>
	);
}
