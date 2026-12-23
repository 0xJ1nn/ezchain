// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { CandleEmptyState } from "@/components/candle-chart";
import { useHoldMs } from "@/components/confirm/use-confirm";
import { Badge, Panel } from "@/components/ui";
import { TradeChart, type ChartType, type ExitLineKey, type TradeMarker } from "@ezchain/ui";
import {
	ApiError,
	postPaperOrder,
	type Candle,
	type PaperOrder,
	type Quote,
	type Reason,
	type Side,
	type SellShare,
} from "@/lib/api";

import {
	createProtectionArmSet,
	getProtectionArms,
	type PaperApiMode,
	type ProtectionProfile,
} from "@/lib/protection-api";
import {
	armedExitSeeds,
	buildTradeExitsArms,
	decNumber as dec,
	nextArmedBaseline,
} from "@/lib/trade-exits";
import {
	previewTradePolicy,
	type PolicyWarning,
} from "@/lib/trade-policy-api";
import { Ticket } from "@/components/ticket";
import { LiveTicket } from "@/components/live/live-ticket";
import { ExitsPanel, type ExitsNotice } from "./exits-panel";
import { Moments } from "./moments";
import styles from "./trade.module.css";
import { formatPrice } from "@/lib/live-format";

function newIdempotencyKey(): string {
	if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
		return crypto.randomUUID();
	}
	return `web-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

function baseEntry(quote: Quote | null, candles: Candle[]): number {
	const fromQuote = quote ? Number(quote.price) : Number.NaN;
	const fromSeries = candles.length > 0 ? Number(candles[candles.length - 1]!.close) : Number.NaN;
	const value = Number.isFinite(fromQuote) && fromQuote > 0 ? fromQuote : fromSeries;
	return Number.isFinite(value) && value > 0 ? value : 0;
}

/**
 * One Trade screen: the chart and the ticket share a single state. Dragging an exit
 * line writes the same number the panel shows; saving and confirming both go through the
 * paper clients. A fill is stamped only after the API accepts it.
 */
export function TradeScreen({
	chain,
	tokenAddress,
	symbol,
	timeframe,
	candles,
	candlesReason,
	quote,
	quoteReason,
	side,
	amount,
	mode,
	profiles,
	smartProfileId,
	initialProfileId,
	initialArmed,
	realMoney = false,
}: {
	chain: string;
	tokenAddress: string;
	symbol: string;
	timeframe: string;
	candles: Candle[];
	/** Why the series is empty, shown in the chart's place. */
	candlesReason: string;
	quote: Quote | null;
	quoteReason: Reason | null;
	side: Side;
	amount: string;
	mode: PaperApiMode;
	/** The built-in smart table plus the person's saved profiles. */
	profiles: ProtectionProfile[];
	smartProfileId: string | null;
	initialProfileId: string | null;
	/** Every armed exit on this position, with the params the server read. */
	initialArmed: { id: string; kind: string; params: Record<string, unknown> }[];
	/** The API reports live execution: the paper ticket is replaced, never shown beside it. */
	realMoney?: boolean;
}) {
	const router = useRouter();
	const holdMs = useHoldMs();
	const [localSide, setLocalSide] = useState<Side>(side);
	const [chartType, setChartType] = useState<ChartType>("candles");
	const [showEma20, setShowEma20] = useState(true);
	const [showEma50, setShowEma50] = useState(true);
	const [showVolume, setShowVolume] = useState(true);
	const [showAth, setShowAth] = useState(true);
	const [armed, setArmed] = useState(initialArmed);
	const armedOnThisPosition = <T extends { status: string; chain: string; token_address: string }>(
		rows: T[],
	): T[] =>
		rows.filter(
			(arm) =>
				arm.status === "armed" &&
				arm.chain === chain &&
				arm.token_address === tokenAddress,
		);

	// Fixture mode keeps arms in this browser's store, which the server render
	// cannot read; the panel still starts from the set this tab actually holds.
	useEffect(() => {
		if (mode !== "fixture") return;
		let live = true;
		void getProtectionArms().then((result) => {
			if (!live || !result.ok) return;
			setArmed(
				armedOnThisPosition(result.data).map((arm) => ({
					id: arm.id,
					kind: arm.kind,
					params: arm.params as Record<string, unknown>,
				})),
			);
		});
		return () => {
			live = false;
		};
		// eslint-disable-next-line react-hooks/exhaustive-deps -- re-read only when the position changes
	}, [chain, mode, tokenAddress]);

	const entry = useMemo(() => baseEntry(quote, candles), [quote, candles]);
	const chosen = profiles.find((profile) => profile.id === initialProfileId) ?? null;
	const firstTarget = chosen && chosen.targets.length > 0 ? Number(chosen.targets[0]!.gain_pct) : null;
	// The exits the server says are armed seed the panel's fields (#877): a reload
	// must show the stop the engine actually holds, not the profile's older one.
	const seeds = armedExitSeeds(initialArmed);
	const [stop, setStop] = useState(() =>
		seeds.stop !== null
			? seeds.stop
			: chosen?.stop_loss_pct
				? Number(dec(baseEntry(quote, candles) * (1 - Number(chosen.stop_loss_pct) / 100)))
				: Number(dec(baseEntry(quote, candles) * 0.97)),
	);
	const [targets, setTargets] = useState<number[]>(() => {
		if (seeds.targets.length > 0) return seeds.targets;
		const base = baseEntry(quote, candles);
		if (chosen && chosen.targets.length > 0) {
			return chosen.targets.map((target) =>
				Number(dec(base * (1 + Number(target.gain_pct) / 100))),
			);
		}
		if (chosen) return [];
		return [base * 1.04, base * 1.07, base * 1.1].map((value) => Number(dec(value)));
	});
	const [sizes, setSizes] = useState<string[]>(() =>
		seeds.targets.length > 0
			? seeds.sizes
			: chosen && chosen.targets.length > 0
			? chosen.targets.map((target) => target.size_pct)
			: chosen
				? []
				: ["40", "35", "25"],
	);
	const [trail, setTrail] = useState(() => {
		const pct = seeds.trailing ? Number(seeds.trailing.distance) : null;
		const base = baseEntry(quote, candles);
		if (pct !== null && Number.isFinite(pct) && pct > 0) {
			return Number(dec(base * (1 - pct / 100)));
		}
		return chosen?.trailing_pct
			? Number(dec(base * (1 - Number(chosen.trailing_pct) / 100)))
			: Number(dec(base * 0.99));
	});
	const [trailStart, setTrailStart] = useState(() =>
		seeds.trailing?.start !== null && seeds.trailing?.start !== undefined
			? seeds.trailing.start
			: Number(dec(baseEntry(quote, candles) * (1 + (firstTarget ?? 6) / 100))),
	);
	const [trailDistance, setTrailDistance] = useState(
		() => seeds.trailing?.distance ?? chosen?.trailing_pct ?? "1.5",
	);
	const [profileId, setProfileId] = useState<string | null>(chosen?.id ?? null);

	const [exitsNotice, setExitsNotice] = useState<ExitsNotice | null>(null);
	const [savingExits, setSavingExits] = useState(false);
	const [fill, setFill] = useState<PaperOrder | null>(null);
	const [markers, setMarkers] = useState<TradeMarker[]>([]);
	const [ticketError, setTicketError] = useState<{ code: string; message: string } | null>(null);
	const [submitting, setSubmitting] = useState(false);
	const [idem, setIdem] = useState(() => newIdempotencyKey());
	const [warnings, setWarnings] = useState<PolicyWarning[]>([]);

	useEffect(() => {
		setLocalSide(side);
	}, [side]);

	const quoteIdentity = quote
		? `${quote.side}|${quote.amount_in}|${quote.token_out}|${quote.source.observed_at}`
		: `no-quote|${side}|${amount}`;

	useEffect(() => {
		setIdem(newIdempotencyKey());
		setFill(null);
		setMarkers([]);
		setTicketError(null);
	}, [quoteIdentity]);

	// Ask the server for its choice findings on this exact size before the hold. The
	// preview is read-only; a failed check shows nothing and the order gate still decides.
	// Sells are reduce-only exits and are never warned, so only buys are previewed.
	useEffect(() => {
		setWarnings([]);
		if (localSide !== "buy" || !quote || quoteReason || fill) return;
		let cancelled = false;
		const timer = window.setTimeout(async () => {
			try {
				const preview = await previewTradePolicy({
					profile: null,
					amount_usd: amount,
					equity_usd: null,
				});
				if (!cancelled) setWarnings(preview.warnings ?? []);
			} catch {
				if (!cancelled) setWarnings([]);
			}
		}, 400);
		return () => {
			cancelled = true;
			window.clearTimeout(timer);
		};
	}, [amount, localSide, quote, quoteReason, fill, quoteIdentity]);

	const rewardRisk = useMemo(() => {
		const risk = entry - stop;
		if (!(risk > 0)) return "—";
		const reward = targets.reduce(
			(sum, target, index) => sum + Math.max(0, target - entry) * (Number(sizes[index]) / 100),
			0,
		);
		return `1 : ${(reward / risk).toFixed(1)}`;
	}, [entry, stop, targets, sizes]);

	const athPrice = useMemo(
		() => (candles.length > 0 ? Math.max(...candles.map((candle) => Number(candle.high) || 0)) : null),
		[candles],
	);

	function changeLine(key: ExitLineKey, price: number) {
		if (!(price > 0)) return;
		setProfileId(null);
		const rounded = Number(dec(price));
		if (key === "stop") setStop(Math.min(rounded, Number(dec(entry * 0.999))));
		else if (key === "trail") setTrail(rounded);
		else setTargets((current) => current.map((value, index) => (index === Number(key.slice(3)) ? rounded : value)));
	}

	function applyProfile(profile: ProtectionProfile | null) {
		setProfileId(profile?.id ?? null);
		if (!profile || !(entry > 0)) return;
		if (profile.stop_loss_pct) {
			setStop(Number(dec(entry * (1 - Number(profile.stop_loss_pct) / 100))));
		}
		if (profile.targets.length > 0) {
			setTargets(
				profile.targets.map((target) =>
					Number(dec(entry * (1 + Number(target.gain_pct) / 100))),
				),
			);
			setSizes(profile.targets.map((target) => target.size_pct));
		} else {
			setTargets([]);
			setSizes([]);
		}
		if (profile.trailing_pct) {
			setTrailDistance(profile.trailing_pct);
			setTrail(Number(dec(entry * (1 - Number(profile.trailing_pct) / 100))));
			const first = profile.targets[0]?.gain_pct;
			setTrailStart(Number(dec(entry * (1 + Number(first ?? 6) / 100))));
		} else {
			setTrailDistance("");
		}
	}

	async function saveExits() {
		setExitsNotice(null);
		if (!(stop > 0)) {
			setExitsNotice({ tone: "err", text: "Enter a positive stop price before saving." });
			return;
		}
		if (targets.some((target) => !(target > entry))) {
			setExitsNotice({ tone: "err", text: "Every target must sit above the entry price." });
			return;
		}
		if (targets.length > 0) {
			const total = sizes.reduce((sum, size) => sum + Number(size), 0);
			if (total !== 100) {
				setExitsNotice({ tone: "err", text: "Target sizes must add up to 100 percent." });
				return;
			}
		}
		const distance = Number(trailDistance);
		const trailing = trailDistance.trim() !== "" && distance > 0;
		if (trailDistance.trim() !== "" && !trailing) {
			setExitsNotice({ tone: "err", text: "Enter a positive trailing distance." });
			return;
		}

		// One atomic set: the server stores every exit or none of them, and
		// replaces the sets this screen armed before for this position.
		const arms = buildTradeExitsArms({ stop, targets, sizes, trailDistance, trailStart });

		setSavingExits(true);
		try {
			const saved = await createProtectionArmSet(
				{
					chain,
					token_address: tokenAddress,
					token_symbol: symbol,
					source: "trade_screen",
					profile_id: profileId,
					expected_armed: armed,
					arms,
				},
				mode,
			);
			setArmed(nextArmedBaseline(saved, armed));
			const leftAlone =
				saved.untouched_arm_ids.length > 0
					? ` ${saved.untouched_arm_ids.length} existing exit(s) armed elsewhere were left armed.`
					: "";
			setExitsNotice({
				tone: "ok",
				text: `Exits armed: ${realMoney ? "live" : "paper"} stop, ${targets.length} target(s)${trailing ? " and a trailing stop" : ""} were stored.${leftAlone}`,
			});
		} catch (error) {
			setExitsNotice({
				tone: "err",
				text: error instanceof Error ? error.message : "The exits could not be stored.",
			});
		} finally {
			setSavingExits(false);
		}
	}

	async function confirmOrder(amountOverride?: string, share?: SellShare) {
		if ((!quote && !share) || submitting || fill) return;
		setSubmitting(true);
		setTicketError(null);
		try {
			const order = await postPaperOrder({
				chain,
				token_address: tokenAddress,
				side: localSide,
				...(share === undefined
					? { amount_usd: amountOverride ?? amount }
					: share === "initials"
						? { sell_initials: true }
						: { sell_percent: share }),
				// A key names one payload: each share is its own order, and a retry of the
				// same share replays it instead of selling twice.
				idempotency_key: share === undefined ? idem : `${idem}-${share}`,
			});
			if (order.status === "rejected" || order.status === "cancelled") {
				setTicketError({
					code: "ORDER_REJECTED",
					message: order.reason ?? "the API returned no reason",
				});
			} else {
				setFill(order);
				// A marker sits on the last closed bar; without one there is nowhere to put it.
				if (candles.length > 0) {
					setMarkers((current) => [
						...current,
						{ index: candles.length - 1, side: localSide === "sell" ? "sell" : "buy" },
					]);
				}
			}
		} catch (error) {
			const apiError = error instanceof ApiError ? error : null;
			setTicketError({
				code: apiError?.code ?? "WEB_ERROR",
				message: error instanceof Error ? error.message : String(error),
			});
		} finally {
			setSubmitting(false);
		}
	}

	function chooseSide(next: Side) {
		setLocalSide(next);
		const query = new URLSearchParams({ chain, token: tokenAddress, side: next, amount, timeframe });
		router.push(`/trade?${query.toString()}`);
	}

	function chooseAmount(next: string) {
		if (!/^\d+(\.\d{1,2})?$/.test(next) || !(Number(next) > 0)) return;
		const query = new URLSearchParams({ chain, token: tokenAddress, side: localSide, amount: next, timeframe });
		router.push(`/trade?${query.toString()}`);
	}

	const canSend = Boolean(quote && !quoteReason && !fill && entry > 0);

	return (
		<div className="stack" data-testid="trade-screen">
			<div className={styles.trade}>
				<div className="stack">
					{candles.length === 0 ? (
						<Panel title="Trade chart" sub={`${symbol} · ${timeframe}`}>
							<CandleEmptyState reason={candlesReason} />
						</Panel>
					) : (
						<Panel
							title="Trade chart"
							sub={`${symbol} · ${timeframe} · ${candles.length} closed bars`}
							action={
								<>
									<Badge tone="ghost">PAPER</Badge>
									<div className="seg" role="group" aria-label="Chart type">
										{(["candles", "line", "area"] as ChartType[]).map((type) => (
											<button
												key={type}
												type="button"
												className={chartType === type ? "on" : ""}
												aria-pressed={chartType === type}
												data-testid={`chart-type-${type}`}
												onClick={() => setChartType(type)}
											>
												{type[0]!.toUpperCase() + type.slice(1)}
											</button>
										))}
									</div>
								</>
							}
							footer="Closing bars come from the candle endpoint. EMA values and the series high are computed from those bars; exit lines are your own state, draggable or editable in the panel."
						>
							<TradeChart
								candles={candles}
								symbol={symbol}
								timeframe={timeframe}
								type={chartType}
								showEma20={showEma20}
								showEma50={showEma50}
								showVolume={showVolume}
								showAth={showAth}
								entry={entry}
								markers={markers}
								lines={{ stop, targets, trail }}
								onLineChange={changeLine}
								formatPrice={formatPrice}
							/>
							<div className="row mt-12" style={{ gap: 8, flexWrap: "wrap" }} role="group" aria-label="Chart indicators">
								{(
									[
										["chart-toggle-ema20", "EMA 20", showEma20, setShowEma20],
										["chart-toggle-ema50", "EMA 50", showEma50, setShowEma50],
										["chart-toggle-vol", "Volume", showVolume, setShowVolume],
										["chart-toggle-ath", "ATH", showAth, setShowAth],
									] as const
								).map(([testid, label, value, setter]) => (
									<button
										key={testid}
										type="button"
										className={`btn sm${value ? " primary" : ""}`}
										aria-pressed={value}
										data-testid={testid}
										onClick={() => setter(!value)}
									>
										{label}
									</button>
								))}
							</div>
						</Panel>
					)}
					<Moments athPrice={athPrice} />
				</div>

				<div className="stack">
					{realMoney ? (
					<Panel
						className={styles.ticketPanel}
						title="Live ticket"
						sub={`${symbol} · real money`}
						action={<Badge tone="err">LIVE</Badge>}
						footer="Nothing is signed until you confirm the price on screen. The signer on this machine checks the order again before it signs."
					>
						<LiveTicket
							chain={chain}
							tokenAddress={tokenAddress}
							symbol={symbol}
							side={localSide}
							amount={amount}
							onSide={chooseSide}
							onAmount={chooseAmount}
						/>
					</Panel>
					) : (
					<Panel
						className={styles.ticketPanel}
						title="Ticket"
						sub={`${symbol} · paper order`}
						action={<Badge tone="ghost">PAPER</Badge>}
						footer={`Hold, don't tap (the default). A trade sends after ${holdMs} ms of holding. Letting go early drains the fill and nothing is sent. Settings → General → Confirm with can make it a double tap, a slide or a single tap; the key and its label follow. The stamp appears only when the paper order endpoint accepts the order. No key material is collected.`}
					>
						<Ticket
							symbol={symbol}
							side={localSide}
							amount={amount}
							quote={quote}
							quoteReason={quoteReason}
							fill={fill}
							ticketError={ticketError}
							submitting={submitting}
							canSend={canSend}
							mode={mode}
							warnings={warnings}
							onSide={chooseSide}
							onAmount={chooseAmount}
							onConfirm={confirmOrder}
						/>
					</Panel>
					)}

					<ExitsPanel
						entry={entry}
						symbol={symbol}
						size={quote ? (quote.side === "sell" ? quote.amount_in : quote.amount_out) : null}
						stop={stop}
						targets={targets}
						sizes={sizes}
						trail={trail}
						trailStart={trailStart}
						trailDistance={trailDistance}
						rewardRisk={rewardRisk}
						notice={exitsNotice}
						busy={savingExits}
						profiles={profiles}
						selectedProfileId={profileId}
						smartProfileId={smartProfileId}
						onProfile={applyProfile}
						onStop={(value) => {
							setProfileId(null);
							setStop(value);
						}}
						onTarget={(index, value) => {
							setProfileId(null);
							setTargets((current) => current.map((item, i) => (i === index ? value : item)));
						}}
						onSize={(index, value) => {
							setProfileId(null);
							setSizes((current) => current.map((item, i) => (i === index ? value : item)));
						}}
						onBreakeven={() => {
							setProfileId(null);
							setStop(entry);
						}}
						onTrail={(value) => {
							setProfileId(null);
							setTrail(value);
						}}
						onTrailStart={(value) => {
							setProfileId(null);
							setTrailStart(value);
						}}
						onTrailDistance={(value) => {
							setProfileId(null);
							setTrailDistance(value);
						}}
						onSave={saveExits}
					/>
				</div>
			</div>
		</div>
	);
}
