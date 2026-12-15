// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge, Panel } from "@/components/ui";
import {
	readFixtureProfiles,
	type PaperApiMode,
	type ProtectionProfile,
} from "@/lib/protection-api";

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

function stopLabel(profile: ProtectionProfile): string {
	return profile.stop_loss_pct ? `−${profile.stop_loss_pct}%` : "—";
}

/**
 * The profiles table. The server renders the API list; in fixture mode the
 * browser session's saved profiles shadow it by id (the ProtectionList
 * pattern), so a held save, an edit, a duplicate and an approved draft all
 * show in the table they were saved to instead of vanishing on refresh.
 */
export function ProfilesTable({
	initialProfiles,
	mode,
	errorMessage,
}: {
	initialProfiles: ProtectionProfile[];
	mode: PaperApiMode;
	errorMessage: string | null;
}) {
	const [profiles, setProfiles] = useState(initialProfiles);

	// No dependency array: a soft navigation back to this tab can restore the
	// mounted table from the router cache with its old state, skipping a
	// mount-only merge and hiding a just-saved fixture profile. The merge runs
	// after every render and settles when the list stops changing.
	// eslint-disable-next-line react-hooks/exhaustive-deps -- every-render merge, guarded above
	useEffect(() => {
		if (mode !== "fixture") return;
		const byId = new Map<string, ProtectionProfile>();
		for (const profile of [...initialProfiles, ...readFixtureProfiles()]) {
			byId.set(profile.id, profile);
		}
		const merged = [...byId.values()];
		setProfiles((current) =>
			JSON.stringify(current) === JSON.stringify(merged) ? current : merged,
		);
	});

	return (
		// The board draws this table as a bare card: no head, no provenance
		// line. A failed read is the only thing that gets a line of its own.
		<Panel className="xprof" flush>
			<div className="tw">
				<table className="tbl">
					<thead>
						<tr>
							<th>Profile</th>
							<th className="num">Stop</th>
							<th className="num">Targets · share sold</th>
							<th className="num">Trailing</th>
							<th>Stop to entry</th>
							<th>Used on</th>
							<th>
								<span className="sr-only">Actions</span>
							</th>
						</tr>
					</thead>
					<tbody>
						{profiles.map((profile) => (
							<tr key={profile.id}>
								<td>
									<div className="nm2">
										{profile.name}
										<small>
											<Badge tone={profile.builtin ? "info" : "default"}>
												{profile.builtin ? "Smart · built in" : "Yours"}
											</Badge>
											{matchLabel(profile)}
										</small>
									</div>
								</td>
								<td className="num down">{stopLabel(profile)}</td>
								<td className="num">
									{profile.targets.length > 0 ? (
										<span className="tgt">
											{profile.targets.map((target) => (
												<span key={`${target.gain_pct}-${target.size_pct}`}>
													+{target.gain_pct}%<small>{target.size_pct}%</small>
												</span>
											))}
										</span>
									) : (
										<span className="muted">No targets</span>
									)}
								</td>
								<td className="num">
									{profile.trailing_pct ? (
										`${profile.trailing_pct}%`
									) : (
										<span className="muted">No trailing stop</span>
									)}
								</td>
								<td>
									{profile.move_stop_to_entry ? (
										<span className="ok">After TP1</span>
									) : (
										<span className="muted">Off</span>
									)}
								</td>
								<td className="muted">
									{profile.chain ?? "all chains"} · {profile.used_by_arms} armed
								</td>
								<td>
									<span className="acts">
										{!profile.builtin && (
											<Link
												className="btn sm"
												href={`/exits?tab=new&from=${encodeURIComponent(profile.id)}&mode=edit`}
											>
												Edit
											</Link>
										)}
										<Link
											className="btn sm ghost"
											href={`/exits?tab=new&from=${encodeURIComponent(profile.id)}`}
										>
											Duplicate
										</Link>
									</span>
								</td>
							</tr>
						))}
					</tbody>
				</table>
			</div>
			{errorMessage && <p className="note err">{errorMessage}</p>}
		</Panel>
	);
}
