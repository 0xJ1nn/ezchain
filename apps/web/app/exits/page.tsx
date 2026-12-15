// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { AppShell } from "@/components/shell";
import { Badge, Panel } from "@/components/ui";
import { Value } from "@/components/brand/value";
import { getChains } from "@/lib/api";
import { getPaperSnapshot } from "@/lib/paper-api";
import { getEffectiveProfile, getProtectionArms, getProtectionProfiles } from "@/lib/protection-api";
import { ProfileForm } from "./profile-form";

export const dynamic = "force-dynamic";

// The Exits screen. Profiles and arms are real reads; the New profile form writes
// through the protection API behind a held save and arms nothing by itself.
export default async function ExitsPage() {
	const [profilesResult, armsResult, snapshot, chains] = await Promise.all([
		getProtectionProfiles(),
		getProtectionArms(),
		getPaperSnapshot(),
		getChains().catch(() => []),
	]);
	const effective = await getEffectiveProfile("solana");
	const profiles = profilesResult.ok ? profilesResult.data : [];
	const arms = armsResult.ok ? armsResult.data : [];
	const mode = snapshot.mode.toUpperCase();

	return (
		<AppShell active="exits">
			<header className="ph">
				<h1>Exits</h1>
				<div className="ctl">
					<Badge tone="ghost">{mode}</Badge>
					<Link className="btn sm" href="/trade">Trade</Link>
				</div>
			</header>

			<section className="card" aria-label="Smart exits">
				<div className="card-hd"><b>Smart exits</b><span className="muted">auto profile → exit profile</span></div>
				<div className="row">
					<span className="fact">Any auto profile</span>
					<span className="muted">→</span>
					<span className="fact">{effective.ok && effective.data ? effective.data.name : "—"}</span>
				</div>
				{!effective.ok && <p className="note err">{effective.error.message}</p>}
			</section>

			<Panel title="Profiles" sub={profilesResult.ok ? `${profiles.length} from the protection API` : profilesResult.error.message} flush>
				<table className="table">
					<thead><tr><th>Profile</th><th>Chain</th><th className="num">Stop</th><th className="num">Target</th><th className="num">Trail</th></tr></thead>
					<tbody>
						{profiles.map((profile) => (
							<tr key={profile.id}>
								<td>{profile.name}</td>
								<td>{profile.chain ?? "all"}</td>
								<td className="num">{profile.stop_loss_pct ?? "—"}</td>
								<td className="num">{profile.take_profit_pct ?? "—"}</td>
								<td className="num">{profile.trailing_pct ?? "—"}</td>
							</tr>
						))}
					</tbody>
				</table>
				{!profilesResult.ok && <p className="note err">{profilesResult.error.message}</p>}
			</Panel>

			<Panel title="Armed exits" sub={armsResult.ok ? `${arms.length} from the protection API` : armsResult.error.message}>
				<div className="grid4">
					<Value label="Armed" value={arms.length} mode={mode} source="protection API" age="from the read" />
					<Value label="Profiles" value={profiles.length} mode={mode} source="protection API" age="from the read" />
					<Value label="Stop coverage" value={snapshot.positions.ok && snapshot.positions.data.length > 0 ? `${arms.length} arms` : "—"} mode={mode} source="protection API" age="from the read" />
					<Value label="Smart profile" value={effective.ok ? effective.data?.name ?? "—" : "—"} mode={mode} source="protection API" age="from the read" />
				</div>
			</Panel>

			<Panel title="New profile" sub="hold to save">
				<ProfileForm chains={chains.map((chain) => chain.id)} />
			</Panel>
		</AppShell>
	);
}
