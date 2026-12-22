// SPDX-License-Identifier: AGPL-3.0-or-later
// Deterministic agent data for fixture mode and browser tests.
//
// Every value is a display string shaped like the API's, with fixture ids that
// can never be mistaken for a real order or key. Nothing here is generated at
// runtime, so a test can pin it.

import type {
	AgentApproval,
	AgentAutomation,
	AgentBuckets,
	AgentCapabilities,
	AgentKey,
	AgentModels,
	AgentPermission,
	AgentStateDoc,
	ProviderKey,
} from "./agent-types";
import type { TraceEnvelope } from "./agent-state";

const AT = "2026-12-07T09:41:00+00:00";

export function fixtureAgentApprovals(): AgentApproval[] {
	// A pending fixture approval expires ten minutes after it is read, so the
	// shared card's countdown never starts already expired on the wall clock.
	const soon = () => new Date(Date.now() + 10 * 60_000).toISOString();
	return [
		{
			id: "ap_fixture_0001",
			order_id: "po_fixture_0001",
			status: "pending",
			next_action: "approve_or_reject",
			intent: {
				chain: "ethereum",
				token_address: "0x00000000000000000000000000000000000000e0",
				side: "buy",
				amount_usd: "500.00",
				idempotency_key: "fixture-approval-0001",
				strategy_id: null,
				quantity: null,
				reduce_only: false,
				risk_profile: "balanced",
				limit_price: null,
				stop_loss_pct: "6",
			},
			risk_decision: {
				stage: "pre_trade",
				allowed: true,
				reasons: [],
				warnings: [
					{
						code: "RISK_WARN_CONCENTRATION",
						message: "ETH would be 6.2% of the book after this buy.",
					},
				],
			},
			execution_reason: null,
			decided_by: null,
			decision_note: null,
			created_at: AT,
			expires_at: soon(),
			decided_at: null,
			executed_at: null,
			mode: "paper",
		},
		{
			id: "ap_fixture_0002",
			order_id: "po_fixture_0002",
			status: "pending",
			next_action: "approve_or_reject",
			intent: {
				chain: "solana",
				token_address: "FixtureWif1111111111111111111111111111111111",
				side: "sell",
				amount_usd: "120.00",
				idempotency_key: "fixture-approval-0002",
				strategy_id: null,
				quantity: null,
				reduce_only: true,
				risk_profile: null,
				limit_price: null,
				stop_loss_pct: null,
			},
			risk_decision: {
				stage: "pre_trade",
				allowed: true,
				reasons: [],
				warnings: [],
			},
			execution_reason: null,
			decided_by: null,
			decision_note: null,
			created_at: "2026-12-07T09:38:00+00:00",
			expires_at: soon(),
			decided_at: null,
			executed_at: null,
			mode: "paper",
		},
		{
			id: "ap_fixture_0003",
			order_id: "po_fixture_0003",
			status: "executed",
			next_action: "none",
			intent: {
				chain: "solana",
				token_address: "FixtureJup1111111111111111111111111111111111",
				side: "buy",
				amount_usd: "120.00",
				idempotency_key: "fixture-approval-0003",
				strategy_id: null,
				quantity: null,
				reduce_only: false,
				risk_profile: null,
				limit_price: null,
				stop_loss_pct: null,
			},
			risk_decision: { stage: "pre_trade", allowed: true, reasons: [], warnings: [] },
			execution_reason: null,
			decided_by: { kind: "human", id: "operator" },
			decision_note: null,
			created_at: "2026-12-07T08:14:00+00:00",
			expires_at: null,
			decided_at: "2026-12-07T08:14:20+00:00",
			executed_at: "2026-12-07T08:14:21+00:00",
			mode: "paper",
		},
	];
}

export function fixtureAgentState(): AgentStateDoc {
	return {
		as_of: AT,
		mode: { execution: "paper", live_available: false, live_blocked_reason: null, data: "live" },
		kill_switch: {
			active: false,
			reason: null,
			updated_at: null,
			scope: "global",
			scopes: ["global", "strategy"],
		},
		risk: { max_order_usd: "250.00", daily_loss_limit_usd: "400.00" },
		account: { cash_usd: "10000.00", positions: 1 },
		strategies: [],
		plugins: [],
		reconciliation: { ok: true, totals: {}, failed_checks: [] },
	};
}

export function fixtureAgentPermission(): AgentPermission {
	return {
		user_id: "operator",
		mode: "ask",
		max_order_usd: "250.00",
		modes: ["ask", "auto", "read_only"],
		actions: { ask: "Every order waits for you", auto: "Small orders inside the limit go through", read_only: "The agent proposes, never writes" },
		as_of: AT,
	};
}

export function fixtureAgentModels(): AgentModels {
	return {
		models: [
			{
				id: "fixture-sonnet",
				label: "Sonnet (fixture)",
				provider: "anthropic",
				keyless: false,
				available: true,
				has_key: true,
				cost_tier: "standard",
			},
			{
				id: "fixture-local",
				label: "Local (fixture)",
				provider: "local",
				keyless: true,
				available: true,
				has_key: false,
				cost_tier: "free",
			},
		],
	};
}

export function fixtureAgentKeys(): AgentKey[] {
	return [
		{
			id: "key_fixture_read01",
			subject: "agent:research",
			label: "research",
			scopes: ["read"],
			owner: "operator",
			allowed_resources: [],
			max_notional_usd: null,
			write_rate_limit_per_minute: null,
			created_at: "2026-12-01T10:00:00+00:00",
			last_used_at: AT,
			expires_at: "2027-01-01T10:00:00+00:00",
			revoked_at: null,
		},
		{
			id: "key_fixture_trade0",
			subject: "agent:executor",
			label: "executor",
			scopes: ["read", "trade"],
			owner: "operator",
			allowed_resources: ["strategy:*"],
			max_notional_usd: "250.00",
			write_rate_limit_per_minute: 30,
			created_at: "2026-12-01T10:05:00+00:00",
			last_used_at: null,
			expires_at: null,
			revoked_at: null,
		},
	];
}

export function fixtureAgentBuckets(): AgentBuckets {
	return {
		mode: "paper",
		as_of: AT,
		buckets: [
			{
				agent_id: "agent:executor",
				cap_usd: "2000.00",
				deployed_usd: "500.00",
				available_usd: "1500.00",
				capped: true,
				owner: "operator",
				updated_at: AT,
				updated_by: { kind: "human", id: "operator" },
				mode: "paper",
			},
		],
	};
}

export function fixtureAgentAutomation(): AgentAutomation {
	return {
		user_id: "operator",
		tier: "manual",
		tiers: ["manual", "full_auto"],
		updated_at: null,
		updated_by: null,
		disclosure: {},
		agent_orders: "wait_for_a_person",
	};
}

/**
 * A short recorded trace for the fixture session. It ends on a tool call, so
 * the panel paints the streaming state; `?agent_state=` can pin any other row of
 * the state table for a test without inventing an event kind.
 */
export function fixtureAgentTrace(): TraceEnvelope[] {
	return [
		{
			id: "0",
			session_id: "ses_fixture_0001",
			sequence: 0,
			kind: "session_start",
			at: AT,
			fields: { model_id: "fixture-sonnet" },
		},
		{
			id: "1",
			session_id: "ses_fixture_0001",
			sequence: 1,
			kind: "turn",
			at: "2026-12-07T09:41:04+00:00",
			fields: {
				index: 0,
				model_id: "fixture-sonnet",
				cost_usd: "0.04",
				latency_ms: 1200,
				has_answer: false,
			},
		},
		{
			id: "2",
			session_id: "ses_fixture_0001",
			sequence: 2,
			kind: "tool_call",
			at: "2026-12-07T09:41:05+00:00",
			fields: {
				call_id: "call_fixture_01",
				tool: "portfolio.summary",
				status: "ok",
				code: null,
				latency_ms: 212,
			},
		},
		{
			id: "3",
			session_id: "ses_fixture_0001",
			sequence: 3,
			kind: "budget_debit",
			at: "2026-12-07T09:41:06+00:00",
			fields: { turns: 1, tokens: 1830, cost_usd: "0.04" },
		},
	];
}

export const FIXTURE_AGENT_SESSION = "ses_fixture_0001";

export function fixtureAgentCapabilities(): AgentCapabilities {
	return {
		principal: { subject: "operator", scopes: ["read", "trade", "admin"], legacy: true },
		mode: { execution: "paper", live_available: false, live_blocked_reason: null, data: "live" },
		auth: {
			reads: "open",
			writes: "Authorization: Bearer <agent-key|EZCHAIN_API_TOKEN>",
			scopes: ["read", "trade", "admin"],
			keys_endpoint: "/api/v1/agent/keys",
			mcp_write_default: "read-only unless EZCHAIN_MCP_ALLOW_WRITES=1",
		},
		tools: {
			read: ["get_mode", "list_markets", "get_token", "list_approvals", "get_system_status"],
			write: ["place_paper_order", "arm_kill_switch", "disarm_kill_switch", "create_strategy"],
		},
		plugins: [],
		mcp: { transport: "stdio", command: "ezchain-mcp" },
		as_of: AT,
	};
}

export function fixtureProviderKeys(): ProviderKey[] {
	return [
		{
			id: "pkey_fixture_0001",
			provider: "jupiter",
			label: "desk",
			fingerprint: "0123456789abcdef0123456789abcdef",
			workspace_id: "default",
			created_at: "2026-12-01T10:00:00+00:00",
			last_used_at: AT,
			revoked_at: null,
		},
	];
}
