// SPDX-License-Identifier: AGPL-3.0-or-later
import { LedgerSkeleton } from "@/components/route-states";
import { AppShell } from "@/components/shell";

export default function Loading() {
	return (
		<AppShell active="ledger">
			<LedgerSkeleton />
		</AppShell>
	);
}
