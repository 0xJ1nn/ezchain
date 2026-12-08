// SPDX-License-Identifier: AGPL-3.0-or-later

// The board-to-route pairing for the parity gate. The board is the private design
// source in the workspace; the route is the product surface ported from it. A board
// screen is addressed by hash (app.html#markets) and a skin by query (?theme=light).
export interface Pair {
	route: string;
	board: string;
	screen?: string;
	label: string;
}

export const VIEWPORTS = [
	{ width: 1440, height: 900 },
	{ width: 390, height: 844 },
] as const;

export const SKINS = ["light", "dark"] as const;
export type Skin = (typeof SKINS)[number];

export function boardOrigin(): string {
	return process.env.EZCHAIN_BOARD_URL ?? "http://127.0.0.1:8791";
}

export function boardUrl(pair: Pair, skin: Skin): string {
	const [file, hash] = pair.board.split("#");
	const anchor = hash ?? pair.screen;
	return `${boardOrigin()}/${file}?theme=${skin}${anchor ? `#${anchor}` : ""}`;
}

export function screenSelector(pair: Pair): string | null {
	const hash = pair.board.split("#")[1] ?? pair.screen;
	return hash ? `.screen[data-s="${hash}"]` : null;
}

export const PAIRS: Pair[] = [
	{ route: "/", board: "app.html#home", label: "Home" },
	{ route: "/markets", board: "app.html#markets", label: "Markets" },
	{ route: "/trade", board: "app.html#trade", label: "Trade" },
	{
		route: "/tokens/solana/DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263",
		board: "trade.html",
		label: "Token trade",
	},
	{ route: "/watchlist", board: "app.html#watchlist", label: "Watchlist" },
	{ route: "/portfolio", board: "app.html#portfolio", label: "Portfolio" },
	{ route: "/wallets", board: "app.html#wallets", label: "Wallets" },
	{ route: "/wallets/wallet_solana", board: "wallets.html", label: "Wallet detail" },
	{ route: "/exits", board: "app.html#exits", label: "Exits" },
	{ route: "/automate", board: "app.html#automate", label: "Automate" },
	{ route: "/settings", board: "app.html#settings", label: "Settings" },
	{ route: "/settings/general", board: "app.html#settings", label: "Settings general" },
	{ route: "/settings/risk", board: "app.html#settings", label: "Settings risk" },
	{ route: "/settings/trade-policy", board: "app.html#settings", label: "Settings trade policy" },
	{ route: "/settings/trading", board: "app.html#settings", label: "Settings trading" },
];

// Boards that carry brand foundation or components rather than a product screen. They
// are reviewed in the design workspace and have no route to pair with.
export const UNPAIRED_BOARDS = [
	"brand.html",
	"glass.html",
	"elements.html",
	"social.html",
	"agent.html",
];
