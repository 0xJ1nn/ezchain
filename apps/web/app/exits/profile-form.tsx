// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { ConfirmButton } from "@/components/confirm/confirm-button";
import {
	createProtectionProfile,
	updateProtectionProfile,
	type PaperApiMode,
	type ProtectionProfile,
} from "@/lib/protection-api";

interface TargetDraft {
	gain: string;
	size: string;
}

const EMPTY_TARGET: TargetDraft = { gain: "", size: "" };
const TYPES = ["", "meme", "major", "stablecoin", "bridged"] as const;
const AGES = ["new", "young", "established"] as const;

/**
 * Create one exit profile by hand, with the same fields the Trade exits panel edits.
 * The save is a held confirm and goes through the protection client; a profile arms
 * nothing by itself.
 */
export function ProfileForm({
	chains,
	initial = null,
	edit = false,
	mode = "live",
}: {
	chains: string[];
	/** The profile an Edit or Duplicate started from; null is a blank form. */
	initial?: ProtectionProfile | null;
	edit?: boolean;
	/** The data mode the server rendered this page in; a client bundle cannot read it. */
	mode?: PaperApiMode;
}) {
	const router = useRouter();
	const [name, setName] = useState(initial ? (edit ? initial.name : `${initial.name} copy`) : "");
	const [chain, setChain] = useState(initial?.chain ?? "");
	const [kind, setKind] = useState<"manual" | "smart">(initial?.kind ?? "smart");
	// A profile with no stop starts blank: an edit must never invent an 8% stop
	// the stored profile does not have. Only a blank form defaults to 8.
	const [stop, setStop] = useState(initial ? (initial.stop_loss_pct ?? "") : "8");
	const [targets, setTargets] = useState<TargetDraft[]>(
		initial && initial.targets.length > 0
			? initial.targets.map((target) => ({ gain: target.gain_pct, size: target.size_pct }))
			: [{ ...EMPTY_TARGET }, { ...EMPTY_TARGET }, { ...EMPTY_TARGET }],
	);
	const [trailing, setTrailing] = useState(initial?.trailing_pct ?? "");
	const [moveStop, setMoveStop] = useState(initial?.move_stop_to_entry ?? false);
	const [matchType, setMatchType] = useState(initial?.match.type ?? "");
	const [matchAges, setMatchAges] = useState<string[]>(initial?.match.ages ?? []);
	// Stored values this form does not render are carried verbatim, so an edit
	// or a duplicate never silently drops them (the PATCH merges params, and a
	// create sends them): a take-profit threshold and the chain/liquidity/risk
	// match rules.
	const takeProfit = initial?.take_profit_pct ?? "";
	const matchChain = initial?.match.chain ?? "";
	const matchLiquidity = initial?.match.liquidity ?? "";
	const matchRisk = initial?.match.risk ?? "";
	const matchChainValue = matchChain || (!initial ? chain : "");
	const [busy, setBusy] = useState(false);
	const [notice, setNotice] = useState<{ tone: "ok" | "err"; text: string } | null>(null);

	const ladder = targets
		.filter((target) => target.gain.trim() && target.size.trim())
		.map((target) => ({ gain_pct: target.gain.trim(), size_pct: target.size.trim() }));
	const params: Record<string, unknown> = {};
	if (takeProfit) params.take_profit_pct = takeProfit;
	// A shown field the user cleared sends null, so the merging PATCH clears the
	// stored value instead of keeping it; an untouched blank stays blank.
	if (stop.trim()) params.stop_loss_pct = stop.trim();
	else if (initial?.stop_loss_pct) params.stop_loss_pct = null;
	if (ladder.length > 0) params.targets = ladder;
	else if (initial && initial.targets.length > 0) params.targets = null;
	if (trailing.trim()) params.trailing_pct = trailing.trim();
	else if (initial?.trailing_pct) params.trailing_pct = null;
	if (moveStop) params.move_stop_to_entry = true;
	else if (initial) params.move_stop_to_entry = false;
	if (kind === "smart") {
		const match = {
			chain: matchChainValue || null,
			type: matchType || null,
			ages: matchAges,
			liquidity: matchLiquidity || null,
			risk: matchRisk || null,
		};
		if (match.chain || match.type || match.ages.length > 0 || match.liquidity || match.risk) {
			params.match = match;
		} else if (
			initial &&
			(initial.match.chain ||
				initial.match.type ||
				initial.match.ages.length > 0 ||
				initial.match.liquidity ||
				initial.match.risk)
		) {
			// Every match field cleared on an edit: clear the stored match too.
			params.match = match;
		}
	} else if (initial?.kind === "smart") {
		// Switching an edited smart profile to manual: clear the stored match so
		// the merged PATCH keeps no match rules a manual profile cannot carry.
		params.match = null;
	}

	// The rules are what the profile actually does, generated from the same values.
	// A manual profile carries no rules (the API refuses any), so none are built.
	const rules = kind === "manual" ? [] : [
		matchChainValue ? `Matches ${matchChainValue} coins.` : "Matches coins on any chain.",
		matchType ? `Auto profile type: ${matchType}.` : "",
		matchAges.length > 0 ? `Auto profile age: ${matchAges.join(" or ")}.` : "",
		stop.trim() ? `Stop ${stop.trim()}% below entry.` : "",
		ladder.length > 0
			? `Sells ${ladder.map((target) => `${target.size_pct}% at +${target.gain_pct}%`).join(", ")}.`
			: "",
		trailing.trim() ? `Trails ${trailing.trim()}% below the peak.` : "",
		moveStop ? "Moves the stop to entry once the first target fills." : "",
	].filter(Boolean);

	const canSave = name.trim().length > 0 && Object.keys(params).length > 0 && !busy;

	function setTarget(index: number, patch: Partial<TargetDraft>) {
		setTargets((current) => current.map((target, i) => (i === index ? { ...target, ...patch } : target)));
	}

	function toggleAge(age: string) {
		setMatchAges((current) =>
			current.includes(age) ? current.filter((item) => item !== age) : [...current, age],
		);
	}

	async function save() {
		if (!canSave) return;
		setBusy(true);
		setNotice(null);
		try {
			const fields = {
				name: name.trim(),
				chain: chain || null,
				kind,
				params,
				// A manual profile carries no rules; the server refuses them.
				rules: kind === "smart" ? rules : [],
			};
			const profile =
				edit && initial
					? await updateProtectionProfile(initial.id, fields, mode)
					: await createProtectionProfile(fields, mode);
			setNotice({ tone: "ok", text: `Saved ${profile.name}. It arms nothing by itself.` });
			if (edit) {
				router.push("/exits");
			} else {
				setName("");
			}
			router.refresh();
		} catch (error) {
			setNotice({
				tone: "err",
				text: error instanceof Error ? error.message : "The profile was not saved.",
			});
		} finally {
			setBusy(false);
		}
	}

	return (
		<div className="stack-sm" data-testid="profile-form">
			<div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
				<label className="field" style={{ flex: 1, minWidth: 220 }}>
					<span>Name</span>
					<input
						className="input"
						aria-label="Profile name"
						value={name}
						onChange={(event) => setName(event.target.value)}
						placeholder="Young Solana coins"
					/>
				</label>
				<label className="field">
					<span>Applies to</span>
					<select
						className="input"
						aria-label="Profile chain"
						value={chain}
						onChange={(event) => setChain(event.target.value)}
					>
						<option value="">All chains</option>
						{chains.map((id) => (
							<option key={id} value={id}>
								{id}
							</option>
						))}
					</select>
				</label>
				<label className="field">
					<span>Kind</span>
					<select
						className="input"
						aria-label="Profile kind"
						value={kind}
						onChange={(event) => setKind(event.target.value === "manual" ? "manual" : "smart")}
					>
						<option value="smart">Smart (matches a coin)</option>
						<option value="manual">Manual</option>
					</select>
				</label>
			</div>

			{kind === "smart" && (
				<div className="row" style={{ gap: 8, flexWrap: "wrap" }} role="group" aria-label="Auto profile match">
					<span className="micro">Matches</span>
					<select
						className="input"
						aria-label="Match type"
						value={matchType}
						onChange={(event) => setMatchType(event.target.value)}
					>
						{TYPES.map((type) => (
							<option key={type || "any"} value={type}>
								{type || "Any type"}
							</option>
						))}
					</select>
					{AGES.map((age) => (
						<button
							key={age}
							type="button"
							className={`btn sm${matchAges.includes(age) ? " primary" : ""}`}
							aria-pressed={matchAges.includes(age)}
							onClick={() => toggleAge(age)}
						>
							{age}
						</button>
					))}
				</div>
			)}

			<div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
				<label className="field" style={{ width: 120 }}>
					<span>Stop loss %</span>
					<input
						className="input mono"
						aria-label="Stop loss percent"
						inputMode="decimal"
						value={stop}
						onChange={(event) => setStop(event.target.value)}
					/>
				</label>
				<label className="field" style={{ width: 140 }}>
					<span>Trailing %</span>
					<input
						className="input mono"
						aria-label="Trailing percent"
						inputMode="decimal"
						value={trailing}
						onChange={(event) => setTrailing(event.target.value)}
						placeholder="off"
					/>
				</label>
				<label className="row" style={{ gap: 6, alignItems: "center" }}>
					<input
						type="checkbox"
						aria-label="Move stop to entry after TP1"
						checked={moveStop}
						onChange={(event) => setMoveStop(event.target.checked)}
					/>
					<span className="small">Move stop to entry after TP1</span>
				</label>
			</div>

			<div className="stack-sm" role="group" aria-label="Take profit targets">
				<span className="micro">Targets · gain % and share sold</span>
				{targets.map((target, index) => (
					<div className="row" key={index} style={{ gap: 8 }}>
						<span className="small mono">TP{index + 1}</span>
						<input
							className="input mono"
							aria-label={`Target ${index + 1} gain percent`}
							inputMode="decimal"
							placeholder="+%"
							value={target.gain}
							onChange={(event) => setTarget(index, { gain: event.target.value })}
						/>
						<input
							className="input mono"
							aria-label={`Target ${index + 1} size percent`}
							inputMode="decimal"
							placeholder="% sold"
							value={target.size}
							onChange={(event) => setTarget(index, { size: event.target.value })}
						/>
					</div>
				))}
			</div>

			{rules.length > 0 && (
				<ul className="small muted" data-testid="profile-rules">
					{rules.map((rule) => (
						<li key={rule}>{rule}</li>
					))}
				</ul>
			)}

			<ConfirmButton
				label="Hold to save"
				variant="agent"
				size="lg"
				block={false}
				testId="exits-save"
				disabled={!canSave}
				onConfirm={save}
			/>
			{notice && (
				<div className={`note ${notice.tone === "ok" ? "ok" : "err"}`} role="status" data-testid="profile-save-status">
					{notice.text}
				</div>
			)}
		</div>
	);
}
