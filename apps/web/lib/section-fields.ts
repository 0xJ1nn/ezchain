// SPDX-License-Identifier: AGPL-3.0-or-later
// The board's field registry (design/brand/app.html FIELDS): every data section, the
// fields it can show in board order, and which are on by default. One registry feeds
// each section's Customize popover and Settings -> Display, so the two can never
// disagree about what a section has.
//
// The choice is browser-local, one localStorage key per section, exactly like the
// board. A blocked or corrupt store falls back to the board's defaults.

export type SectionId =
	| "holdings"
	| "tiles"
	| "watchlist"
	| "launches"
	| "trending"
	| "strip";

export interface FieldSpec {
	key: string;
	label: string;
	on: boolean;
}

export interface SectionSpec {
	id: SectionId;
	name: string;
	where: string;
	/** The route that renders the section, so Display can link to its Customize. */
	href: string;
	fields: FieldSpec[];
}

export const SECTION_STORAGE_PREFIX = "ez-fields:";

export const SECTIONS: SectionSpec[] = [
	{
		id: "holdings",
		name: "Holdings",
		where: "Home",
		href: "/",
		fields: [
			{ key: "bal", label: "Balance", on: false },
			{ key: "val", label: "Value", on: true },
			{ key: "avg", label: "Average entry", on: false },
			{ key: "mark", label: "Mark", on: false },
			{ key: "pnl", label: "P&L $ and %", on: true },
			{ key: "share", label: "Share of book", on: true },
			{ key: "liq", label: "Liquidity", on: true },
			{ key: "c5", label: "5m change", on: false },
			{ key: "bsr", label: "BSR", on: false },
			{ key: "exits", label: "Exits", on: true },
		],
	},
	{
		id: "tiles",
		name: "Position tiles",
		where: "Portfolio",
		href: "/portfolio",
		fields: [
			{ key: "liq", label: "Liquidity", on: true },
			{ key: "c5", label: "5m change", on: true },
			{ key: "bsr", label: "BSR", on: true },
			{ key: "hold", label: "Holders", on: true },
		],
	},
	{
		id: "watchlist",
		name: "Watchlist",
		where: "Watchlist",
		href: "/watchlist",
		fields: [
			{ key: "price", label: "Price", on: true },
			{ key: "c5", label: "5m", on: false },
			{ key: "c1", label: "1h", on: true },
			{ key: "c24", label: "24h", on: true },
			{ key: "liq", label: "Liquidity", on: true },
			{ key: "mc", label: "Market cap", on: false },
			{ key: "fdv", label: "FDV", on: false },
			{ key: "lp", label: "LP lock", on: false },
			{ key: "hold", label: "Holders", on: false },
			{ key: "top10", label: "Top 10", on: false },
			{ key: "dev", label: "Dev", on: false },
			{ key: "txns", label: "Txns 24h", on: false },
			{ key: "vol", label: "Volume 24h", on: false },
			{ key: "makers", label: "Makers 24h", on: false },
			{ key: "bsr", label: "BSR 24h", on: true },
			{ key: "age", label: "Age", on: false },
			{ key: "checks", label: "Checks", on: true },
			{ key: "spark", label: "Last 7 days", on: false },
		],
	},
	{
		id: "launches",
		name: "Launches",
		where: "Markets",
		href: "/markets?tab=launches",
		fields: [
			{ key: "age", label: "Age", on: true },
			{ key: "price", label: "Price", on: false },
			{ key: "mc", label: "Market cap", on: true },
			{ key: "liq", label: "Liquidity", on: true },
			{ key: "hold", label: "Holders", on: true },
			{ key: "c5", label: "5m", on: true },
			{ key: "c1", label: "1h", on: true },
			{ key: "bsr", label: "BSR", on: true },
			{ key: "vol", label: "Volume", on: false },
			{ key: "bonding", label: "Bonding", on: false },
			{ key: "checks", label: "Checks", on: true },
		],
	},
	{
		id: "trending",
		name: "Trending",
		where: "Markets",
		href: "/markets?tab=trending",
		fields: [
			{ key: "vol", label: "Volume 24h", on: true },
			{ key: "price", label: "Price", on: true },
			{ key: "liq", label: "Liquidity", on: true },
			{ key: "hold", label: "Holders", on: false },
			{ key: "c5", label: "5m", on: false },
			{ key: "c1", label: "1h", on: true },
			{ key: "c24", label: "24h", on: true },
			{ key: "bsr", label: "BSR", on: true },
			{ key: "age", label: "Age", on: false },
			{ key: "checks", label: "Checks", on: true },
		],
	},
	{
		id: "strip",
		name: "Trade metadata strip",
		where: "Trade",
		href: "/trade",
		fields: [
			{ key: "txns", label: "Txns", on: true },
			{ key: "vol", label: "Volume", on: true },
			{ key: "makers", label: "Makers", on: true },
			{ key: "bsr", label: "BSR", on: true },
		],
	},
];

export function sectionSpec(id: SectionId): SectionSpec {
	const found = SECTIONS.find((section) => section.id === id);
	if (!found) throw new Error(`unknown section ${id}`);
	return found;
}

export function sectionDefaults(id: SectionId): Set<string> {
	return new Set(sectionSpec(id).fields.filter((field) => field.on).map((field) => field.key));
}

export function sectionStorageKey(id: SectionId): string {
	return `${SECTION_STORAGE_PREFIX}${id}`;
}

/** The stored choice, or the board's defaults when nothing valid is stored. */
export function readSectionFields(id: SectionId): Set<string> {
	try {
		const raw = localStorage.getItem(sectionStorageKey(id));
		const parsed: unknown = raw === null ? null : JSON.parse(raw);
		if (Array.isArray(parsed)) {
			const known = new Set(sectionSpec(id).fields.map((field) => field.key));
			return new Set(
				parsed.filter((key): key is string => typeof key === "string" && known.has(key)),
			);
		}
	} catch {
		// A private-mode store or a corrupt value falls back to the board's defaults.
	}
	return sectionDefaults(id);
}

/** Persist one section's choice. Returns false when the store refused it. */
export function writeSectionFields(id: SectionId, fields: Set<string>): boolean {
	try {
		localStorage.setItem(sectionStorageKey(id), JSON.stringify([...fields]));
		return true;
	} catch {
		return false;
	}
}

export function resetSectionFields(id: SectionId): void {
	try {
		localStorage.removeItem(sectionStorageKey(id));
	} catch {
		// Nothing stored, nothing to clear.
	}
}

export function resetAllSectionFields(): void {
	for (const section of SECTIONS) resetSectionFields(section.id);
}
