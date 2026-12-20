// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { toBlob } from "html-to-image";

import { formatUsd } from "@/lib/live-format";
import { Icon } from "./icon";
import { Logo } from "./logo";
import styles from "./pnl-card.module.css";

/**
 * What a P&L card may say about one position or one closed trade. It carries no
 * address, balance or wallet label by construction: those fields do not exist here.
 * Every money value is the server's own decimal string.
 */
export type PnlCardData = {
	symbol: string;
	chain: string;
	/** The token's display name from the server read; null falls back to the symbol. */
	name?: string | null;
	/** Raw server decimal, or null when the book has no mark. */
	pnlUsd: string | null;
	/** The server's return percent as a raw decimal; null keeps the dollar line big. */
	pnlPct?: string | null;
	kind: "position" | "closed";
	/** The execution mode the row reported, e.g. "paper". */
	mode: string;
};

export const SHARE_PNL_EVENT = "ezchain:share-pnl";

function signedUsd(value: string | null): string {
	if (value === null || value === "") return "—";
	const n = Number(value);
	if (!Number.isFinite(n)) return "—";
	return n > 0 ? `+${formatUsd(value)}` : formatUsd(value);
}

/** The board's big line: the server's return percent, signed, one decimal. */
function signedPct(value: string | null | undefined): string | null {
	if (value === null || value === undefined || value === "") return null;
	const n = Number(value);
	if (!Number.isFinite(n)) return null;
	return `${n < 0 ? "−" : n > 0 ? "+" : ""}${Math.abs(n).toFixed(1)}%`;
}

/** The board prints the chain capitalised ("Solana"); the slug is capitalised as text. */
function chainLabel(chain: string): string {
	return chain ? chain.charAt(0).toUpperCase() + chain.slice(1) : chain;
}

/** The board's seeded walk (design/brand/kit.js ezSeries), unchanged. */
function series(seed: number, n: number, drift: number): number[] {
	let s = seed;
	let v = 100;
	const out: number[] = [];
	for (let i = 0; i < n; i++) {
		s = (s * 16807) % 2147483647;
		v += (s / 2147483647 - 0.5) * 4 + drift;
		out.push(v);
	}
	return out;
}

function seedFor(data: PnlCardData): number {
	let seed = 7;
	for (const char of `${data.chain}:${data.symbol}`) {
		seed = (seed * 31 + char.charCodeAt(0)) % 2147483647;
	}
	return seed || 7;
}

/** The board's ezGlowLine: a decorative seeded line, never a price claim. */
function GlowLine({ seed }: { seed: number }) {
	const n = 48;
	const w = 300;
	const h = 64;
	const pad = 6;
	const points = series(seed, n, 1.6);
	const min = Math.min(...points);
	const max = Math.max(...points);
	const x = (i: number) => (i / (n - 1)) * w;
	const y = (v: number) => pad + (1 - (v - min) / (max - min || 1)) * (h - pad * 2);
	const d = points
		.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${y(v).toFixed(1)}`)
		.join("");
	const gradient = `pnl-glow-${seed}`;
	return (
		<svg
			className={styles.chart}
			viewBox={`0 0 ${w} ${h}`}
			width="100%"
			height={h}
			preserveAspectRatio="none"
			aria-hidden="true"
		>
			<defs>
				<linearGradient id={gradient} x1="0" y1="0" x2="0" y2="1">
					<stop offset="0" stopColor="#1fd897" stopOpacity=".35" />
					<stop offset="1" stopColor="#1fd897" stopOpacity="0" />
				</linearGradient>
			</defs>
			<path d={`${d}L${w} ${h}L0 ${h}Z`} fill={`url(#${gradient})`} />
			<path
				className={styles.glowLine}
				d={d}
				fill="none"
				stroke="#1fd897"
				strokeWidth="2"
				strokeLinejoin="round"
				strokeLinecap="round"
				vectorEffect="non-scaling-stroke"
			/>
			<circle cx={x(n - 1)} cy={y(points[n - 1])} r="3.5" fill="#7dffd0" />
		</svg>
	);
}

/** The board's share card (.share): the asset, the P&L, the glow and the lockup. */
export function PnlShareCard({ data }: { data: PnlCardData }) {
	const pct = signedPct(data.pnlPct);
	const loss =
		(data.pnlUsd !== null && Number(data.pnlUsd) < 0) ||
		(data.pnlPct != null && Number(data.pnlPct) < 0);
	const mode = data.mode.toUpperCase();
	const kind = data.kind === "closed" ? "Closed trade" : "Open position";
	return (
		<article
			className={`${styles.share}${loss ? ` ${styles.loss}` : ""}`}
			aria-label={`${mode} P&L card for ${data.symbol}`}
		>
			<div className={styles.top}>
				<span className={styles.coin}>{data.symbol.slice(0, 1)}</span>
				<div className={styles.nm}>
					<b>{data.name ?? data.symbol}</b>
					<span>
						{data.symbol} · {chainLabel(data.chain)}
					</span>
				</div>
				<span className={styles.paper}>{mode}</span>
			</div>
			<div>
				<div className={styles.big}>{pct ?? signedUsd(data.pnlUsd)}</div>
				<div className={styles.usd}>
					{pct !== null ? signedUsd(data.pnlUsd) : `${kind} · ${data.mode}`}
				</div>
			</div>
			<GlowLine seed={seedFor(data)} />
			<div className={styles.ft}>
				<Logo size={11} />
			</div>
		</article>
	);
}

/** A tile or closed-trade row opens the one card dialog with its own server row. */
export function SharePnlButton({ data, className }: { data: PnlCardData; className?: string }) {
	return (
		<button
			type="button"
			className={className ?? "btn icon sm ghost"}
			aria-label={`Share a P&L card for ${data.symbol}`}
			data-share-pnl={data.symbol}
			onClick={() => window.dispatchEvent(new CustomEvent(SHARE_PNL_EVENT, { detail: data }))}
		>
			<Icon name="send" size={16} />
		</button>
	);
}

type Card = { data: PnlCardData; seq: number };

/** One dialog for the whole app; every share button sends its row through the event. */
export function PnlShareDialog() {
	const [card, setCard] = useState<Card | null>(null);
	const [status, setStatus] = useState<string | null>(null);
	const [busy, setBusy] = useState(false);
	const cardRef = useRef<HTMLDivElement>(null);
	const seq = useRef(0);

	useEffect(() => {
		const onShare = (event: Event) => {
			const data = (event as CustomEvent<PnlCardData>).detail;
			setStatus(null);
			setCard({ data, seq: ++seq.current });
		};
		window.addEventListener(SHARE_PNL_EVENT, onShare);
		return () => window.removeEventListener(SHARE_PNL_EVENT, onShare);
	}, []);

	useEffect(() => {
		if (!card) return;
		const onKey = (event: KeyboardEvent) => {
			if (event.key === "Escape") setCard(null);
		};
		document.addEventListener("keydown", onKey);
		return () => document.removeEventListener("keydown", onKey);
	}, [card]);

	const copy = useCallback(async () => {
		const node = cardRef.current;
		if (!node || !card) return;
		setBusy(true);
		setStatus(null);
		try {
			if (typeof ClipboardItem === "undefined" || !navigator.clipboard?.write) {
				throw new Error("this browser cannot copy an image");
			}
			// Hand the clipboard a promise, so the write starts inside the click's gesture
			// while the card rasterizes.
			const png = toBlob(node, { pixelRatio: 2 }).then((blob) => {
				if (!blob) throw new Error("the card did not rasterize");
				return blob;
			});
			await navigator.clipboard.write([new ClipboardItem({ "image/png": png })]);
			setStatus("Image copied");
		} catch (error) {
			setStatus(`Could not copy the image: ${error instanceof Error ? error.message : String(error)}`);
		} finally {
			setBusy(false);
		}
	}, [card]);

	return (
		<div className="scrim" id="dialog-share-pnl" key={card?.seq ?? "closed"} hidden={card === null}>
			<section className="dlg" role="dialog" aria-modal="true" aria-labelledby="dialog-title-share-pnl">
				<header className="dh">
					<h2 id="dialog-title-share-pnl">Share P&amp;L</h2>
				</header>
				<div className="db">
					<div ref={cardRef} data-testid="pnl-card" style={{ display: "grid", justifyItems: "center" }}>
						{card ? <PnlShareCard data={card.data} /> : null}
					</div>
					<p style={{ margin: 0 }}>
						Paper is printed on the card. No address, balance or wallet label is shown.
					</p>
					{status ? (
						<p className="small muted" style={{ margin: 0 }} role="status">
							{status}
						</p>
					) : null}
				</div>
				<footer className="df">
					<button type="button" className="btn" onClick={() => setCard(null)}>
						Close
					</button>
					<button type="button" className="btn primary" onClick={copy} disabled={busy || !card}>
						<Icon name="copy" size={16} />
						Copy image
					</button>
				</footer>
			</section>
		</div>
	);
}
