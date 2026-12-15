// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { ApprovalCard } from "@/components/agent/approval-card";
import {
	approveProfileDraft,
	rejectProfileDraft,
	type PaperApiMode,
	type ProfileDraft,
} from "@/lib/protection-api";

interface DraftParams {
	stop_loss_pct?: string;
	take_profit_pct?: string;
	trailing_pct?: string;
	move_stop_to_entry?: boolean;
	targets?: { gain_pct: string; size_pct: string }[];
	match?: {
		type?: string | null;
		ages?: string[];
		chain?: string | null;
		liquidity?: string | null;
		risk?: string | null;
	};
}

function facts(draft: ProfileDraft): { label: string; value: string }[] {
	const payload = draft.payload;
	const params = (payload.params ?? {}) as DraftParams;
	const match = params.match ?? {};
	// Every stored value: a person must see exactly what they approve, including
	// the kind, a single take-profit threshold, and every match rule.
	const matches = [
		payload.chain ?? "any chain",
		match.chain && match.chain !== payload.chain ? match.chain : null,
		match.type,
		match.ages && match.ages.length > 0 ? match.ages.join(" / ") : null,
		match.liquidity,
		match.risk,
	]
		.filter(Boolean)
		.join(" · ");
	const targets = (params.targets ?? [])
		.map((target) => `+${target.gain_pct}% sells ${target.size_pct}%`)
		.join(", ");
	return [
		{ label: "Name: ", value: payload.name },
		{ label: "Kind: ", value: payload.kind },
		{ label: "Matches: ", value: matches },
		{ label: "Stop: ", value: `${params.stop_loss_pct ?? "off"}%` },
		{ label: "Take profit: ", value: `${params.take_profit_pct ?? "off"}%` },
		{ label: "Targets: ", value: targets || "none" },
		{ label: "Trailing: ", value: `${params.trailing_pct ?? "off"}%` },
		{
			label: "Move stop to entry: ",
			value: params.move_stop_to_entry ? "yes" : "no",
		},
	];
}

/**
 * One agent draft as the approval card: every value, then one held decision.
 * Approving is what creates the profile; rejecting with a reason rejects it.
 */
export function DraftApproval({
	draft,
	mode,
}: {
	draft: ProfileDraft;
	mode: PaperApiMode;
}) {
	const router = useRouter();
	const [notice, setNotice] = useState<{ tone: "ok" | "err"; text: string } | null>(null);

	async function approve() {
		try {
			const row = await approveProfileDraft(draft.id, mode);
			setNotice({ tone: "ok", text: `Saved ${row.payload.name}. It arms nothing by itself.` });
			router.refresh();
		} catch (caught) {
			setNotice({ tone: "err", text: caught instanceof Error ? caught.message : "The draft was not saved." });
			throw caught;
		}
	}

	async function reject(note: string) {
		try {
			await rejectProfileDraft(draft.id, note, mode);
			setNotice({ tone: "ok", text: "Draft rejected. No profile was saved." });
			router.refresh();
		} catch (caught) {
			setNotice({ tone: "err", text: caught instanceof Error ? caught.message : "The draft was not rejected." });
			throw caught;
		}
	}

	return (
		<div className="stack-sm" data-testid={`draft-${draft.id}`}>
			<ApprovalCard
				title={`Save exit profile: ${draft.payload.name}`}
				facts={facts(draft)}
				note="Configures exits only. It arms nothing and places no order; every sell still follows the reduce-only exit path."
				agentWords={`The agent asked for this: "${draft.request}". It is not saved until you approve it.`}
				onApprove={approve}
				onReject={reject}
			/>
			{notice && (
				<p className={`note ${notice.tone}`} role="status" data-testid="draft-decision">
					{notice.text}
				</p>
			)}
		</div>
	);
}
