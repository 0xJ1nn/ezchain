// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Icon } from "@/components/brand/icon";
import {
	MarketTable,
	marketFieldValue,
	type MarketTableSort,
} from "@/components/market-table";
import { SectionCustomize, useSectionFields } from "@/components/section-customize";
import { Badge, Panel } from "@/components/ui";
import { WatchlistToggle, useWatchlist } from "@/components/watchlist-toggle";
import {
	createMetadataAlert,
	deleteMetadataAlert,
	getMetadataAlerts,
	type MarketRow,
	type MetadataAlertRule,
} from "@/lib/api";
import {
	ALERT_COLUMN_KEYS,
	ALERT_WINDOWS,
	alertColumnForField,
	alertFieldName,
	type AlertWindow,
} from "@/lib/alert-fields";
import { formatUsdCompact, formatUsdPrice, shortAddress } from "@/lib/live-format";
import { sectionSpec } from "@/lib/section-fields";
import { useTokenMetadata } from "@/lib/use-token-metadata";
import { watchlistKey } from "@/lib/watchlist";
import styles from "./watchlist-view.module.css";

interface WatchlistRowResult {
	key: string;
	row: MarketRow;
}

interface WatchlistUnavailable {
	key: string;
	code: string;
	message: string;
}

interface LookupResponse {
	rows: WatchlistRowResult[];
	unavailable: WatchlistUnavailable[];
	looked_up_at: string;
}

interface LookupFailure {
	code: string;
	message: string;
}

interface FieldFilter {
	field: string;
	op: "gte" | "lte";
	value: string;
}

const SORT_STORE = "ez-sort:watchlist";
const FILTER_STORE = "ez-filters:watchlist";

// Fields a filter can compare, in the board's order. Only fields with a numeric value
// are offered: a filter over a text column would compare words.
const FILTER_FIELDS = [
	"price",
	"c5",
	"c1",
	"c24",
	"liq",
	"mc",
	"fdv",
	"hold",
	"top10",
	"dev",
	"txns",
	"vol",
	"makers",
	"bsr",
	"age",
	"checks",
] as const;

function fieldLabel(field: string): string {
	return sectionSpec("watchlist").fields.find((item) => item.key === field)?.label ?? field;
}

// A filter chip prints its value the way the column prints the row's: compact dollars
// for the USD columns, a signed percent for the change and percent columns, a plain
// count for the rest, and "N of 7" for checks (the board's seven safety checks). A
// value that is not a number yet (the draft is free text) prints as typed.
function formatFilterValue(field: string, value: string): string {
	const number = Number(value);
	if (!Number.isFinite(number) || value.trim() === "") return value;
	if (field === "checks") return `${value} of 7`;
	if (field === "price") return formatUsdPrice(value);
	if (field === "liq" || field === "mc" || field === "fdv" || field === "vol") {
		return formatUsdCompact(value);
	}
	if (field === "c5" || field === "c1" || field === "c24" || field === "top10" || field === "dev") {
		return `${number > 0 ? "+" : ""}${number.toFixed(2)}%`;
	}
	if (field === "bsr") return number.toFixed(2);
	if (field === "hold" || field === "txns" || field === "makers") {
		return number.toLocaleString("en-US");
	}
	return value;
}

function isLookupResponse(value: unknown): value is LookupResponse {
	if (!value || typeof value !== "object") return false;
	const candidate = value as Record<string, unknown>;
	return (
		Array.isArray(candidate.rows) &&
		Array.isArray(candidate.unavailable) &&
		typeof candidate.looked_up_at === "string"
	);
}

function utcTime(iso: string): string {
	const date = new Date(iso);
	return Number.isNaN(date.getTime()) ? "unknown time" : `${date.toISOString().slice(11, 19)} UTC`;
}

function countLabel(count: number, singular: string, plural: string): string {
	return `${count} ${count === 1 ? singular : plural}`;
}

function readStored<T>(key: string, fallback: T, parse: (value: unknown) => T | null): T {
	try {
		const raw = localStorage.getItem(key);
		if (raw === null) return fallback;
		return parse(JSON.parse(raw) as unknown) ?? fallback;
	} catch {
		return fallback;
	}
}

function writeStored(key: string, value: unknown): void {
	try {
		localStorage.setItem(key, JSON.stringify(value));
	} catch {
		// A blocked store keeps the choice for this visit only.
	}
}

function parseSort(value: unknown): MarketTableSort | null {
	if (!value || typeof value !== "object") return null;
	const candidate = value as Record<string, unknown>;
	if (typeof candidate.key !== "string") return null;
	if (candidate.direction !== "asc" && candidate.direction !== "desc") return null;
	return { key: candidate.key, direction: candidate.direction };
}

function parseFilters(value: unknown): FieldFilter[] | null {
	if (!Array.isArray(value)) return null;
	const filters: FieldFilter[] = [];
	for (const item of value) {
		if (!item || typeof item !== "object") continue;
		const candidate = item as Record<string, unknown>;
		if (
			typeof candidate.field === "string" &&
			(candidate.op === "gte" || candidate.op === "lte") &&
			typeof candidate.value === "string"
		) {
			filters.push({ field: candidate.field, op: candidate.op, value: candidate.value });
		}
	}
	return filters;
}

// One in-flight lookup per key set. React Strict Mode mounts effects twice in
// development, and aborting the first request left the route handler to start over; a
// shared promise makes both mounts wait on the same read instead of racing.
const lookupRequests = new Map<string, Promise<LookupResponse>>();

function requestLookup(keys: string[]): Promise<LookupResponse> {
	const signature = keys.join("|");
	const existing = lookupRequests.get(signature);
	if (existing) return existing;

	const query = new URLSearchParams();
	for (const key of keys) query.append("key", key);
	const request = fetch(`/watchlist/rows?${query.toString()}`, { cache: "no-store" })
		.then(async (response) => {
			const payload: unknown = await response.json().catch(() => null);
			if (!response.ok) {
				const detail = (payload as { detail?: { code?: unknown; message?: unknown } } | null)
					?.detail;
				throw {
					code: typeof detail?.code === "string" ? detail.code : `HTTP_${response.status}`,
					message:
						typeof detail?.message === "string"
							? detail.message
							: `The watchlist lookup returned ${response.status}.`,
				} satisfies LookupFailure;
			}
			if (!isLookupResponse(payload)) {
				throw {
					code: "WATCHLIST_RESPONSE_INVALID",
					message: "The watchlist lookup returned an unrecognised response.",
				} satisfies LookupFailure;
			}
			return payload;
		})
		.finally(() => {
			lookupRequests.delete(signature);
		});
	lookupRequests.set(signature, request);
	return request;
}

function AlertDialog({
	row,
	onClose,
	opener,
}: {
	row: MarketRow;
	onClose: () => void;
	/** The bell button that opened this dialog; focus returns to it on close. */
	opener: HTMLElement | null;
}) {
	const [field, setField] = useState("price");
	const [direction, setDirection] = useState<"up" | "down">("down");
	const [threshold, setThreshold] = useState("20");
	const [window, setWindow] = useState("5m");
	const [action, setAction] = useState<"notify" | "exit">("notify");
	const [rules, setRules] = useState<MetadataAlertRule[] | null>(null);
	const [notice, setNotice] = useState<{ tone: "ok" | "err"; text: string } | null>(null);
	const [busy, setBusy] = useState(false);
	const close = useRef<HTMLButtonElement>(null);
	const dialogRef = useRef<HTMLDivElement>(null);
	const onCloseRef = useRef(onClose);
	useEffect(() => {
		onCloseRef.current = onClose;
	});

	// Escape closes the dialog, Tab stays inside it, and closing returns focus to
	// the bell that opened it. The create/remove writes keep their plain buttons:
	// the board shows no held confirmation for an alert write (its watchlist bell
	// and Automate "Create alert" are plain buttons), so none is invented here.
	useEffect(() => {
		function onKeyDown(event: KeyboardEvent) {
			if (event.key === "Escape") {
				event.preventDefault();
				onCloseRef.current();
				return;
			}
			if (event.key !== "Tab") return;
			const root = dialogRef.current;
			if (!root) return;
			const focusable = [
				...root.querySelectorAll<HTMLElement>(
					'button:not([disabled]), input:not([disabled]), select:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])',
				),
			].filter((el) => el.offsetParent !== null || el === document.activeElement);
			if (focusable.length === 0) return;
			const first = focusable[0]!;
			const last = focusable[focusable.length - 1]!;
			if (event.shiftKey && document.activeElement === first) {
				event.preventDefault();
				last.focus();
			} else if (!event.shiftKey && document.activeElement === last) {
				event.preventDefault();
				first.focus();
			}
		}
		document.addEventListener("keydown", onKeyDown);
		return () => {
			document.removeEventListener("keydown", onKeyDown);
			opener?.focus();
		};
		// Mount-only: opener and the close action are read through refs/props captured
		// at open, so a parent re-render never re-traps or refocuses mid-dialog.
		// eslint-disable-next-line react-hooks/exhaustive-deps
	}, []);

	useEffect(() => {
		let active = true;
		getMetadataAlerts(row.chain, row.base_token)
			.then((list) => {
				if (active) setRules(list);
			})
			.catch((error: unknown) => {
				if (!active) return;
				setRules([]);
				setNotice({
					tone: "err",
					text: error instanceof Error ? error.message : "The alert list could not be read.",
				});
			});
		close.current?.focus();
		return () => {
			active = false;
		};
	}, [row.chain, row.base_token]);

	async function submit(event: React.FormEvent) {
		event.preventDefault();
		setBusy(true);
		setNotice(null);
		try {
			// The server names its fields (market.price_usd, windows.<window>.bsr, ...);
			// the column key the dialog holds is only the local spelling of one.
			const servedField = alertFieldName(field, window as AlertWindow);
			if (!servedField) {
				setNotice({
					tone: "err",
					text: `METADATA_ALERT_INVALID_RULE: ${fieldLabel(field)} has no served alert field.`,
				});
				return;
			}
			const rule = await createMetadataAlert(row.chain, row.base_token, {
				field: servedField,
				direction,
				threshold_pct: threshold,
				window,
				action,
			});
			setRules((current) => [...(current ?? []), rule]);
			setNotice({
				tone: "ok",
				text: `Alert saved: ${fieldLabel(field)} ${rule.direction} ${rule.threshold_pct}% over ${rule.window}.`,
			});
		} catch (error) {
			const code =
				error && typeof error === "object" && "code" in error
					? String((error as { code: unknown }).code)
					: "ALERT_NOT_SAVED";
			setNotice({
				tone: "err",
				text: `${code}: ${error instanceof Error ? error.message : String(error)}`,
			});
		} finally {
			setBusy(false);
		}
	}

	async function remove(rule: MetadataAlertRule) {
		setBusy(true);
		try {
			const result = await deleteMetadataAlert(row.chain, row.base_token, rule.id);
			if (!result.removed) {
				setNotice({ tone: "err", text: "The API did not remove the rule." });
				return;
			}
			setRules((current) => (current ?? []).filter((item) => item.id !== rule.id));
			setNotice({ tone: "ok", text: "Alert removed." });
		} catch (error) {
			setNotice({
				tone: "err",
				text: error instanceof Error ? error.message : "The alert could not be removed.",
			});
		} finally {
			setBusy(false);
		}
	}

	return (
		<div className={styles.backdrop} role="presentation" onClick={onClose}>
			<div
				className="dlg"
				ref={dialogRef}
				role="dialog"
				aria-modal="true"
				aria-label={`Alerts for ${row.symbol}`}
				onClick={(event) => event.stopPropagation()}
			>
				<div className="dh">
					<h2>Alerts for {row.symbol}</h2>
					<span className="small muted">
						{row.chain} · {shortAddress(row.base_token)} · rules are stored by the API per token
					</span>
				</div>
				<div className="db">
					<form className={styles.alertForm} onSubmit={submit}>
						<label className="field">
							<span>Field</span>
							<select value={field} onChange={(event) => setField(event.target.value)} aria-label="Alert field">
								{ALERT_COLUMN_KEYS.map((key) => (
									<option key={key} value={key}>
										{fieldLabel(key)}
									</option>
								))}
							</select>
						</label>
						<label className="field">
							<span>Moves</span>
							<select
								value={direction}
								onChange={(event) => setDirection(event.target.value === "up" ? "up" : "down")}
								aria-label="Alert direction"
							>
								<option value="down">down</option>
								<option value="up">up</option>
							</select>
						</label>
						<label className="field">
							<span>By % in</span>
							<input
								inputMode="decimal"
								value={threshold}
								onChange={(event) => setThreshold(event.target.value)}
								aria-label="Alert threshold percent"
							/>
						</label>
						<label className="field">
							<span>Window</span>
							<select value={window} onChange={(event) => setWindow(event.target.value)} aria-label="Alert window">
								{ALERT_WINDOWS.map((key) => (
									<option key={key} value={key}>
										{key}
									</option>
								))}
							</select>
						</label>
						<label className="field">
							<span>Then</span>
							<select
								value={action}
								onChange={(event) => setAction(event.target.value === "exit" ? "exit" : "notify")}
								aria-label="Alert action"
							>
								<option value="notify">notify</option>
								<option value="exit">exit</option>
							</select>
						</label>
						<button type="submit" className="btn primary" disabled={busy}>
							{busy ? "Saving…" : "Create alert"}
						</button>
					</form>

					{notice ? (
						<div className={`note ${notice.tone === "err" ? "err" : ""}`} role="status">
							{notice.text}
						</div>
					) : null}

					<div className={styles.rules}>
						{rules === null ? (
							<span className="small muted">Reading this token&apos;s rules…</span>
						) : rules.length === 0 ? (
							<span className="small muted">No rules on this token yet.</span>
						) : (
							rules.map((rule) => (
								<div key={rule.id} className={styles.rule}>
									<span className="mono small">
										{/* A saved rule carries the served field name; the reader gets the column's label. */}
										{fieldLabel(alertColumnForField(rule.field) ?? rule.field)}{" "}
										{rule.direction} {rule.threshold_pct}% · {rule.window} · {rule.action}
									</span>
									<button
										type="button"
										className="btn sm ghost"
										onClick={() => remove(rule)}
										disabled={busy}
									>
										Remove
									</button>
								</div>
							))
						)}
					</div>
				</div>
				<div className="df">
					<button type="button" className="btn" ref={close} onClick={onClose}>
						Close
					</button>
				</div>
			</div>
		</div>
	);
}

export function WatchlistView({
	chainNames,
	live,
	heldKeys = [],
	heldError = null,
}: {
	chainNames: Record<string, string>;
	live: boolean;
	/** `chain:base_token` keys the paper account holds, from the server read in `page.tsx`. */
	heldKeys?: readonly string[];
	/** The reason code when that read failed, so "open" is never confused with "unknown". */
	heldError?: string | null;
}) {
	const entries = useWatchlist();
	const [ready, setReady] = useState(false);
	const [lookup, setLookup] = useState<LookupResponse | null>(null);
	const [error, setError] = useState<LookupFailure | null>(null);
	const [loading, setLoading] = useState(false);
	const [attempt, setAttempt] = useState(0);
	const [alertFor, setAlertFor] = useState<MarketRow | null>(null);
	const alertOpenerRef = useRef<HTMLElement | null>(null);
	const signatureRef = useRef<string | null>(null);

	// Field choices, sort and filters are per section and survive a reload; Display
	// settings reads the same keys and resets them.
	const fieldState = useSectionFields("watchlist");
	const [sort, setSort] = useState<MarketTableSort>({ key: "c24", direction: "desc" });
	const [filters, setFilters] = useState<FieldFilter[]>([]);
	const [addOpen, setAddOpen] = useState(false);
	const [draft, setDraft] = useState<FieldFilter>({ field: "liq", op: "gte", value: "25000" });

	useEffect(() => {
		setReady(true);
		setSort(readStored(SORT_STORE, { key: "c24", direction: "desc" } as MarketTableSort, parseSort));
		setFilters(readStored(FILTER_STORE, [] as FieldFilter[], parseFilters));
	}, []);

	useEffect(() => {
		const signature = entries
			.map((entry) => watchlistKey(entry.chain, entry.base_token))
			.join("|");
		if (signatureRef.current !== signature) {
			// A different set of keys has no previous answer. Clearing the last lookup
			// prevents a newly added token from being called unavailable while it loads.
			signatureRef.current = signature;
			setLookup(null);
		}
		if (entries.length === 0) {
			setLookup(null);
			setError(null);
			setLoading(false);
			return;
		}
		const keys = entries.map((entry) => watchlistKey(entry.chain, entry.base_token));
		let active = true;
		setLoading(true);
		setError(null);
		requestLookup(keys)
			.then((payload) => {
				if (active) setLookup(payload);
			})
			.catch((caught: unknown) => {
				if (!active) return;
				const failure = caught as Partial<LookupFailure>;
				setError({
					code:
						typeof failure.code === "string" ? failure.code : "WATCHLIST_UNAVAILABLE",
					message:
						typeof failure.message === "string"
							? failure.message
							: "The watchlist lookup failed.",
				});
			})
			.finally(() => {
				if (active) setLoading(false);
			});
		return () => {
			active = false;
		};
	}, [entries, attempt]);

	const rowByKey = new Map<string, MarketRow>();
	const reasonByKey = new Map<string, WatchlistUnavailable>();
	if (lookup) {
		for (const item of lookup.rows) rowByKey.set(item.key, item.row);
		for (const item of lookup.unavailable) reasonByKey.set(item.key, item);
	}

	const availableRows: MarketRow[] = [];
	const unavailableEntries: Array<{
		key: string;
		entry: (typeof entries)[number];
		reason: WatchlistUnavailable;
	}> = [];
	for (const entry of entries) {
		const key = watchlistKey(entry.chain, entry.base_token);
		const row = rowByKey.get(key);
		if (row) {
			availableRows.push(row);
			continue;
		}
		unavailableEntries.push({
			key,
			entry,
			reason: reasonByKey.get(key) ?? {
				key,
				code: "LOOKUP_INCOMPLETE",
				message: "The lookup did not report a market row for this token.",
			},
		});
	}

	// The metadata read is one per token and shared with the columns; the filters use
	// the same numeric value a column sorts on.
	const metadataState = useTokenMetadata(
		availableRows.map((row) => ({ chain: row.chain, address: row.base_token })),
	);
	const now = Date.now();
	const visibleRows = availableRows.filter((row) => {
		if (filters.length === 0) return true;
		const metadata = metadataState.metadata.get(watchlistKey(row.chain, row.base_token));
		return filters.every((filter) => {
			const value = marketFieldValue(filter.field, row, metadata, now);
			const bound = Number(filter.value);
			if (value === null || !Number.isFinite(bound)) return false;
			return filter.op === "gte" ? value >= bound : value <= bound;
		});
	});
	// While the metadata read is still pending, an unknown value already excludes its
	// row, so no hidden count is claimed until the read settles: it would appear and
	// then vanish as answers arrive.
	const hiddenByFilters = metadataState.pending
		? 0
		: availableRows.length - visibleRows.length;

	const changeSort = (key: string) => {
		setSort((current) => {
			const next: MarketTableSort =
				current.key === key
					? { key, direction: current.direction === "desc" ? "asc" : "desc" }
					: { key, direction: "desc" };
			writeStored(SORT_STORE, next);
			return next;
		});
	};

	const saveFilters = (next: FieldFilter[]) => {
		setFilters(next);
		writeStored(FILTER_STORE, next);
	};

	// The board's page header (.ph/.ctl, app.html #watchlist): the search field and
	// Customize sit in the header, not on a row of their own. The search opens the
	// Markets results for its text (`/markets?q=...`); a token is starred from its
	// row or page there, which writes the same browser list this page reads.
	const header = (
		<header className="ph">
			<h1>Watchlist</h1>
			<form className="ctl" action="/markets" method="get" role="search">
				<label className="field search">
					<Icon name="search" size={15} />
					<input
						name="q"
						placeholder="Add any asset or address"
						aria-label="Add any asset or address"
					/>
				</label>
				<SectionCustomize
					section="watchlist"
					fields={fieldState.fields}
					onToggle={fieldState.toggle}
					onReset={fieldState.reset}
				/>
			</form>
		</header>
	);

	if (!ready) {
		return (
			<>
				{header}
				<Panel
					title="Reading this browser's watchlist"
					action={<Badge tone="ghost">LOCAL</Badge>}
				>
					<div className="note" role="status" aria-live="polite">
						Reading starred tokens from browser storage. No account or server copy is involved.
					</div>
				</Panel>
			</>
		);
	}

	if (entries.length === 0) {
		return (
			<>
				{header}
				<Panel
				title="No starred tokens yet"
				sub="stored in this browser only"
				action={<Badge tone="ghost">BROWSER-LOCAL</Badge>}
			>
				<p>
					Star a row on <Link href="/markets">Markets</Link> to keep the token here. The list
					is a key in this browser&apos;s local storage: no account, no server copy and no
					order.
				</p>
				<p className="small muted mt-8">
					Clearing site data removes it. If browser storage is blocked, a star lasts only for
					the current page.
				</p>
				<div className="row mt-12">
					<Link className="btn primary" href="/markets">
						Browse markets →
					</Link>
				</div>
				</Panel>
			</>
		);
	}

	return (
		<>
			{header}
			<div className={styles.summary}>
				<div className="row">
					<Badge tone="ghost">BROWSER-LOCAL</Badge>
					<Badge tone={live ? "ok" : "ghost"}>{live ? "LIVE FETCH" : "FIXTURE DATA"}</Badge>
					<span className="small muted">
						{lookup
							? `${countLabel(entries.length, "starred token", "starred tokens")} · ${availableRows.length} available · ${unavailableEntries.length} unavailable · looked up ${utcTime(lookup.looked_up_at)}`
							: `${countLabel(entries.length, "starred token", "starred tokens")} · looking up…`}
					</span>
				</div>
				<button
					type="button"
					className="btn sm"
					onClick={() => setAttempt((value) => value + 1)}
					disabled={loading}
				>
					{loading ? "Refreshing…" : "Refresh"}
				</button>
			</div>

			<div className={styles.controls}>
				<div className={styles.chips} aria-label="Watchlist filters">
					<span className="label" style={{ marginRight: 4 }}>
						Filters
					</span>
					{filters.map((filter, index) => (
						<span key={`${filter.field}-${filter.op}-${filter.value}-${index}`} className="fchip">
							{fieldLabel(filter.field)} {filter.op === "gte" ? "≥" : "≤"}{" "}
							<b>{formatFilterValue(filter.field, filter.value)}</b>
							<button
								type="button"
								aria-label={`Remove ${fieldLabel(filter.field)} filter`}
								onClick={() => saveFilters(filters.filter((_, i) => i !== index))}
							>
								<Icon name="close" size={12} />
							</button>
						</span>
					))}
					<button
						type="button"
						className="btn sm ghost"
						aria-expanded={addOpen}
						onClick={() => setAddOpen((value) => !value)}
					>
						<Icon name="funnel" size={14} />
						Add filter
					</button>
					<span className="small muted" style={{ marginLeft: "auto" }}>
						Sorted by <b>{fieldLabel(sort.key)}</b> · click any column
						{hiddenByFilters > 0 ? ` · ${hiddenByFilters} hidden by filters` : ""}
					</span>
				</div>
				{addOpen ? (
					<form
						className={styles.filterForm}
						onSubmit={(event) => {
							event.preventDefault();
							saveFilters([...filters, draft]);
							setAddOpen(false);
						}}
					>
						<label className="field">
							<span>Field</span>
							<select
								value={draft.field}
								onChange={(event) => setDraft({ ...draft, field: event.target.value })}
								aria-label="Filter field"
							>
								{FILTER_FIELDS.map((key) => (
									<option key={key} value={key}>
										{fieldLabel(key)}
									</option>
								))}
							</select>
						</label>
						<label className="field">
							<span>Compare</span>
							<select
								value={draft.op}
								onChange={(event) =>
									setDraft({ ...draft, op: event.target.value === "lte" ? "lte" : "gte" })
								}
								aria-label="Filter operator"
							>
								<option value="gte">at least</option>
								<option value="lte">at most</option>
							</select>
						</label>
						<label className="field">
							<span>Value</span>
							<input
								value={draft.value}
								onChange={(event) => setDraft({ ...draft, value: event.target.value })}
								inputMode="decimal"
								aria-label="Filter value"
							/>
						</label>
						<button type="submit" className="btn sm primary">
							Add
						</button>
					</form>
				) : null}
			</div>

			{loading && !lookup && (
				<Panel
					title="Looking up starred tokens"
					sub="the list itself never leaves this browser"
					action={<Badge tone="ghost">MARKET FEED</Badge>}
				>
					<div className="note" role="status" aria-live="polite">
						Reading the market feed for{" "}
						{countLabel(entries.length, "starred token", "starred tokens")}.
					</div>
				</Panel>
			)}

			{error && (
				<Panel
					title="Watchlist lookup failed"
					action={<Badge tone="err">{error.code}</Badge>}
					footer={
						<button
							type="button"
							className="btn sm"
							onClick={() => setAttempt((value) => value + 1)}
						>
							Retry
						</button>
					}
				>
					<div className="note err">{error.message}</div>
					<p className="small muted mt-8">
						The stars are still in this browser. No rows are substituted for a failed read.
						{lookup ? " The last successful lookup is shown below." : ""}
					</p>
				</Panel>
			)}

			{lookup && availableRows.length > 0 && (
				<Panel
					flush
					title="Starred markets"
					sub="current market rows for starred tokens"
					action={
						<span className="row">
							{heldError ? <Badge tone="warn">{heldError}</Badge> : null}
							<Badge tone="ghost">{availableRows.length} AVAILABLE</Badge>
						</span>
					}
					footer={
						<span>
							Use the pressed star to remove a token from this browser. Source and age are
							per row; prices are discovery data, not executable quotes. The Position
							column is the paper account&apos;s own read, not a claim about a chain balance.
							{heldError
								? " The position read failed, so this column is blank rather than assuming nothing is held."
								: ""}
						</span>
					}
				>
					<MarketTable
						rows={visibleRows}
						chainNames={chainNames}
						heldKeys={heldError ? undefined : heldKeys}
						showStar
						section="watchlist"
						fields={fieldState.fields}
						metadata={metadataState.metadata}
						metadataErrors={metadataState.errors}
						sort={sort}
						onSort={changeSort}
						renderActions={({ row }) => (
							<span className={styles.actions}>
								<button
									type="button"
									className="btn icon sm ghost"
									aria-label={`Alert on ${row.symbol}`}
									onClick={(event) => {
										alertOpenerRef.current = event.currentTarget;
										setAlertFor(row);
									}}
								>
									<Icon name="notifications" size={14} />
								</button>
								<Link
									className="btn sm"
									href={`/trade?${new URLSearchParams({ chain: row.chain, token: row.base_token }).toString()}`}
								>
									Trade
								</Link>
							</span>
						)}
					/>
					{visibleRows.length === 0 && hiddenByFilters > 0 ? (
						<div className="note" style={{ padding: 12 }}>
							Every starred row is hidden by the filters. Remove one to see it again.
						</div>
					) : null}
				</Panel>
			)}

			{lookup && availableRows.length === 0 && (
				<Panel
					title="No starred market rows available"
					sub="the tokens stay listed below"
					action={<Badge tone="warn">MARKET DATA</Badge>}
				>
					<p className="small muted">
						None of the {countLabel(entries.length, "starred token", "starred tokens")} appear
						in the current market feed. They are reported below as unavailable rather than
						dropped.
					</p>
				</Panel>
			)}

			{lookup && unavailableEntries.length > 0 && (
				<div className="mt-16">
					<Panel
						title="Unavailable starred tokens"
						sub="reported, not hidden"
						action={<Badge tone="warn">{unavailableEntries.length}</Badge>}
						footer={
							<span>
								A starred token stays listed when the feed has no pair. Search markets to
								see whether a new pair exists.
							</span>
						}
					>
						<div className="table-wrap">
							<table className="table" data-testid="watchlist-unavailable">
								<thead>
									<tr>
										<th scope="col">Token</th>
										<th scope="col">Chain</th>
										<th scope="col">Status</th>
										<th scope="col">Lookup</th>
									</tr>
								</thead>
								<tbody>
									{unavailableEntries.map(({ key, entry, reason }) => {
										const search = new URLSearchParams({
											chain: entry.chain,
											q: entry.base_token,
										});
										return (
											<tr key={key}>
												<td>
													<div className={styles.identity}>
														<WatchlistToggle
															chain={entry.chain}
															baseToken={entry.base_token}
															symbol={entry.symbol}
															name={entry.name}
														/>
														<span>
															<span className="strong">{entry.symbol}</span>
															<span className="sub" style={{ display: "block" }}>
																{entry.name ? `${entry.name} · ` : ""}
																{shortAddress(entry.base_token)}
															</span>
														</span>
													</div>
												</td>
												<td>{chainNames[entry.chain] ?? entry.chain}</td>
												<td>
													<Badge tone="warn">{reason.code}</Badge>
													<span className="small muted" style={{ display: "block" }}>
														{reason.message}
													</span>
												</td>
												<td>
													<Link className="btn sm" href={`/markets?${search.toString()}`}>
														Search markets
													</Link>
												</td>
											</tr>
										);
									})}
								</tbody>
							</table>
						</div>
					</Panel>
				</div>
			)}

			{alertFor ? (
				<AlertDialog
					row={alertFor}
					opener={alertOpenerRef.current}
					onClose={() => setAlertFor(null)}
				/>
			) : null}
		</>
	);
}
