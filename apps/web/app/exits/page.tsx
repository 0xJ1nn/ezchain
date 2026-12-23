// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { AppShell } from "@/components/shell";
import { Badge, Panel } from "@/components/ui";
import { Icon } from "@/components/brand/icon";
import { Value } from "@/components/brand/value";
import { getChains } from "@/lib/api";
import { getPaperSnapshot } from "@/lib/paper-api";
import {
	getEffectiveProfile,
	getExitProfilePolicy,
	getProfileDrafts,
	getProtectionArms,
	getProtectionProfiles,
	webMode,
	type ProtectionProfile,
} from "@/lib/protection-api";
import { DraftApproval } from "./draft-approval";
import { PolicyToggle } from "./policy-toggle";
import { ProfileEditor } from "./profile-editor";
import { ProfilesTable } from "./profiles-table";

export const dynamic = "force-dynamic";

function one(value: string | string[] | undefined): string {
	return Array.isArray(value) ? (value[0] ?? "") : (value ?? "");
}

function matchLabel(profile: ProtectionProfile): string {
	const parts = [
		profile.match.chain ?? profile.chain,
		profile.match.type,
		profile.match.ages.length > 0 ? profile.match.ages.join(" / ") : null,
		profile.match.liquidity,
		profile.match.risk,
	].filter(Boolean);
	return parts.length > 0 ? parts.join(" · ") : "Any coin";
}

// The Exits screen: the smart mapping, the profile table and the editor, all from
// the protection API. A profile arms nothing; the held save is the only write.
export default async function ExitsPage({
	searchParams,
}: {
	searchParams: Promise<{ tab?: string; from?: string; mode?: string }>;
}) {
	const query = await searchParams;
	const tab = one(query.tab) === "new" ? "new" : "profiles";
	const [profilesResult, armsResult, snapshot, chains, draftsResult, policyResult] =
		await Promise.all([
			getProtectionProfiles(),
			getProtectionArms(),
			getPaperSnapshot(),
			getChains().catch(() => []),
			getProfileDrafts(),
			getExitProfilePolicy(),
		]);
	const profiles = profilesResult.ok ? profilesResult.data : [];
	const allArms = armsResult.ok ? armsResult.data : [];
	const arms = allArms.filter((arm) => arm.mode !== "live");
	const liveArms = allArms.length - arms.length;
	const drafts = draftsResult.ok ? draftsResult.data.filter((draft) => draft.status === "pending") : [];
	const policy = policyResult.ok ? policyResult.data : "ask";
	const mode = snapshot.mode.toUpperCase();
	// The server knows the data mode; the client components are told it, because a
	// client bundle cannot read a server-only environment variable.
	const web = webMode();
	const effective = await Promise.all(
		chains.map(async (chain) => ({ chain: chain.id, result: await getEffectiveProfile(chain.id) })),
	);
	// The board's smart mapping: one row per specific smart profile, then the
	// condition-less fallback last (the board's "most tokens" row for Standard).
	// A profile matching only on chain, ages, liquidity or risk is specific, not
	// the fallback; only a profile with no match condition at all falls back.
	const hasMatch = (profile: ProtectionProfile) =>
		profile.match.chain !== null ||
		profile.match.type !== null ||
		profile.match.ages.length > 0 ||
		profile.match.liquidity !== null ||
		profile.match.risk !== null;
	const fallback =
		profiles.find((profile) => !profile.builtin && profile.kind === "smart" && !hasMatch(profile)) ??
		profiles.find((profile) => profile.builtin && profile.kind === "smart" && !hasMatch(profile));
	const smartRows: { tag: string; name: string }[] = [];
	for (const profile of profiles) {
		if (profile.kind !== "smart") continue;
		if (hasMatch(profile)) {
			smartRows.push({ tag: matchLabel(profile), name: profile.name });
		} else if (fallback && profile.id === fallback.id) {
			smartRows.push({ tag: profile.builtin ? "most tokens" : matchLabel(profile), name: profile.name });
		}
	}

	return (
		<AppShell active="exits">
			<header className="ph">
				<h1>Exits</h1>
				<div className="ctl">
					<Badge tone="ghost">{mode}</Badge>
					<Link className="btn sm primary" href="/exits?tab=new">New profile</Link>
				</div>
			</header>

			<div className="tabs" role="tablist" aria-label="Exits sections">
				<Link href="/exits" role="tab" aria-selected={tab === "profiles"} className={`tab${tab === "profiles" ? " on" : ""}`}>
					Profiles<span className="count">{profiles.length}</span>
				</Link>
				<Link href="/exits?tab=new" role="tab" aria-selected={tab === "new"} className={`tab${tab === "new" ? " on" : ""}`}>
					New profile
				</Link>
			</div>

			{tab === "profiles" && (
				<>
					<section className="card" aria-label="Smart exits">
						<div className="smartc">
							<div>
								<b>Smart exits</b>
								<span>
									Each coin gets the profile that matches its auto profile. Change it on any trade;
									your choice wins.
								</span>
							</div>
							<PolicyToggle initial={policy} mode={web} />
						</div>
						{smartRows.map((row) => (
							<div className="maprow" key={row.tag + row.name}>
								<span>Coins tagged <b className="ink">{row.tag}</b></span>
								<Icon name="swap-horizontal" size={14} />
								<span><span className="tag">{row.name}</span></span>
							</div>
						))}
						{smartRows.length === 0 && <p className="maprow muted">No smart profile is saved yet; Standard applies.</p>}
					</section>

					<ProfilesTable
						initialProfiles={profiles}
						mode={web}
						errorMessage={profilesResult.ok ? null : profilesResult.error.message}
					/>

					<Panel
						title="Drafts from the agent"
						sub={draftsResult.ok ? "a draft is not a profile; only your approval saves it" : draftsResult.error.message}
					>
						{drafts.length === 0 && <p className="muted">No draft waits for you.</p>}
						<div className="stack-sm">
							{drafts.map((draft) => (
								<DraftApproval key={draft.id} draft={draft} mode={web} />
							))}
						</div>
						{!draftsResult.ok && <p className="note err">{draftsResult.error.message}</p>}
					</Panel>

					<Panel title="Armed exits" sub={armsResult.ok ? `${allArms.length} from the protection API` : armsResult.error.message}>
						<div className="grid4" tabIndex={0} role="group" aria-label="Armed exits summary">
							<Value label="Armed" value={arms.length} mode={mode} source="protection API" age="from the read" />
							{liveArms > 0 && (
								<Value label="Armed, real money" value={liveArms} mode="LIVE" source="protection API" age="from the read" />
							)}
							<Value label="Profiles" value={profiles.length} mode={mode} source="protection API" age="from the read" />
							<Value label="Stop coverage" value={snapshot.positions.ok && snapshot.positions.data.length > 0 ? `${arms.length} arms` : "—"} mode={mode} source="protection API" age="from the read" />
							<Value label="Smart profile" value={effective[0]?.result.ok ? effective[0].result.data?.name ?? "—" : "—"} mode={mode} source="protection API" age="from the read" />
						</div>
					</Panel>
				</>
			)}

			{tab === "new" && (
				<div className="two">
					<ProfileEditor
						initialProfiles={profiles}
						fromId={one(query.from)}
						modeParam={one(query.mode)}
						chains={chains.map((chain) => chain.id)}
						mode={web}
					/>
					<div className="stack-sm">
						<div className="card" style={{ padding: "14px 16px" }}>
							<b>Ask the agent instead</b>
							<p className="small muted" style={{ marginTop: 6 }}>
								“make a profile for young Solana coins” — it drafts the profile and shows it to you as
								an approval card. Nothing is saved until you approve it.
							</p>
						</div>
						<div className="card" style={{ padding: "14px 16px" }}>
							<b>Would match now</b>
							<p className="small muted" style={{ marginTop: 6 }}>
								Not shown yet: the API has no match-preview read, so the screen will not guess which
								coins a draft would match. Tracked as an open question on the pull request.
							</p>
						</div>
					</div>
				</div>
			)}
		</AppShell>
	);
}
