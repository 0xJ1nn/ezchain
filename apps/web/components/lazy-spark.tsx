// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

// Sparklines that load after the page, one at a time.
//
// The public candle source allows about 25 calls a minute. A page that waits for one series
// per row does not finish while that budget refills, and its backlog delays every other
// candle read. So a row asks for its own series once it is on screen, only one request is in
// flight per tab, and a row that has left the screen gives its place up.

import { MarketSpark, MoverSpark } from "@ezchain/ui";
import { useEffect, useRef, useState, type RefObject } from "react";
import { getCandles, type CandleTimeframe } from "@/lib/api";

interface Request {
	chain: string;
	token: string;
	timeframe: CandleTimeframe;
	limit: number;
}

const CACHE_TTL_MS = 10 * 60_000;
const FAILED_TTL_MS = 60_000;
const cache = new Map<string, { values: readonly number[]; until: number }>();
const waiting = new Map<string, { request: Request; listeners: Set<(values: readonly number[]) => void> }>();
let running = false;

const keyOf = (request: Request) =>
	`${request.chain}:${request.token}:${request.timeframe}:${request.limit}`;

function cached(key: string): readonly number[] | null {
	const hit = cache.get(key);
	return hit && hit.until > Date.now() ? hit.values : null;
}

async function drain(): Promise<void> {
	if (running) return;
	running = true;
	try {
		for (;;) {
			const next = waiting.entries().next();
			if (next.done) return;
			const [key, { request, listeners }] = next.value;
			let values: readonly number[] = [];
			let ttl = FAILED_TTL_MS;
			try {
				const series = await getCandles(request.chain, request.token, {
					timeframe: request.timeframe,
					limit: request.limit,
				});
				values = series.candles
					.map((candle) => Number(candle.close))
					.filter((value) => Number.isFinite(value));
				ttl = CACHE_TTL_MS;
			} catch {
				// No line for a series that could not be read, never a made-up one.
			}
			cache.set(key, { values, until: Date.now() + ttl });
			waiting.delete(key);
			for (const listener of listeners) listener(values);
		}
	} finally {
		running = false;
	}
}

function subscribe(request: Request, listener: (values: readonly number[]) => void): () => void {
	const key = keyOf(request);
	const entry = waiting.get(key) ?? { request, listeners: new Set() };
	entry.listeners.add(listener);
	waiting.set(key, entry);
	void drain();
	return () => {
		entry.listeners.delete(listener);
		// The request in flight stays: its answer is cached. One still queued is dropped.
		if (entry.listeners.size === 0 && waiting.keys().next().value !== key) waiting.delete(key);
	};
}

/** The series once it is known, or null while nobody has answered yet. */
function useSpark(request: Request, target: RefObject<Element | null>): readonly number[] | null {
	const { chain, token, timeframe, limit } = request;
	const [values, setValues] = useState<readonly number[] | null>(null);
	useEffect(() => {
		const wanted = { chain, token, timeframe, limit };
		const known = cached(keyOf(wanted));
		setValues(known);
		const element = target.current;
		if (known || !element) return;
		let release: (() => void) | null = null;
		const observer = new IntersectionObserver(
			([entry]) => {
				if (entry?.isIntersecting && !release) {
					release = subscribe(wanted, (series) => {
						observer.disconnect();
						setValues(series);
					});
				} else if (!entry?.isIntersecting && release) {
					release();
					release = null;
				}
			},
			{ rootMargin: "80px" },
		);
		observer.observe(element);
		return () => {
			observer.disconnect();
			release?.();
		};
	}, [chain, token, timeframe, limit, target]);
	return values;
}

/** The market table's 7-day trend for one row. */
export function LazyMarketSpark({
	chain,
	token,
	symbol,
}: {
	chain: string;
	token: string;
	symbol: string;
}) {
	const ref = useRef<HTMLSpanElement>(null);
	const values = useSpark({ chain, token, timeframe: "1d", limit: 7 }, ref);
	const series = values ?? [];
	return (
		<span ref={ref} data-spark={values === null ? "loading" : "ready"}>
			<MarketSpark
				values={[...series]}
				tone={series.length > 1 && series[series.length - 1]! < series[0]! ? "err" : "ok"}
				label={
					values === null
						? `${symbol} last 7 days loading`
						: series.length > 0
							? `${symbol} last 7 days`
							: `${symbol} last 7 days unavailable`
				}
			/>
		</span>
	);
}

/** The Movers card's line, from the pair's own hourly closes. */
export function LazyMoverSpark({ chain, token }: { chain: string; token: string }) {
	const ref = useRef<HTMLSpanElement>(null);
	const values = useSpark({ chain, token, timeframe: "1h", limit: 32 }, ref);
	return (
		<span ref={ref} data-spark={values === null ? "loading" : "ready"} style={{ minWidth: 80, minHeight: 28 }}>
			<MoverSpark values={values ?? []} />
		</span>
	);
}
