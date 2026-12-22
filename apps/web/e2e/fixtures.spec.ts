// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";
import { activity, attribution, totals } from "../lib/dashboard-fixtures";
import { fixtureNewPairs } from "../lib/live-fixtures";
import { marketRows } from "../lib/markets-fixtures";
import { strategyParamFields } from "../lib/strategy-fixtures";
import { tokenPages } from "../lib/token-fixtures";

const num = (value: string) => Number(value.replace("\u2212", "-").replace(/[$,%+]/g, ""));

test("dashboard fixtures reconcile before they reach the UI", () => {
	// The four open-position PnLs must sum to the KPI. The wireframe sample numbers did not;
	// this is the regression guard for CONTRACT I10.
	expect(totals.unrealizedUsd).toBeCloseTo(-129.2, 2);

	// Attribution net PnL must equal realized PnL, and shares must sum to 100%.
	const net = attribution.reduce((sum, row) => sum + num(row.netPnl), 0);
	expect(net).toBeCloseTo(totals.realizedUsd, 2);
	const shares = attribution.reduce((sum, row) => sum + num(row.share), 0);
	expect(shares).toBeCloseTo(100, 1);

	// Exposure is a risk-limit number that includes wallet balances; it must not be
	// presented as the sum of the four open positions.
	expect(Math.round((totals.exposureUsd / totals.exposureCapUsd) * 100)).toBe(38);
	expect(totals.openPositionValueUsd).toBeCloseTo(220.5041, 4);
});

test("DCA form vocabulary matches the server validator", () => {	const dcaFields = strategyParamFields.filter((field) => field.kinds.includes("dca"));
	expect(dcaFields.map((field) => field.name).sort()).toEqual([
		"interval_minutes",
		"max_position_usd",
		"order_usd",
	]);
	expect(dcaFields.some((field) => field.name === "take_profit_pct")).toBe(false);
	expect(dcaFields.some((field) => field.name === "stop_loss_pct")).toBe(false);

	const dipFields = strategyParamFields
		.filter((field) => field.kinds.includes("dip"))
		.map((field) => field.name)
		.sort();
	expect(dipFields).toEqual([
		"entry_change_pct",
		"interval_minutes",
		"lookback",
		"max_position_usd",
		"order_usd",
		"stop_loss_pct",
		"take_profit_pct",
	]);
});

test("cross-page BONK constants agree", () => {
	const market = marketRows.find((row) => row.id === "bonk");
	const token = tokenPages["solana/bonk"];

	expect(market?.price).toBe("0.00003142");
	expect(token?.mark).toBe("$0.00003142");
	expect(token?.myPosition.cells.find((cell) => cell.k === "PnL")?.v).toBe("+42.6%");
	expect(token?.myPosition.cells.find((cell) => cell.k === "Equity")?.v).toBe("$127.60");
	expect(token?.myPosition.cells.find((cell) => cell.k === "Equity")?.sub).toBe(
		"banked $46.20",
	);
	expect(activity.find((row) => row.action === "SELL")?.title).toBe(
		"1,137,000 BONK → 46.20 USDC",
	);
});

test("new-pair fixtures keep unknown safety unknown, never a pass", () => {
	const list = fixtureNewPairs({ chain: "solana", limit: 100 });
	expect(list.rows.length).toBeGreaterThan(0);
	expect(list.safety_policy).toBe("fail_closed");
	for (const row of list.rows) {
		expect(row.source.name).toBe("fixture");
		expect(row.safety.reason).toMatch(/^SAFETY_(VERIFIED|FLAGGED|UNKNOWN)$/);
		// A row is tradeable only with a verified aggregate, never with a missing check.
		expect(row.tradeable).toBe(row.safety.status === "verified");
		if (row.safety.status !== "verified") {
			expect(row.not_tradeable_reason).toBe(row.safety.reason);
		}
	}
	const unknown = list.rows.find((row) => row.safety.status === "unknown");
	expect(unknown).toBeTruthy();
	// A miss is never a pass: no row's LP custody reads verified unless the aggregate
	// itself is verified.
	for (const row of list.rows) {
		const lp = row.safety.checks.find((check) => check.name === "lp_custody");
		if (lp?.status === "verified") expect(row.safety.status).toBe("verified");
	}
	const flagged = list.rows.find((row) => row.safety.status === "flagged");
	expect(flagged).toBeTruthy();
	expect(flagged?.tradeable).toBe(false);
});
