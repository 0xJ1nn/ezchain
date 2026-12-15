// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useEffect, useState } from "react";
import { Panel } from "@/components/ui";
import {
	readFixtureProfiles,
	type PaperApiMode,
	type ProtectionProfile,
} from "@/lib/protection-api";
import { ProfileForm } from "./profile-form";

/**
 * The New profile tab's editor. The server resolves the edited profile from
 * the API list; in fixture mode a profile saved earlier in this browser
 * session is not in that list, so the session copy is merged in here (the
 * ProtectionList pattern) and the form remounts on the merged profile.
 */
export function ProfileEditor({
	initialProfiles,
	fromId,
	modeParam,
	chains,
	mode,
}: {
	initialProfiles: ProtectionProfile[];
	fromId: string;
	modeParam: string;
	chains: string[];
	mode: PaperApiMode;
}) {
	const [profiles, setProfiles] = useState(initialProfiles);

	useEffect(() => {
		if (mode !== "fixture") return;
		const byId = new Map<string, ProtectionProfile>();
		for (const profile of [...initialProfiles, ...readFixtureProfiles()]) {
			byId.set(profile.id, profile);
		}
		setProfiles([...byId.values()]);
	}, [mode, initialProfiles]);

	const editing = profiles.find((profile) => profile.id === fromId) ?? null;
	const duplicating = editing !== null && modeParam !== "edit";

	return (
		<Panel
			title={editing && !duplicating ? "Edit exit profile" : "New exit profile"}
			sub="Applies to new positions"
		>
			<ProfileForm
				key={editing?.id ?? "new"}
				chains={chains}
				initial={editing}
				edit={editing !== null && !duplicating}
				mode={mode}
			/>
		</Panel>
	);
}
