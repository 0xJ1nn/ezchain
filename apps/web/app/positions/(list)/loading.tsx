// SPDX-License-Identifier: AGPL-3.0-or-later
import { PositionsSkeleton } from "@/components/route-states";
import { AppShell } from "@/components/shell";

export default function Loading() {
	return (
		<AppShell active="positions">
			<PositionsSkeleton />
		</AppShell>
	);
}
