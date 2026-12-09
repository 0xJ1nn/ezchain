// SPDX-License-Identifier: AGPL-3.0-or-later
// The agent read surface's typed shapes, as the API returns them.
//
// These are view types: every money or percentage field is a decimal string the
// server produced, and the UI only formats it. A field the API may add later is
// allowed through rather than dropped, so a newer server never breaks a page.

export type AgentViewState =
	| "idle"
	| "streaming"
	| "approval"
	| "error"
	| "budget"
	| "unavailable"
	| "blocked";

export interface AgentRiskReason {
	code: string;
	message: string;
	[key: string]: unknown;
}

export interface AgentIntent {
	chain: string;
	token_address: string;
	side: string;
	amount_usd: string;
	idempotency_key: string;
	strategy_id?: string | null;
	quantity?: string | null;
	reduce_only?: boolean;
	risk_profile?: string | null;
	/** A limit order's price as sent; absent or null is a market order. */
	limit_price?: string | null;
	/** The stored stop as a percent string; shown only when the server sent one. */
	stop_loss_pct?: string | null;
	/** Shown only when the server sends a symbol for the token. */
	symbol?: string;
	[key: string]: unknown;
}

export interface AgentDecision {
	stage?: string | null;
	allowed?: boolean | null;
	reasons?: AgentRiskReason[];
	warnings?: AgentRiskReason[];
	[key: string]: unknown;
}

export interface AgentActor {
	kind: string;
	id?: string | null;
}

export interface AgentApproval {
	id: string;
	order_id: string;
	status:
		| "pending"
		| "approved"
		| "rejected"
		| "expired"
		| "superseded"
		| "executed"
		| "failed";
	next_action: "approve_or_reject" | "execute" | "none";
	intent: AgentIntent;
	risk_decision: AgentDecision;
	execution_reason?: string | null;
	decided_by?: AgentActor | null;
	decision_note?: string | null;
	created_at: string;
	expires_at?: string | null;
	decided_at?: string | null;
	executed_at?: string | null;
	mode: string;
}

export interface AgentPermission {
	user_id: string;
	mode: "ask" | "auto" | "read_only";
	max_order_usd?: string;
	modes?: string[];
	actions?: Record<string, unknown>;
	as_of?: string;
	[key: string]: unknown;
}

export interface AgentModel {
	id: string;
	label?: string;
	provider?: string;
	keyless?: boolean;
	available?: boolean;
	has_key?: boolean;
	cost_tier?: string;
	[key: string]: unknown;
}

export interface AgentModels {
	models: AgentModel[];
}

export interface AgentKey {
	id: string;
	subject: string;
	label?: string | null;
	scopes: string[];
	owner?: string | null;
	allowed_resources?: string[];
	max_notional_usd?: string | null;
	write_rate_limit_per_minute?: number | null;
	created_at?: string | null;
	last_used_at?: string | null;
	expires_at?: string | null;
	revoked_at?: string | null;
}

export interface AgentCreatedKey extends AgentKey {
	token: string;
	warning: string;
}

export interface AgentKillSwitch {
	active: boolean;
	reason: string | null;
	updated_at: string | null;
	scope: "global";
	scopes: Array<"global" | "strategy">;
}

/** The one bounded snapshot the agent read surface returns. */
export interface AgentStateDoc {
	as_of: string;
	mode: {
		execution: string;
		live_available?: boolean;
		live_blocked_reason?: string | null;
		data?: string;
		[key: string]: unknown;
	};
	kill_switch: AgentKillSwitch;
	risk: Record<string, unknown>;
	account: Record<string, unknown>;
	[key: string]: unknown;
}

export interface AgentBucket {
	agent_id: string;
	cap_usd: string | null;
	deployed_usd: string;
	available_usd: string | null;
	capped: boolean;
	owner?: string | null;
	updated_at?: string | null;
	updated_by?: { kind: string; id?: string | null } | null;
	mode: string;
}

export interface AgentBuckets {
	mode: string;
	as_of: string;
	buckets: AgentBucket[];
}

export interface AgentAutomation {
	user_id: string;
	tier: "manual" | "full_auto" | string;
	tiers: string[];
	updated_at?: string | null;
	updated_by?: { kind: string; id?: string | null } | null;
	disclosure?: Record<string, unknown>;
	agent_orders?: string;
	[key: string]: unknown;
}

/** The panel's server snapshot: what the shell can read before the first paint. */
export interface AgentPanelSnapshot {
	approvals: AgentApproval[];
	permission: AgentPermission | null;
	killSwitch: AgentKillSwitch | null;
	killSwitchError: string | null;
	unavailable: string | null;
}

/** The declared agent surface: who is calling, the modes, and every tool by scope. */
export interface AgentCapabilities {
	principal: { subject: string; scopes: string[]; legacy: boolean } | null;
	mode: { execution?: string; data?: string; [key: string]: unknown };
	auth: {
		reads: string;
		writes: string;
		scopes: string[];
		keys_endpoint: string;
		mcp_write_default: string;
	};
	tools: { read: string[]; write: string[] };
	plugins: unknown[];
	mcp: Record<string, unknown>;
	as_of: string;
}

/** Provider credential metadata. The fingerprint stands in for a key that never comes back. */
export interface ProviderKey {
	id: string;
	provider: string;
	label?: string | null;
	fingerprint: string;
	workspace_id?: string;
	created_at?: string | null;
	last_used_at?: string | null;
	revoked_at?: string | null;
	[key: string]: unknown;
}
