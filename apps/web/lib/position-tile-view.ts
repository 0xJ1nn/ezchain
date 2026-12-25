// SPDX-License-Identifier: AGPL-3.0-or-later
// Project a server PositionView row into the signature tile's one view model.
//
// The API does not return a chart history, a ladder, a trail or a hold budget for a
// position. Those tile zones are rendered as explicitly empty or "—" here: a server row
// is never padded with a drawn line, an invented rung or a made-up percentage.

import type { PositionTileView, TileTone } from "./position-fixtures";
import type { PaperPosition } from "./paper-api";
import type { ProtectionArm, ProtectionProfile } from "./protection-api";
import { markAge, money, positionKey } from "./position-view";

function tone(position: PaperPosition): TileTone {
	if (position.mark_usd === null || position.mark_status === "unknown") return "error";
	if (position.unrealized_usd === null) return "flat";
	const value = Number(position.unrealized_usd);
	if (!Number.isFinite(value) || value === 0) return "flat";
	return value > 0 ? "win" : "loss";
}

function pnlTone(position: PaperPosition): "ok" | "err" | "muted" {
	if (position.unrealized_usd === null) return "muted";
	const value = Number(position.unrealized_usd);
	if (!Number.isFinite(value) || value === 0) return "muted";
	return value > 0 ? "ok" : "err";
}

function markTone(position: PaperPosition): "live" | "stale" | "dead" {
	if (position.mark_usd === null || position.mark_status === "unknown") return "dead";
	if (position.mark_status === "stale" || position.mark_status === "future") return "stale";
	return "live";
}

function armParam(arm: ProtectionArm, key: string): string | null {
	const value = arm.params[key];
	return typeof value === "string" || typeof value === "number" ? String(value) : null;
}

/**
 * The board tile's exit chips, from the protection arms the server sent for this
 * position and nothing else: a chip appears only for an armed arm of that kind,
 * labelled from the arm's own percent or price param. No arm, no chip.
 */
function tileExits(
	position: PaperPosition,
	arms: ProtectionArm[],
	profiles: ProtectionProfile[],
): { exits: { label: string; tone: "err" | "ok" | "warn" }[]; profile?: string } {
	const mine = arms.filter(
		(arm) =>
			arm.status === "armed" &&
			arm.chain === position.chain &&
			arm.token_address === position.token_address,
	);
	const byKind = (kind: ProtectionArm["kind"]) => mine.find((arm) => arm.kind === kind);
	const exits: { label: string; tone: "err" | "ok" | "warn" }[] = [];
	const stop = byKind("stop_loss");
	if (stop) {
		const price = armParam(stop, "price_usd");
		const pct = armParam(stop, "loss_pct");
		exits.push({ label: price ? `SL $${price}` : pct ? `SL −${pct}%` : "SL", tone: "err" });
	}
	const take = byKind("take_profit");
	if (take) {
		const price = armParam(take, "price_usd");
		const pct = armParam(take, "gain_pct");
		exits.push({ label: price ? `TP $${price}` : pct ? `TP +${pct}%` : "TP", tone: "ok" });
	}
	const trail = byKind("trailing_stop");
	if (trail) {
		const price = armParam(trail, "trailing_price_usd");
		const pct = armParam(trail, "trailing_pct");
		exits.push({ label: price ? `Trail $${price}` : pct ? `Trail ${pct}%` : "Trail", tone: "warn" });
	}
	const profileId = mine.find((arm) => arm.profile_id)?.profile_id ?? null;
	const profile = profileId
		? profiles.find((entry) => entry.id === profileId)?.name
		: undefined;
	return { exits, ...(profile ? { profile } : {}) };
}

/** One tile per live or fixture server position, using only fields the API returned. */
export function positionToTile(
	position: PaperPosition,
	protection: ProtectionArm[] = [],
	profiles: ProtectionProfile[] = [],
): PositionTileView {
	const age = markAge(position);
	const source = position.source?.name ?? "no source returned";
	return {
		tileState: position.mark_usd === null ? "stale" : "riding",
		id: positionKey(position),
		symbol: position.symbol.slice(0, 2).toUpperCase(),
		name: position.symbol,
		sub: `${position.symbol} // ${source} // ${position.chain} ↗`,
		tone: tone(position),
		// Without a mark there is nothing to value the position against, so the line under
		// the dash says that instead of repeating the dash.
		pnlPct: position.mark_usd === null ? "No mark yet" : "—",
		pnlUsd: money(position.unrealized_usd, true),
		pnlTone: pnlTone(position),
		price: money(position.mark_usd),
		priceTone: position.mark_usd === null ? "muted" : undefined,
		// The board tile's Entry cell is the server averaged entry cost; the API
		// returns no held duration, so Held stays an em dash rather than a guess.
		entryPrice: money(position.avg_cost_usd),
		heldFor: "—",
		mark: `${source} · ${age.label}`,
		markTone: markTone(position),
		markToneClass: position.mark_usd === null ? "err" : undefined,
		// No mode tag. A tile build from a row must not assert an execution mode: the
		// dashboard already reads it from the server for its own KPI, and a second claim
		// derived from a constant is exactly the drift `the dashboard asserts no execution
		// mode of its own` exists to catch.
		// No age tag: the mark line below the Entry/Mark/Held row already carries
		// the mark's source and age, and a second age repeats it.
		tags: [{ label: position.chain, tone: "ghost" }],
		chart: {
			ariaLabel: `No chart history returned for ${position.symbol}; no line is drawn`,
			gridY: [],
			levels: [],
			points: "",
			dot: { x: 0, y: 0 },
			axis: [],
			foot: [],
		},
		// The board tile's four market cells, in the board's order. The positions
		// API returns none of these fields, so each stays an em dash whose title
		// says so; none is ever a zero.
		market: [
			{ k: "Liquidity", v: "—", src: "positions API returns no liquidity" },
			{ k: "5m", v: "—", src: "positions API returns no 5m change" },
			{ k: "BSR", v: "—", src: "positions API returns no buys/sells ratio" },
			{ k: "Holders", v: "—", src: "positions API returns no holder count" },
		],
		...tileExits(position, protection, profiles),
		money: [
			{ k: "In", v: money(position.avg_cost_usd) },
			{ k: "Value", v: money(position.market_value_usd) },
			{
				k: "Unreal",
				v: money(position.unrealized_usd, true),
				tone: pnlTone(position) === "ok" ? "ok" : pnlTone(position) === "err" ? "err" : undefined,
			},
			{ k: "Realized", v: "—" },
		],
		ladder: {
			kind: "note",
			state: "NOT REPORTED",
			// No exit plan is not a blocked sell: the position can still be sold.
			stateTone: "default",
			lastExecutable: "—",
			note: "The API returns no ladder, trail or rung for this position. No step is invented.",
		},
		prov: [
			{
				label: `mark ${position.mark_status} · ${age.label}`,
				tone: age.stale || age.unknown ? "warn" : "ghost",
			},
			{ label: `source ${source}`, tone: "ghost" },
		],
		budget: { kind: "text", cap: "NO HOLD BUDGET RETURNED" },
		actions: [{ label: "⋯", className: "btn sm", disabled: true, ariaLabel: `More actions for ${position.symbol}` }],
		note: "Server position view. Chart, ladder and trail zones stay empty because the API does not return them.",
	};
}
