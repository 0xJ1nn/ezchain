// SPDX-License-Identifier: AGPL-3.0-or-later
// Typed client for the position-protection surface.
//
// EZCHAIN_WEB_MODE=fixture keeps a browser-session copy of the arms so the
// positions form and the automations list agree without an API. Live mode
// always reaches /api/v1/protection. Unknown money values stay null and the
// pages print an em dash — they never become zero.

import { serverAuthorizationHeader } from "./api-auth";
import { webMode as dataWebMode } from "./api";

export type PaperApiMode = "fixture" | "live";
export type ProtectionKind = "stop_loss" | "trailing_stop" | "take_profit";
export type ProtectionStatus = "armed" | "triggered" | "cancelled" | "expired";
export type ProfileKind = "manual" | "smart";

export interface ProtectionArm {
	id: string;
	chain: string;
	token_address: string;
	token_symbol: string;
	kind: ProtectionKind;
	status: ProtectionStatus;
	params: Record<string, string | number | unknown>;
	peak_usd: string | null;
	triggered_levels: number[];
	triggered_at: string | null;
	order_id: string | null;
	expires_at: string | null;
	profile_id: string | null;
	/** Which screen armed the exit; the server assigns it, callers never send it. */
	origin?: string | null;
	version: number;
	created_at: string;
	updated_at: string;
	/** The account this exit protects. The engine never sells from the other one. */
	mode: "paper" | "live";
}

export interface ProtectionProfileTarget {
	gain_pct: string;
	size_pct: string;
}

export interface ProtectionProfileMatch {
	chain: string | null;
	type: string | null;
	ages: string[];
	liquidity: string | null;
	risk: string | null;
}

export interface ProtectionProfile {
	id: string;
	name: string;
	chain: string | null;
	kind: ProfileKind;
	stop_loss_pct: string | null;
	trailing_pct: string | null;
	take_profit_pct: string | null;
	targets: ProtectionProfileTarget[];
	match: ProtectionProfileMatch;
	move_stop_to_entry: boolean;
	builtin: boolean;
	used_by_arms: number;
	rules: string[];
	created_at: string;
	updated_at: string;
	mode: "paper";
}

export interface ProtectionSelection {
	chain: string;
	profile: ProtectionProfile | null;
	smart: ProtectionProfile | null;
	source: "choice" | "chain" | "smart" | "default" | null;
}

export type ProtectionResult<T> =
	| { ok: true; mode: PaperApiMode; data: T }
	| { ok: false; mode: PaperApiMode; error: { code: string; message: string } };

export interface ProtectionArmInput {
	chain: string;
	token_address: string;
	token_symbol: string;
	kind: ProtectionKind;
	params: Record<string, unknown>;
	profile_id?: string | null;
	expires_at?: string | null;
}

export interface ProtectionArmPatch {
	params: Record<string, unknown>;
	expected_version?: number;
}

export class ProtectionApiError extends Error {
	readonly code: string;
	readonly status: number;
	constructor(code: string, message: string, status = 0) {
		super(message);
		this.name = "ProtectionApiError";
		this.code = code;
		this.status = status;
	}
}

export function webMode(): PaperApiMode {
	// One reader of the switch: lib/api.ts also refuses fixture mode in a live build.
	return dataWebMode();
}

function apiBase() {
	if (typeof window !== "undefined") return "";
	return (process.env.EZCHAIN_API_URL ?? "http://127.0.0.1:8000").replace(/\/+$/, "");
}

interface ErrorEnvelope {
	code?: string;
	message?: string;
	detail?: { code?: string; message?: string } | string;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
	const response = await fetch(`${apiBase()}/api/v1${path}`, {
		...init,
		cache: "no-store",
		headers: {
			"content-type": "application/json",
			...(init?.headers ?? {}),
			...serverAuthorizationHeader(),
		},
	});
	if (!response.ok) {
		let body: ErrorEnvelope = {};
		try {
			body = (await response.json()) as ErrorEnvelope;
		} catch {
			// Non-JSON bodies still fail closed with the HTTP status.
		}
		const detail = body.detail;
		const code =
			(typeof detail === "object" && detail?.code) ||
			body.code ||
			`HTTP_${response.status}`;
		const message =
			(typeof detail === "object" && detail?.message) ||
			(typeof detail === "string" ? detail : undefined) ||
			body.message ||
			`request failed with status ${response.status}`;
		throw new ProtectionApiError(code, message, response.status);
	}
	if (response.status === 204) return undefined as T;
	return (await response.json()) as T;
}

async function capture<T>(work: () => Promise<T>): Promise<ProtectionResult<T>> {
	const mode = webMode();
	try {
		return { ok: true, mode, data: await work() };
	} catch (error) {
		const apiError = error instanceof ProtectionApiError ? error : null;
		return {
			ok: false,
			mode,
			error: {
				code: apiError?.code ?? "API_UNREACHABLE",
				message:
					apiError?.message ??
					(error instanceof Error ? error.message : "the API could not be reached"),
			},
		};
	}
}

const STORE_KEY = "ezchain-fixture-protection-arms";
const PROFILE_STORE_KEY = "ezchain-fixture-protection-profiles";

function now() {
	return new Date().toISOString();
}

export function readFixtureArms(): ProtectionArm[] {
	if (typeof window === "undefined") return [];
	try {
		const raw = window.sessionStorage.getItem(STORE_KEY);
		if (!raw) return [];
		const parsed = JSON.parse(raw) as ProtectionArm[];
		return Array.isArray(parsed) ? parsed : [];
	} catch {
		return [];
	}
}

export function writeFixtureArms(arms: ProtectionArm[]) {
	if (typeof window === "undefined") return;
	try {
		window.sessionStorage.setItem(STORE_KEY, JSON.stringify(arms));
	} catch {
		// Storage is best-effort; the client state still shows the arm.
	}
}

/** Profiles saved in this browser session (fixture mode only). */
export function readFixtureProfiles(): ProtectionProfile[] {
	if (typeof window === "undefined") return [];
	try {
		const raw = window.sessionStorage.getItem(PROFILE_STORE_KEY);
		if (!raw) return [];
		const parsed = JSON.parse(raw) as ProtectionProfile[];
		return Array.isArray(parsed) ? parsed : [];
	} catch {
		return [];
	}
}

export function writeFixtureProfiles(profiles: ProtectionProfile[]) {
	if (typeof window === "undefined") return;
	try {
		window.sessionStorage.setItem(PROFILE_STORE_KEY, JSON.stringify(profiles));
	} catch {
		// Storage is best-effort; the form still reports what it saved.
	}
}

export const fixtureProtectionArms: ProtectionArm[] = [];

const noMatch: ProtectionProfileMatch = {
	chain: null,
	type: null,
	ages: [],
	liquidity: null,
	risk: null,
};

export const fixtureProtectionProfiles: ProtectionProfile[] = [
	{
		id: "profile-global-guarded",
		name: "Guarded",
		chain: null,
		kind: "smart",
		stop_loss_pct: "8",
		trailing_pct: "5",
		take_profit_pct: "20",
		targets: [],
		match: { ...noMatch },
		move_stop_to_entry: false,
		builtin: false,
		used_by_arms: 0,
		rules: ["Stop out at 8% below entry.", "Trail 5% below the highest price."],
		created_at: now(),
		updated_at: now(),
		mode: "paper",
	},
	{
		id: "profile-solana-tight",
		name: "Tight",
		chain: "solana",
		kind: "manual",
		stop_loss_pct: "5",
		trailing_pct: "3",
		take_profit_pct: null,
		targets: [
			{ gain_pct: "5", size_pct: "40" },
			{ gain_pct: "10", size_pct: "35" },
			{ gain_pct: "15", size_pct: "25" },
		],
		match: { ...noMatch },
		move_stop_to_entry: false,
		builtin: false,
		used_by_arms: 0,
		rules: [],
		created_at: now(),
		updated_at: now(),
		mode: "paper",
	},
];

// The built-in smart table, the same names and values the API serves.
export const fixtureBuiltinProfiles: ProtectionProfile[] = [
	{
		id: "builtin-fast-meme",
		name: "Fast meme",
		chain: null,
		kind: "smart",
		stop_loss_pct: "25",
		trailing_pct: "15",
		take_profit_pct: null,
		targets: [
			{ gain_pct: "50", size_pct: "40" },
			{ gain_pct: "100", size_pct: "35" },
			{ gain_pct: "200", size_pct: "25" },
		],
		match: { ...noMatch, chain: "solana", type: "meme", ages: ["new", "young"] },
		move_stop_to_entry: false,
		builtin: true,
		used_by_arms: 0,
		rules: ["Matches young Solana meme coins."],
		created_at: "",
		updated_at: "",
		mode: "paper",
	},
	{
		id: "builtin-standard",
		name: "Standard",
		chain: null,
		kind: "smart",
		stop_loss_pct: "8",
		trailing_pct: "4",
		take_profit_pct: null,
		targets: [
			{ gain_pct: "10", size_pct: "40" },
			{ gain_pct: "20", size_pct: "35" },
			{ gain_pct: "35", size_pct: "25" },
		],
		match: { ...noMatch },
		move_stop_to_entry: false,
		builtin: true,
		used_by_arms: 0,
		rules: ["Matches every coin no other profile claims."],
		created_at: "",
		updated_at: "",
		mode: "paper",
	},
	{
		id: "builtin-majors-swing",
		name: "Majors swing",
		chain: null,
		kind: "smart",
		stop_loss_pct: "2.5",
		trailing_pct: "0.7",
		take_profit_pct: null,
		targets: [
			{ gain_pct: "2.5", size_pct: "40" },
			{ gain_pct: "4.5", size_pct: "35" },
			{ gain_pct: "6.5", size_pct: "25" },
		],
		match: { ...noMatch, type: "major" },
		move_stop_to_entry: false,
		builtin: true,
		used_by_arms: 0,
		rules: ["Matches major coins."],
		created_at: "",
		updated_at: "",
		mode: "paper",
	},
	{
		id: "builtin-stablecoin",
		name: "Stablecoin",
		chain: null,
		kind: "smart",
		stop_loss_pct: "0.5",
		trailing_pct: null,
		take_profit_pct: null,
		targets: [],
		match: { ...noMatch, type: "stablecoin" },
		move_stop_to_entry: false,
		builtin: true,
		used_by_arms: 0,
		rules: ["Matches stablecoins.", "Depeg guard: exit 0.5% below entry."],
		created_at: "",
		updated_at: "",
		mode: "paper",
	},
];

export interface ProfileTags {
	type?: string | null;
	age?: string | null;
	liquidity?: string | null;
	risk?: string | null;
}

function matchesTags(profile: ProtectionProfile, chain: string, tags: ProfileTags): boolean {
	const match = profile.match;
	if (match.chain !== null && match.chain !== chain) return false;
	if (match.type !== null && match.type !== tags.type) return false;
	if (match.ages.length > 0 && (!tags.age || !match.ages.includes(tags.age))) return false;
	if (match.liquidity !== null && match.liquidity !== tags.liquidity) return false;
	if (match.risk !== null && match.risk !== tags.risk) return false;
	return true;
}

/** The smart pick, then the person's choice, as the API resolves them. */
export function selectFixtureProfile(
	profiles: ProtectionProfile[],
	chain: string,
	tags: ProfileTags = {},
	profileId?: string | null,
): ProtectionSelection {
	// Match order is not display order: a specific smart profile wins over the
	// condition-less fallback wherever it sits in the served list.
	const smartMatches = profiles.filter(
		(profile) => profile.kind === "smart" && matchesTags(profile, chain, tags),
	);
	const hasMatch = (profile: ProtectionProfile) =>
		profile.match.chain !== null ||
		profile.match.type !== null ||
		profile.match.ages.length > 0 ||
		profile.match.liquidity !== null ||
		profile.match.risk !== null;
	const smart = smartMatches.find(hasMatch) ?? smartMatches[0] ?? null;
	if (profileId) {
		const chosen = profiles.find((profile) => profile.id === profileId);
		if (chosen) return { chain, profile: chosen, smart, source: "choice" };
	}
	const perChain = profiles.filter((profile) => profile.chain === chain);
	if (perChain.length > 0) return { chain, profile: perChain[0]!, smart, source: "chain" };
	if (smart) return { chain, profile: smart, smart, source: "smart" };
	const global = profiles.find((profile) => profile.chain === null);
	if (global) return { chain, profile: global, smart, source: "default" };
	return { chain, profile: null, smart, source: null };
}

export async function getProtectionArms(): Promise<ProtectionResult<ProtectionArm[]>> {
	return capture(async () => {
		if (webMode() === "fixture") {
			return [...readFixtureArms()];
		}
		const rows = await request<ProtectionArm[]>("/protection/arms");
		return rows.map(normalizeArm);
	});
}

export async function getProtectionProfiles(): Promise<ProtectionResult<ProtectionProfile[]>> {
	return capture(async () => {
		if (webMode() === "fixture") {
			// Session writes shadow the default fixture list by id, so an edited
			// default profile shows once, with its saved values.
			const byId = new Map<string, ProtectionProfile>();
			for (const profile of [
				...fixtureBuiltinProfiles,
				...fixtureProtectionProfiles,
				...readFixtureProfiles(),
			]) {
				byId.set(profile.id, profile);
			}
			return [...byId.values()].map((profile) => ({
				...profile,
				rules: [...profile.rules],
				targets: profile.targets.map((target) => ({ ...target })),
				match: { ...profile.match, ages: [...profile.match.ages] },
			}));
		}
		return request<ProtectionProfile[]>("/protection/profiles");
	});
}

/**
 * The profile that applies to one coin, the smart pick beside it and why.
 *
 * The tags are the auto profile's own; ``profileId`` is the person's choice and
 * wins over the smart pick. The server decides the precedence.
 */
export async function getProtectionSelection(
	chain: string,
	tags: ProfileTags = {},
	profileId?: string | null,
): Promise<ProtectionResult<ProtectionSelection>> {
	return capture(async () => {
		if (webMode() === "fixture") {
			const profiles = [...fixtureBuiltinProfiles, ...fixtureProtectionProfiles];
			return selectFixtureProfile(profiles, chain, tags, profileId);
		}
		const query = new URLSearchParams({ chain });
		if (tags.type) query.set("type", tags.type);
		if (tags.age) query.set("age", tags.age);
		if (tags.liquidity) query.set("liquidity", tags.liquidity);
		if (tags.risk) query.set("risk", tags.risk);
		if (profileId) query.set("profile_id", profileId);
		return request<ProtectionSelection>(`/protection/profiles/effective?${query.toString()}`);
	});
}

export interface ProtectionProfileInput {
	name: string;
	chain: string | null;
	kind: ProfileKind;
	params: Record<string, unknown>;
	rules: string[];
}

/** Create one exit profile. The server validates every field; nothing is armed here. */
export async function createProtectionProfile(
	input: ProtectionProfileInput,
	mode: PaperApiMode = webMode(),
): Promise<ProtectionProfile> {
	if (mode === "fixture") {
		const params = input.params;
		const rawTargets = Array.isArray(params.targets) ? params.targets : [];
		const targets = rawTargets.map((raw) => {
			const target = raw as { gain_pct?: unknown; size_pct?: unknown };
			return { gain_pct: String(target.gain_pct), size_pct: String(target.size_pct) };
		});
		const match = (params.match ?? {}) as Partial<ProtectionProfileMatch>;
		const text = (value: unknown) => (value == null ? null : String(value));
		const profile: ProtectionProfile = {
			id: `profile-${Date.now().toString(36)}`,
			name: input.name,
			chain: input.chain,
			kind: input.kind,
			stop_loss_pct: text(params.stop_loss_pct),
			trailing_pct: text(params.trailing_pct),
			take_profit_pct: text(params.take_profit_pct),
			targets,
			match: {
				chain: match.chain ?? null,
				type: match.type ?? null,
				ages: match.ages ?? [],
				liquidity: match.liquidity ?? null,
				risk: match.risk ?? null,
			},
			move_stop_to_entry: params.move_stop_to_entry === true,
			builtin: false,
			used_by_arms: 0,
			rules: [...input.rules],
			created_at: now(),
			updated_at: now(),
			mode: "paper",
		};
		writeFixtureProfiles([profile, ...readFixtureProfiles()]);
		return profile;
	}
	return request<ProtectionProfile>("/protection/profiles", {
		method: "POST",
		body: JSON.stringify(input),
	});
}

export async function getEffectiveProfile(
	chain: string,
): Promise<ProtectionResult<ProtectionProfile | null>> {
	return capture(async () => {
		if (webMode() === "fixture") {
			const perChain = fixtureProtectionProfiles.find((p) => p.chain === chain);
			if (perChain) return { ...perChain, rules: [...perChain.rules] };
			const global = fixtureProtectionProfiles.find((p) => p.chain === null);
			return global ? { ...global, rules: [...global.rules] } : null;
		}
		const body = await request<{ chain: string; profile: ProtectionProfile | null }>(
			`/protection/profiles/effective?chain=${encodeURIComponent(chain)}`,
		);
		return body.profile;
	});
}

export interface ProfileDraftPayload {
	name: string;
	chain: string | null;
	kind: ProfileKind;
	params: Record<string, unknown>;
	rules: string[];
}

export type ProfileDraftStatus = "pending" | "saved" | "approved" | "rejected";

/** One exit-profile proposal and the one decision recorded on it. A draft is not a profile. */
export interface ProfileDraft {
	id: string;
	request: string;
	payload: ProfileDraftPayload;
	status: ProfileDraftStatus;
	source: "agent" | "person";
	profile_id: string | null;
	decided_by_kind: string | null;
	decided_by_id: string | null;
	decided_at: string | null;
	reason: string | null;
	created_at: string;
	updated_at: string;
}

/** Whether Auto may save an agent's draft without a person. Ask is the default. */
export type ExitProfilePolicy = "ask" | "allow";

const DRAFT_STORE_KEY = "ezchain-fixture-profile-drafts";
const POLICY_STORE_KEY = "ezchain-fixture-exit-profile-policy";

/** The one pending agent draft fixture mode starts from, so the card is testable. */
export const fixtureProfileDrafts: ProfileDraft[] = [
	{
		id: "draft-agent-young-solana",
		request: "make a profile for young Solana coins",
		payload: {
			name: "Young Solana coins",
			chain: "solana",
			kind: "smart",
			params: {
				stop_loss_pct: "20",
				take_profit_pct: "25",
				targets: [
					{ gain_pct: "40", size_pct: "50" },
					{ gain_pct: "120", size_pct: "30" },
					{ gain_pct: "300", size_pct: "20" },
				],
				trailing_pct: "12",
				move_stop_to_entry: true,
				match: { type: "meme", ages: ["young"], liquidity: "locked", risk: "high" },
			},
			rules: ["Matches Solana meme coins younger than a day."],
		},
		status: "pending",
		source: "agent",
		profile_id: null,
		decided_by_kind: null,
		decided_by_id: null,
		decided_at: null,
		reason: null,
		created_at: "2026-12-07T18:00:00Z",
		updated_at: "2026-12-07T18:00:00Z",
	},
];

export function readFixtureDrafts(): ProfileDraft[] {
	if (typeof window === "undefined") return fixtureProfileDrafts;
	try {
		const raw = window.sessionStorage.getItem(DRAFT_STORE_KEY);
		if (!raw) return fixtureProfileDrafts;
		const parsed = JSON.parse(raw) as ProfileDraft[];
		return Array.isArray(parsed) ? parsed : fixtureProfileDrafts;
	} catch {
		return fixtureProfileDrafts;
	}
}

export function writeFixtureDrafts(drafts: ProfileDraft[]) {
	if (typeof window === "undefined") return;
	try {
		window.sessionStorage.setItem(DRAFT_STORE_KEY, JSON.stringify(drafts));
	} catch {
		// Storage is best-effort; the card still shows the decision it made.
	}
}

export function readFixturePolicy(): ExitProfilePolicy {
	if (typeof window === "undefined") return "ask";
	try {
		return window.sessionStorage.getItem(POLICY_STORE_KEY) === "allow" ? "allow" : "ask";
	} catch {
		return "ask";
	}
}

export function writeFixturePolicy(policy: ExitProfilePolicy) {
	if (typeof window === "undefined") return;
	try {
		window.sessionStorage.setItem(POLICY_STORE_KEY, policy);
	} catch {
		// Storage is best-effort.
	}
}

export async function getProfileDrafts(): Promise<ProtectionResult<ProfileDraft[]>> {
	return capture(async () => {
		if (webMode() === "fixture") return readFixtureDrafts().map((draft) => ({ ...draft }));
		return request<ProfileDraft[]>("/protection/profile-drafts");
	});
}

export async function approveProfileDraft(
	id: string,
	mode: PaperApiMode = webMode(),
): Promise<ProfileDraft> {
	if (mode === "fixture") {
		const drafts = readFixtureDrafts();
		const found = drafts.find((draft) => draft.id === id);
		if (!found) throw new ProtectionApiError("PROFILE_DRAFT_NOT_FOUND", "unknown profile draft", 404);
		if (found.status !== "pending") {
			throw new ProtectionApiError("PROFILE_DRAFT_NOT_PENDING", "this draft was already decided", 409);
		}
		const profileId = `profile-${Date.now().toString(36)}`;
		// Approving saves the profile, exactly as the API does: it joins the
		// profile store so the table shows it, not only the draft's claim.
		const params = found.payload.params ?? {};
		const text = (value: unknown) => (value == null ? null : String(value));
		const rawTargets = Array.isArray(params.targets) ? params.targets : [];
		const match = (params.match ?? {}) as Partial<ProtectionProfileMatch>;
		const profile: ProtectionProfile = {
			id: profileId,
			name: found.payload.name,
			chain: found.payload.chain,
			kind: found.payload.kind,
			stop_loss_pct: text(params.stop_loss_pct),
			trailing_pct: text(params.trailing_pct),
			take_profit_pct: text(params.take_profit_pct),
			targets: rawTargets.map((raw) => {
				const target = raw as { gain_pct?: unknown; size_pct?: unknown };
				return { gain_pct: String(target.gain_pct), size_pct: String(target.size_pct) };
			}),
			match: {
				chain: match.chain ?? null,
				type: match.type ?? null,
				ages: match.ages ?? [],
				liquidity: match.liquidity ?? null,
				risk: match.risk ?? null,
			},
			move_stop_to_entry: params.move_stop_to_entry === true,
			builtin: false,
			used_by_arms: 0,
			rules: [...(found.payload.rules ?? [])],
			created_at: now(),
			updated_at: now(),
			mode: "paper",
		};
		writeFixtureProfiles([profile, ...readFixtureProfiles()]);
		const decided: ProfileDraft = {
			...found,
			status: "approved",
			profile_id: profileId,
			decided_by_kind: "human",
			decided_at: now(),
			updated_at: now(),
		};
		writeFixtureDrafts(drafts.map((draft) => (draft.id === id ? decided : draft)));
		return decided;
	}
	return request<ProfileDraft>(`/protection/profile-drafts/${encodeURIComponent(id)}/approve`, {
		method: "POST",
		body: "{}",
	});
}

export async function rejectProfileDraft(
	id: string,
	reason?: string,
	mode: PaperApiMode = webMode(),
): Promise<ProfileDraft> {
	if (mode === "fixture") {
		const drafts = readFixtureDrafts();
		const found = drafts.find((draft) => draft.id === id);
		if (!found) throw new ProtectionApiError("PROFILE_DRAFT_NOT_FOUND", "unknown profile draft", 404);
		if (found.status !== "pending") {
			throw new ProtectionApiError("PROFILE_DRAFT_NOT_PENDING", "this draft was already decided", 409);
		}
		const decided: ProfileDraft = {
			...found,
			status: "rejected",
			reason: reason ?? null,
			decided_by_kind: "human",
			decided_at: now(),
			updated_at: now(),
		};
		writeFixtureDrafts(drafts.map((draft) => (draft.id === id ? decided : draft)));
		return decided;
	}
	return request<ProfileDraft>(`/protection/profile-drafts/${encodeURIComponent(id)}/reject`, {
		method: "POST",
		body: JSON.stringify({ reason: reason ?? null }),
	});
}

export async function getExitProfilePolicy(): Promise<ProtectionResult<ExitProfilePolicy>> {
	return capture(async () => {
		if (webMode() === "fixture") return readFixturePolicy();
		const body = await request<{ policy: ExitProfilePolicy }>("/protection/profile-drafts/policy");
		return body.policy;
	});
}

export async function setExitProfilePolicy(
	policy: ExitProfilePolicy,
	mode: PaperApiMode = webMode(),
): Promise<ExitProfilePolicy> {
	if (mode === "fixture") {
		writeFixturePolicy(policy);
		return policy;
	}
	const body = await request<{ policy: ExitProfilePolicy }>("/protection/profile-drafts/policy", {
		method: "PUT",
		body: JSON.stringify({ policy }),
	});
	return body.policy;
}

export interface ProtectionProfilePatch {
	name?: string;
	chain?: string | null;
	kind?: ProfileKind;
	params?: Record<string, unknown>;
	rules?: string[];
}

/**
 * Replace the named fields of one saved profile; the server validates the whole row.
 * Fixture mode merges params into the stored profile exactly as the API does, over
 * the full fixture pool (defaults included), and writes the result to the session
 * store so the table shows the saved values, never stale ones.
 */
export async function updateProtectionProfile(
	id: string,
	patch: ProtectionProfilePatch,
	mode: PaperApiMode = webMode(),
): Promise<ProtectionProfile> {
	if (mode === "fixture") {
		const byId = new Map<string, ProtectionProfile>();
		for (const profile of [...fixtureProtectionProfiles, ...readFixtureProfiles()]) {
			byId.set(profile.id, profile);
		}
		const found = byId.get(id);
		if (!found) throw new ProtectionApiError("PROFILE_NOT_FOUND", "unknown profile", 404);
		const text = (value: unknown) => (value == null ? null : String(value));
		const merged: Record<string, unknown> = {};
		if (found.stop_loss_pct !== null) merged.stop_loss_pct = found.stop_loss_pct;
		if (found.trailing_pct !== null) merged.trailing_pct = found.trailing_pct;
		if (found.take_profit_pct !== null) merged.take_profit_pct = found.take_profit_pct;
		if (found.targets.length > 0) merged.targets = found.targets;
		if (
			found.match.chain !== null ||
			found.match.type !== null ||
			found.match.ages.length > 0 ||
			found.match.liquidity !== null ||
			found.match.risk !== null
		) {
			merged.match = found.match;
		}
		if (found.move_stop_to_entry) merged.move_stop_to_entry = true;
		if (patch.params) Object.assign(merged, patch.params);
		const rawTargets = Array.isArray(merged.targets) ? merged.targets : [];
		const match = (merged.match ?? {}) as Partial<ProtectionProfileMatch>;
		const updated: ProtectionProfile = {
			...found,
			name: patch.name ?? found.name,
			chain: patch.chain === undefined ? found.chain : patch.chain,
			kind: patch.kind ?? found.kind,
			stop_loss_pct: text(merged.stop_loss_pct),
			trailing_pct: text(merged.trailing_pct),
			take_profit_pct: text(merged.take_profit_pct),
			targets: rawTargets.map((raw) => {
				const target = raw as { gain_pct?: unknown; size_pct?: unknown };
				return { gain_pct: String(target.gain_pct), size_pct: String(target.size_pct) };
			}),
			match: {
				chain: match.chain ?? null,
				type: match.type ?? null,
				ages: match.ages ?? [],
				liquidity: match.liquidity ?? null,
				risk: match.risk ?? null,
			},
			move_stop_to_entry: merged.move_stop_to_entry === true,
			rules: patch.rules ? [...patch.rules] : [...found.rules],
			updated_at: now(),
		};
		writeFixtureProfiles([
			updated,
			...readFixtureProfiles().filter((profile) => profile.id !== id),
		]);
		return updated;
	}
	return request<ProtectionProfile>(`/protection/profiles/${encodeURIComponent(id)}`, {
		method: "PATCH",
		body: JSON.stringify(patch),
	});
}

// The keys the server's validate_arm accepts per kind. Fixture mode refuses
// the same unknown keys, so a payload the browser accepts here is a payload
// the server accepts there (#870).
const ARM_PARAM_KEYS: Record<ProtectionKind, string[]> = {
	stop_loss: ["price_usd", "loss_pct", "sell_fraction"],
	trailing_stop: ["trailing_pct", "trailing_price_usd", "activation_price_usd", "sell_fraction"],
	take_profit: ["levels", "price_usd", "gain_pct", "sell_fraction"],
};

function assertKnownArmParams(kind: ProtectionKind, params: Record<string, unknown>): void {
	const unknown = Object.keys(params).filter((key) => !ARM_PARAM_KEYS[kind].includes(key));
	if (unknown.length > 0) {
		throw new ProtectionApiError(
			"PROTECTION_PARAM_UNKNOWN",
			`unknown parameter(s): ${unknown.sort().join(", ")}`,
			422,
		);
	}
	const levels = params.levels;
	if (Array.isArray(levels)) {
		for (const level of levels) {
			if (typeof level !== "object" || level === null) continue;
			const levelUnknown = Object.keys(level).filter(
				(key) => !["price_usd", "gain_pct", "fraction"].includes(key),
			);
			if (levelUnknown.length > 0) {
				throw new ProtectionApiError(
					"PROTECTION_PARAM_UNKNOWN",
					`unknown parameter(s): ${levelUnknown.sort().join(", ")}`,
					422,
				);
			}
		}
	}
}

export interface ProtectionArmSetInput {
	chain: string;
	token_address: string;
	token_symbol: string;
	/** The one whole-set writer the server accepts; only its own sets are replaced. */
	source: "trade_screen";
	profile_id?: string | null;
	/** Every armed exit on the position with the params the panel read. A save
	 * whose baseline changed (the engine raised a stop in place, another save
	 * landed) is refused instead of replacing an exit the person cannot see. */
	expected_armed: { id: string; params: Record<string, unknown> }[];
	arms: { kind: ProtectionKind; params: Record<string, unknown>; expires_at?: string | null }[];
}

export interface ProtectionArmSetResult {
	arms: ProtectionArm[];
	replaced_arm_ids: string[];
	untouched_arm_ids: string[];
}

function paramsSignature(params: Record<string, unknown>): string {
	const canonical = (value: unknown): unknown => {
		if (Array.isArray(value)) return value.map(canonical);
		if (value !== null && typeof value === "object") {
			return Object.fromEntries(
				Object.entries(value as Record<string, unknown>)
					.sort(([left], [right]) => left.localeCompare(right))
					.map(([key, inner]) => [key, canonical(inner)]),
			);
		}
		return value;
	};
	return JSON.stringify(canonical(params));
}

export async function createProtectionArmSet(
	input: ProtectionArmSetInput,
	mode: PaperApiMode = webMode(),
): Promise<ProtectionArmSetResult> {
	if (mode === "fixture") {
		// Validate the whole set before touching the store: a refused arm
		// keeps the previous set armed, exactly like the server (#870).
		for (const arm of input.arms) assertKnownArmParams(arm.kind, arm.params);
		const existing = readFixtureArms();
		const isSamePosition = (arm: ProtectionArm) =>
			arm.chain === input.chain && arm.token_address === input.token_address;
		const armedNow = existing.filter((arm) => isSamePosition(arm) && arm.status === "armed");
		// Same guard as the server: the armed set must be the one the panel read,
		// params included, or this save would replace an exit nobody has seen.
		const expected = new Map(
			input.expected_armed.map((arm) => [arm.id, paramsSignature(arm.params)]),
		);
		const current = new Map(
			armedNow.map((arm) => [arm.id, paramsSignature(arm.params as Record<string, unknown>)]),
		);
		const unchanged =
			expected.size === current.size &&
			[...current].every(([id, signature]) => expected.get(id) === signature);
		if (!unchanged) {
			throw new ProtectionApiError(
				"PROTECTION_CONFLICT",
				"the armed stop for this position changed since you opened the panel; reopen it",
				409,
			);
		}
		const blocked = armedNow.find(
			(arm) =>
				arm.origin !== input.source && input.arms.some((next) => next.kind === arm.kind),
		);
		if (blocked) {
			throw new ProtectionApiError(
				"ARM_ALREADY_ARMED",
				`a ${blocked.kind.replaceAll("_", " ")} is already armed for this position; cancel it before saving`,
				409,
			);
		}
		// The server refuses a stop below the armed one (#877 review). Mirror it so
		// fixture mode cannot arm a wider stop the API would refuse.
		const armedStop = armedNow.find(
			(arm) => arm.kind === "stop_loss" && arm.params.price_usd !== undefined,
		);
		const incomingStop = input.arms.find((arm) => arm.kind === "stop_loss");
		const armedPrice = Number(armedStop?.params.price_usd);
		const incomingPrice = Number(incomingStop?.params.price_usd);
		if (
			armedStop !== undefined &&
			incomingStop !== undefined &&
			Number.isFinite(armedPrice) &&
			Number.isFinite(incomingPrice) &&
			incomingPrice < armedPrice
		) {
			throw new ProtectionApiError(
				"ARM_BELOW_ARMED_STOP",
				`a stop loss is already armed for this position at ${armedStop.params.price_usd}; cancel that arm before saving a lower stop`,
				409,
			);
		}
		const replaced = armedNow.filter((arm) => arm.origin === input.source);
		const untouchedIds = armedNow
			.filter((arm) => arm.origin !== input.source)
			.map((arm) => arm.id);
		const stamp = now();
		const stampMs = Date.now().toString(36);
		const created: ProtectionArm[] = input.arms.map((arm, index) => ({
			id: `arm-${stampMs}-${index}`,
			chain: input.chain,
			token_address: input.token_address,
			token_symbol: input.token_symbol,
			kind: arm.kind,
			status: "armed" as const,
			params: { ...arm.params },
			peak_usd: null,
			triggered_levels: [],
			triggered_at: null,
			order_id: null,
			expires_at: arm.expires_at ?? null,
			profile_id: input.profile_id ?? null,
			origin: input.source,
			version: 1,
			created_at: stamp,
			updated_at: stamp,
			mode: "paper" as const,
		}));
		const replacedIds = new Set(replaced.map((arm) => arm.id));
		const next = [
			...created,
			...existing.map((arm) =>
				replacedIds.has(arm.id)
					? { ...arm, status: "cancelled" as const, version: arm.version + 1, updated_at: stamp }
					: arm,
			),
		];
		writeFixtureArms(next);
		return {
			arms: created,
			replaced_arm_ids: replaced.map((arm) => arm.id),
			untouched_arm_ids: untouchedIds,
		};
	}
	const body = await request<{
		arms: ProtectionArm[];
		replaced_arm_ids: string[];
		untouched_arm_ids: string[];
	}>("/protection/arms/set", {
		method: "POST",
		body: JSON.stringify(input),
	});
	return {
		arms: body.arms.map(normalizeArm),
		replaced_arm_ids: body.replaced_arm_ids ?? [],
		untouched_arm_ids: body.untouched_arm_ids ?? [],
	};
}

export async function createProtectionArm(
	input: ProtectionArmInput,
	mode: PaperApiMode = webMode(),
): Promise<ProtectionArm> {
	if (mode === "fixture") {
		assertKnownArmParams(input.kind, input.params);
		const arm: ProtectionArm = {
			id: `arm-${Date.now().toString(36)}`,
			chain: input.chain,
			token_address: input.token_address,
			token_symbol: input.token_symbol,
			kind: input.kind,
			status: "armed",
			params: { ...input.params },
			peak_usd: null,
			triggered_levels: [],
			triggered_at: null,
			order_id: null,
			expires_at: input.expires_at ?? null,
			profile_id: input.profile_id ?? null,
			version: 1,
			created_at: now(),
			updated_at: now(),
			mode: "paper",
		};
		const arms = [arm, ...readFixtureArms()];
		writeFixtureArms(arms);
		return arm;
	}
	return normalizeArm(await request<ProtectionArm>("/protection/arms", {
		method: "POST",
		body: JSON.stringify(input),
	}));
}

export async function patchProtectionArm(
	id: string,
	patch: ProtectionArmPatch,
	mode: PaperApiMode = webMode(),
): Promise<ProtectionArm> {
	if (mode === "fixture") {
		const arms = readFixtureArms();
		const found = arms.find((arm) => arm.id === id);
		if (!found) throw new ProtectionApiError("ARM_NOT_FOUND", "protection arm not found", 404);
		assertKnownArmParams(found.kind, patch.params);
		if (patch.expected_version !== undefined && patch.expected_version !== found.version) {
			throw new ProtectionApiError(
				"PROTECTION_CONFLICT",
				"protection arm version mismatch",
				409,
			);
		}
		const updated = {
			...found,
			params: { ...patch.params },
			version: found.version + 1,
			updated_at: now(),
		};
		writeFixtureArms(arms.map((arm) => (arm.id === id ? updated : arm)));
		return updated;
	}
	return normalizeArm(await request<ProtectionArm>(`/protection/arms/${id}`, {
		method: "PATCH",
		body: JSON.stringify(patch),
	}));
}

export async function cancelProtectionArm(id: string, mode: PaperApiMode = webMode()): Promise<ProtectionArm> {
	if (mode === "fixture") {
		const arms = readFixtureArms();
		const found = arms.find((arm) => arm.id === id);
		if (!found) throw new ProtectionApiError("ARM_NOT_FOUND", "protection arm not found", 404);
		const updated = {
			...found,
			status: "cancelled" as const,
			version: found.version + 1,
			updated_at: now(),
		};
		writeFixtureArms(arms.map((arm) => (arm.id === id ? updated : arm)));
		return updated;
	}
	return normalizeArm(await request<ProtectionArm>(`/protection/arms/${id}/cancel`, {
		method: "POST",
		body: JSON.stringify({}),
	}));
}

function normalizeArm(row: ProtectionArm): ProtectionArm {
	return {
		...row,
		params: row.params ?? {},
		triggered_levels: row.triggered_levels ?? [],
		version: typeof row.version === "number" ? row.version : 1,
	};
}

export function armLabel(kind: ProtectionKind): string {
	if (kind === "stop_loss") return "stop-loss";
	if (kind === "trailing_stop") return "trailing stop";
	return "take-profit";
}

export function armSummary(arm: ProtectionArm): string {
	const p = arm.params as Record<string, unknown>;
	const price = typeof p.price_usd === "string" ? p.price_usd : null;
	if (price) return price;
	const loss = p.loss_pct ?? p.trailing_pct ?? p.gain_pct;
	if (typeof loss === "string" || typeof loss === "number") return `${loss}%`;
	return "—";
}
