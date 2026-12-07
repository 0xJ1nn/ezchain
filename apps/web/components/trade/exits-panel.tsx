// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { ConfirmButton } from "@/components/confirm/confirm-button";
import { Badge, Panel } from "@/components/ui";
import { formatAmountCompact, formatPriceSignificant } from "@/lib/live-format";
import type { ProtectionProfile } from "@/lib/protection-api";

function dec(value: number): string {
	if (!Number.isFinite(value)) return "0";
	const text = value.toFixed(8).replace(/0+$/, "").replace(/\.$/, "");
	return text === "" || text === "-0" ? "0" : text;
}

function pct(value: number, entry: number): string {
	return `${(((value / entry) - 1) * 100).toFixed(1)}%`;
}

export interface ExitsNotice {
	tone: "ok" | "err";
	text: string;
}

/**
 * The exits panel and the chart are one state: every field below is the same value the
 * draggable line shows. Saving goes through the protection client, never through a local
 * fill, and the copy says paper throughout.
 */
export function ExitsPanel({
	entry,
	symbol,
	size,
	stop,
	targets,
	sizes,
	trail,
	trailStart,
	trailDistance,
	rewardRisk,
	notice,
	busy,
	profiles,
	selectedProfileId,
	smartProfileId,
	onProfile,
	onStop,
	onTarget,
	onSize,
	onBreakeven,
	onTrail,
	onTrailStart,
	onTrailDistance,
	onSave,
}: {
	entry: number;
	symbol: string;
	/** The server's quoted token amount for this ticket, or null when no quote exists. */
	size: string | null;
	stop: number;
	targets: number[];
	sizes: string[];
	trail: number;
	trailStart: number;
	trailDistance: string;
	rewardRisk: string;
	notice: ExitsNotice | null;
	busy: boolean;
	/** The built-in smart table plus the person's saved profiles. */
	profiles: ProtectionProfile[];
	selectedProfileId: string | null;
	smartProfileId: string | null;
	onProfile: (profile: ProtectionProfile | null) => void;
	onStop: (value: number) => void;
	onTarget: (index: number, value: number) => void;
	onSize: (index: number, value: string) => void;
	onBreakeven: () => void;
	onTrail: (value: number) => void;
	onTrailStart: (value: number) => void;
	onTrailDistance: (value: string) => void;
	onSave: () => void;
}) {
	const selected = profiles.find((profile) => profile.id === selectedProfileId) ?? null;
	return (
		<Panel
			className="exits-panel"
			title="Exits"
			sub={
				<span className="pos">
					Long {formatAmountCompact(size)} {symbol} @{" "}
					<span data-testid="trade-entry" data-value={dec(entry)}>
						{formatPriceSignificant(dec(entry))}
					</span>
				</span>
			}
			footer="Exits are stored through the paper protection client. An unknown value stays a dash, never zero."
		>
			<div className="stack-sm" data-testid="exits-panel">
				<div className="row pick" data-testid="exit-profile-picker" style={{ gap: 8, flexWrap: "wrap" }}>
					{profiles.map((profile) => (
						<button
							key={profile.id}
							type="button"
							data-testid={`exit-profile-${profile.id}`}
							className={`btn sm${profile.id === selectedProfileId ? " primary" : ""}`}
							aria-pressed={profile.id === selectedProfileId}
							onClick={() => onProfile(profile)}
						>
							{profile.name}
							{profile.id === smartProfileId ? <span className="badge violet">Smart</span> : null}
						</button>
					))}
					<button
						type="button"
						data-testid="exit-profile-custom"
						className={`btn sm${selectedProfileId === null ? " primary" : ""}`}
						aria-pressed={selectedProfileId === null}
						onClick={() => onProfile(null)}
					>
						Custom
					</button>
				</div>
				<p className="small muted" data-testid="exit-profile-summary">
					{selected
						? `${selected.name}${selected.id === smartProfileId ? " (smart)" : ""} · ${selected.match.type ?? "any coin"}${selected.chain ? ` · ${selected.chain}` : " · all chains"}`
						: "Custom values: nothing is applied until you set them."}
				</p>

				<div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
					<span className="micro">Stop loss</span>
					<input
						className="input mono"
						data-testid="exit-stop-input"
						aria-label="Stop loss price"
						value={dec(stop)}
						onChange={(event) => {
							const next = Number(event.target.value);
							if (Number.isFinite(next)) onStop(next);
						}}
					/>
					<span className="small muted">{pct(stop, entry)}</span>
					<button
						className="btn sm"
						type="button"
						data-testid="exit-breakeven"
						onClick={onBreakeven}
					>
						Move to breakeven
					</button>
				</div>

				<div className="stack-sm">
					<span className="micro">Three-target ladder · partial sizes</span>
					{targets.length === 0 && <span className="small muted">No take-profit targets in this profile.</span>}
					{targets.map((target, index) => (
						<div className="row" key={index} data-testid={`exit-target-row-${index}`} style={{ gap: 8, flexWrap: "wrap" }}>
							<span className="small mono">TP{index + 1}</span>
							<input
								className="input mono"
								data-testid={`exit-tp-${index}-input`}
								aria-label={`Take profit ${index + 1} price`}
								value={dec(target)}
								onChange={(event) => {
									const next = Number(event.target.value);
									if (Number.isFinite(next)) onTarget(index, next);
								}}
							/>
							<input
								className="input mono"
								data-testid={`exit-tp-${index}-size`}
								aria-label={`Take profit ${index + 1} size percent`}
								value={sizes[index]}
								onChange={(event) => onSize(index, event.target.value)}
							/>
							<span className="small muted">% of position · {pct(target, entry)}</span>
						</div>
					))}
				</div>

				<div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
					<span className="micro">Trailing · current stop</span>
					<input
						className="input mono"
						data-testid="exit-trail-price"
						aria-label="Trailing stop price"
						value={dec(trail)}
						onChange={(event) => {
							const next = Number(event.target.value);
							if (Number.isFinite(next)) onTrail(next);
						}}
					/>
					<span className="micro">start</span>
					<input
						className="input mono"
						data-testid="exit-trail-start"
						aria-label="Trailing start price"
						value={dec(trailStart)}
						onChange={(event) => {
							const next = Number(event.target.value);
							if (Number.isFinite(next)) onTrailStart(next);
						}}
					/>
					<span className="micro">distance %</span>
					<input
						className="input mono"
						data-testid="exit-trail-distance"
						aria-label="Trailing distance percent"
						value={trailDistance}
						onChange={(event) => onTrailDistance(event.target.value)}
					/>
				</div>

				<div className="row" data-testid="reward-risk">
					<span className="micro">Reward to risk</span>
					<span className="strong">{rewardRisk}</span>
				</div>

				<div className="row">
					<ConfirmButton
						label={busy ? "Saving…" : "Hold to save exits"}
						variant="primary"
						size="lg"
						block={false}
						testId="save-exits"
						disabled={busy}
						onConfirm={onSave}
					/>
					<Badge tone="ghost">PAPER</Badge>
				</div>

				{notice && (
					<div
						className={`note ${notice.tone === "ok" ? "ok" : "err"}`}
						data-testid="exits-status"
						role="status"
					>
						{notice.text}
					</div>
				)}
			</div>
		</Panel>
	);
}
