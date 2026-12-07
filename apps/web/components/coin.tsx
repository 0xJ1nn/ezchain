// SPDX-License-Identifier: AGPL-3.0-or-later
import type { CSSProperties } from "react";
import styles from "./coin.module.css";

// The board's chain ids and token logos. Every mark is an exported file under
// public/brand; no SVG path is written here.
const CHAIN_ICONS: Record<string, string> = {
	solana: "solana",
	ethereum: "ethereum",
	base: "base",
	bnb: "bnb",
	arbitrum: "arbitrum",
	polygon: "polygon",
	avalanche: "avalanche",
	optimism: "optimism",
	tron: "tron",
	sui: "sui",
	ton: "ton",
	bitcoin: "bitcoin",
};

const TOKEN_LOGOS = new Set([
	"BTC",
	"ETH",
	"SOL",
	"BNB",
	"USDC",
	"USDT",
	"XRP",
	"LINK",
	"AVAX",
	"DOGE",
]);

// Token disc colours from the board's TK map (design/brand/app.html). Symbols
// the board does not define keep the neutral fallback; never invent a colour.
const TOKEN_COLORS: Record<string, string> = {
	BTC: "#f7931a",
	ETH: "#8c93f5",
	SOL: "#b57bff",
	BNB: "#f3ba2f",
	XRP: "#9fb4c8",
	LINK: "#4f7cff",
	AVAX: "#f2565b",
	DOGE: "#c9a94a",
	USDC: "#2775ca",
	GLIM: "#3fe0a5",
	PIXL: "#8b7cff",
	ZAPP: "#59c8ff",
	NOOD: "#f3b53f",
};

export function tokenColor(symbol: string | null | undefined): string | undefined {
	if (!symbol) return undefined;
	return TOKEN_COLORS[symbol.toUpperCase()];
}

export function chainIcon(chain: string | null | undefined): string | null {
	if (!chain) return null;
	const id = CHAIN_ICONS[chain];
	return id ? `/brand/chains/${id}.svg` : null;
}

export type CoinSize = "sm" | "md" | "lg";

export function Coin({
	symbol,
	name,
	chain,
	chainName,
	size = "md",
	color,
	venue,
	bridged,
}: {
	symbol: string;
	name?: string;
	chain?: string | null;
	chainName?: string;
	size?: CoinSize;
	color?: string;
	venue?: string;
	bridged?: string;
}) {
	const logo = TOKEN_LOGOS.has(symbol.toUpperCase())
		? `/brand/tokens/${symbol.toUpperCase()}.svg`
		: null;
	const badge = chainIcon(chain);
	const where = chainName ?? (chain ? chain : venue);
	const title = [name ?? symbol, where ? `on ${where}` : null, bridged ? `bridged by ${bridged}` : null]
		.filter(Boolean)
		.join(" ");
	return (
		<span
			className={styles.tok}
			data-size={size}
			data-testid="coin"
			style={{ "--c": color ?? "var(--text-2)" } as CSSProperties}
			title={title}
		>
			<span className={`${styles.coin} ${logo ? styles.img : ""}`} aria-hidden="true">
				{logo ? (
					// eslint-disable-next-line @next/next/no-img-element -- exported brand mark
					<img src={logo} alt="" width={32} height={32} />
				) : (
					symbol.trim().charAt(0).toUpperCase()
				)}
			</span>
			{badge && (
				<span className={styles.badge} aria-hidden="true">
					{/* eslint-disable-next-line @next/next/no-img-element -- exported brand mark */}
					<img
						src={badge}
						alt=""
						width={size === "lg" ? 18 : size === "sm" ? 10 : 14}
						height={size === "lg" ? 18 : size === "sm" ? 10 : 14}
					/>
				</span>
			)}
		</span>
	);
}
